from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.core.credentials import AzureKeyCredential
from datetime import datetime, timedelta
import os, re

def get_ocr_client():
    endpoint = os.getenv("AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT")
    key      = os.getenv("AZURE_DOCUMENT_INTELLIGENCE_KEY")
    return DocumentIntelligenceClient(endpoint, AzureKeyCredential(key))

# ─── Reglas de vigencia por tipo de documento ───────────────────────────────

REGLAS_VIGENCIA = {
    "ine":                    {"meses": None,  "modelo": "prebuilt-idDocument", "usa_expiry": True},
    "ife":                    {"meses": None,  "modelo": "prebuilt-idDocument", "usa_expiry": True},
    "pasaporte":              {"meses": None,  "modelo": "prebuilt-idDocument", "usa_expiry": True},
    "comprobante_domicilio":  {"meses": 3,     "modelo": "prebuilt-read",       "usa_expiry": False},
    "csf":                    {"meses": 3,     "modelo": "prebuilt-read",       "usa_expiry": False},
    "constancia_fiscal":      {"meses": 3,     "modelo": "prebuilt-read",       "usa_expiry": False},
    "acta_nacimiento":        {"meses": None,  "modelo": "prebuilt-read",       "usa_expiry": False},
    "acta_matrimonio":        {"meses": None,  "modelo": "prebuilt-read",       "usa_expiry": False},
    "estado_cuenta":          {"meses": 3,     "modelo": "prebuilt-read",       "usa_expiry": False},
    "escritura":              {"meses": None,  "modelo": "prebuilt-layout",     "usa_expiry": False},
    "poder_notarial":         {"meses": None,  "modelo": "prebuilt-read",       "usa_expiry": False},
    "default":                {"meses": None,  "modelo": "prebuilt-read",       "usa_expiry": False},
}

def detectar_tipo_documento(nombre_doc: str) -> str:
    nombre = nombre_doc.lower()
    if any(x in nombre for x in ["ine", "ife", "credencial"]):
        return "ine"
    if "pasaporte" in nombre:
        return "pasaporte"
    if any(x in nombre for x in ["comprobante", "domicilio", "cfe", "telmex", "agua", "predial", "gas", "telefon"]):
        return "comprobante_domicilio"
    if any(x in nombre for x in ["csf", "constancia", "fiscal", "sat"]):
        return "csf"
    if any(x in nombre for x in ["acta nacimiento", "acta de nacimiento"]):
        return "acta_nacimiento"
    if any(x in nombre for x in ["acta matrimonio", "acta de matrimonio"]):
        return "acta_matrimonio"
    if any(x in nombre for x in ["estado de cuenta", "estado cuenta"]):
        return "estado_cuenta"
    if "escritura" in nombre:
        return "escritura"
    if "poder" in nombre:
        return "poder_notarial"
    return "default"

def extraer_fecha_de_texto(texto: str) -> datetime | None:
    """Extrae la primera fecha válida del texto OCR"""
    patrones = [
        r'\b(\d{1,2})[/\-\.](\d{1,2})[/\-\.](\d{4})\b',   # DD/MM/YYYY
        r'\b(\d{4})[/\-\.](\d{1,2})[/\-\.](\d{1,2})\b',   # YYYY/MM/DD
        r'\b(\d{1,2})\s+de\s+(\w+)\s+de\s+(\d{4})\b',      # DD de MES de YYYY
    ]
    meses_es = {
        "enero":1,"febrero":2,"marzo":3,"abril":4,"mayo":5,"junio":6,
        "julio":7,"agosto":8,"septiembre":9,"octubre":10,"noviembre":11,"diciembre":12
    }

    fechas_encontradas = []

    for patron in patrones[:2]:
        for m in re.finditer(patron, texto):
            try:
                g = m.groups()
                if len(g[0]) == 4:
                    fecha = datetime(int(g[0]), int(g[1]), int(g[2]))
                else:
                    fecha = datetime(int(g[2]), int(g[1]), int(g[0]))
                fechas_encontradas.append(fecha)
            except:
                pass

    for m in re.finditer(patrones[2], texto, re.IGNORECASE):
        try:
            dia, mes_str, anio = m.groups()
            mes = meses_es.get(mes_str.lower())
            if mes:
                fechas_encontradas.append(datetime(int(anio), mes, int(dia)))
        except:
            pass

    # Retornar la fecha más reciente que no sea futura lejana
    hoy = datetime.now()
    fechas_validas = [f for f in fechas_encontradas if f.year >= 2000 and f <= datetime(hoy.year + 2, 12, 31)]
    return max(fechas_validas) if fechas_validas else None

def validar_vigencia(fecha: datetime, meses: int) -> dict:
    """Valida si una fecha está dentro del rango permitido"""
    hoy     = datetime.now()
    limite  = hoy - timedelta(days=meses * 30)
    if fecha < limite:
        return {
            "valido":  False,
            "mensaje": f"Documento vencido — emitido hace más de {meses} meses ({fecha.strftime('%d/%m/%Y')})"
        }
    return {"valido": True, "mensaje": f"Vigente — emitido el {fecha.strftime('%d/%m/%Y')}"}

def validar_rfc(texto: str) -> dict:
    patron = r'\b[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}\b'
    match  = re.search(patron, texto.upper())
    if match:
        return {"valido": True, "rfc": match.group(), "mensaje": f"RFC encontrado: {match.group()}"}
    return {"valido": False, "mensaje": "RFC no encontrado o formato inválido"}

def validar_curp(texto: str) -> dict:
    patron = r'\b[A-Z]{4}\d{6}[HM][A-Z]{5}[A-Z0-9]\d\b'
    match  = re.search(patron, texto.upper())
    if match:
        return {"valido": True, "curp": match.group(), "mensaje": f"CURP encontrado: {match.group()}"}
    return {"valido": False, "mensaje": "CURP no encontrado"}


# ─── Función principal de análisis ──────────────────────────────────────────

async def analizar_documento(blob_url: str, nombre_doc: str, descripcion_vigencia: str = "") -> dict:
    """
    Analiza un documento con Azure Document Intelligence y aplica reglas de negocio.
    Retorna un dict con el resultado del análisis.
    """
    cliente = get_ocr_client()
    tipo    = detectar_tipo_documento(nombre_doc)
    regla   = REGLAS_VIGENCIA.get(tipo, REGLAS_VIGENCIA["default"])
    modelo  = regla["modelo"]

    resultado = {
        "tipo_detectado":  tipo,
        "modelo_usado":    modelo,
        "campos_extraidos": {},
        "validaciones":    [],
        "estado_ia":       "pendiente",
        "mensaje_ia":      "",
        "confianza":       0.0,
    }

    try:
        from azure.ai.documentintelligence.models import AnalyzeDocumentRequest

        poller = cliente.begin_analyze_document(
            modelo,
            AnalyzeDocumentRequest(url_source=blob_url)
        )
        doc_result = poller.result()

        # ── Modelo prebuilt-idDocument (INE/Pasaporte) ──
        if modelo == "prebuilt-idDocument" and doc_result.documents:
            doc    = doc_result.documents[0]
            campos = doc.fields or {}
            confianza = doc.confidence or 0.0
            resultado["confianza"] = confianza

            # Verificar legibilidad
            if confianza < 0.6:
                resultado["validaciones"].append({
                    "campo":   "legibilidad",
                    "valido":  False,
                    "mensaje": f"Documento ilegible o de baja calidad (confianza: {confianza:.0%}) — sube una foto más clara"
                })
                resultado["estado_ia"]  = "rechazado"
                resultado["mensaje_ia"] = "Documento ilegible — por favor sube una foto más clara"
                return resultado

            # Extraer campos — compatible con versiones nuevas y viejas del SDK
            def get_field_value(field):
                if field is None:
                    return None
                # Intentar diferentes atributos según versión del SDK
                for attr in ['value', 'content', 'value_string', 'value_date']:
                    try:
                        val = getattr(field, attr, None)
                        if val is not None:
                            return str(val)
                    except:
                        pass
                return None

            for campo_nombre in ["FirstName", "LastName", "DateOfBirth", "DateOfExpiry", "DocumentNumber", "PersonalNumber"]:
                if campo_nombre in campos:
                    val = get_field_value(campos[campo_nombre])
                    if val:
                        resultado["campos_extraidos"][campo_nombre] = val

            # Validar vigencia INE
            if "DateOfExpiry" in campos and campos["DateOfExpiry"] is not None:
                expiry_raw = get_field_value(campos["DateOfExpiry"])
                expiry = None
                if expiry_raw:
                    try:
                        from datetime import datetime
                        for fmt in ["%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%Y"]:
                            try:
                                expiry = datetime.strptime(str(expiry_raw), fmt)
                                break
                            except:
                                continue
                    except:
                        pass

                if expiry and expiry < datetime.now():
                    resultado["validaciones"].append({
                        "campo":   "vigencia",
                        "valido":  False,
                        "mensaje": f"INE vencida desde {expiry.strftime('%d/%m/%Y')} — solicita tu renovación en el INE"
                    })
                    resultado["estado_ia"]  = "rechazado"
                    resultado["mensaje_ia"] = f"INE vencida — venció el {expiry.strftime('%d/%m/%Y')}"
                elif expiry:
                    resultado["validaciones"].append({
                        "campo":   "vigencia",
                        "valido":  True,
                        "mensaje": f"INE vigente hasta {expiry.strftime('%d/%m/%Y')}"
                    })

            # CURP desde PersonalNumber
            if "PersonalNumber" in resultado["campos_extraidos"]:
                curp_val = validar_curp(resultado["campos_extraidos"]["PersonalNumber"])
                resultado["validaciones"].append({"campo": "curp", **curp_val})

        # ── Modelo prebuilt-read (texto general) ──
        else:
            texto_completo = ""
            if doc_result.pages:
                for page in doc_result.pages:
                    if page.lines:
                        texto_completo += " ".join([l.content for l in page.lines]) + " "

            resultado["campos_extraidos"]["texto_completo"] = texto_completo[:500]

            # Validar RFC si es CSF
            if tipo in ("csf", "constancia_fiscal"):
                rfc_val = validar_rfc(texto_completo)
                resultado["validaciones"].append({"campo": "rfc", **rfc_val})

            # Validar vigencia si tiene regla de meses
            meses = regla.get("meses")

            # Documentos permanentes — nunca validan vigencia sin importar descripcion_vigencia
            DOCS_PERMANENTES = {"acta_nacimiento", "acta_matrimonio", "escritura", "poder_notarial"}

            meses = regla.get("meses")

            # Solo aplicar descripcion_vigencia si el doc NO es permanente
            if not meses and descripcion_vigencia and tipo not in DOCS_PERMANENTES:
                desc = descripcion_vigencia.lower()
                if "3 meses" in desc:
                    meses = 3
                elif "6 meses" in desc:
                    meses = 6
                elif "1 mes" in desc or "30 días" in desc:
                    meses = 1
                elif "2 meses" in desc:
                    meses = 2

            if meses:
                fecha = extraer_fecha_de_texto(texto_completo)
                if fecha:
                    vig = validar_vigencia(fecha, meses)
                    resultado["validaciones"].append({"campo": "vigencia", **vig})
                    if not vig["valido"]:
                        resultado["estado_ia"]  = "rechazado"
                        resultado["mensaje_ia"] = vig["mensaje"]
                    else:
                        resultado["estado_ia"]  = "validado"
                        resultado["mensaje_ia"] = vig["mensaje"]
                else:
                    resultado["validaciones"].append({
                        "campo":   "vigencia",
                        "valido":  None,
                        "mensaje": "No se pudo detectar la fecha — verifica manualmente"
                    })
                    resultado["estado_ia"]  = "revisar"
                    resultado["mensaje_ia"] = "Fecha no detectada automáticamente — revisión manual requerida"

        # Estado final si no se asignó
        if resultado["estado_ia"] == "pendiente":
            if all(v.get("valido") is not False for v in resultado["validaciones"]):
                resultado["estado_ia"]  = "validado"
                resultado["mensaje_ia"] = "Documento válido"
            else:
                resultado["estado_ia"]  = "revisar"
                resultado["mensaje_ia"] = "Revisar manualmente"

    except Exception as e:
        print(f">>> OCR error: {e}")
        resultado["estado_ia"]  = "error"
        resultado["mensaje_ia"] = f"Error al analizar: {str(e)[:100]}"

    return resultado