import os
import json
import base64
import httpx
from typing import Optional
from datetime import datetime

# ── Configuración Azure OpenAI ────────────────────────────────────────────────
AZURE_OAI_BASE   = os.getenv("AZURE_OPENAI_ENDPOINT")
AZURE_OAI_KEY    = os.getenv("AZURE_OPENAI_KEY")
AZURE_OAI_DEPLOY = os.getenv("AZURE_OPENAI_DEPLOYMENT", "notaria-ai")


# ── Normalización de caracteres OCR (Ceros vs Letras O/D/Q) ───────────────────
def _normalizar_ceros_y_o(texto: str, es_curp: bool = False, es_rfc: bool = False) -> str:
    """
    Corrige la confusión de OCR entre '0' y 'O'/'Q'/'D' según las reglas de formato de CURP y RFC.
    """
    if not texto:
        return ""
    
    texto = str(texto).upper().strip()
    
    # Normalización de CURP (18 caracteres)
    if es_curp and len(texto) == 18:
        chars = list(texto)
        # Posiciones 4 a 9 son dígitos de la fecha de nacimiento (AAMMDD)
        for idx in range(4, 10):
            if chars[idx] in ("O", "Q", "D"):
                chars[idx] = "0"
        # Posición 17 (penúltimo dígito) siempre es numérico (0-9)
        if chars[17] in ("O", "Q", "D"):
            chars[17] = "0"
        return "".join(chars)
        
    # Normalización de RFC (12 o 13 caracteres)
    if es_rfc and len(texto) in (12, 13):
        chars = list(texto)
        # Persona física (13 chars) -> fecha inicia en índice 4
        # Persona moral (12 chars)  -> fecha inicia en índice 3
        offset = 4 if len(texto) == 13 else 3
        for idx in range(offset, offset + 6):
            if chars[idx] in ("O", "Q", "D"):
                chars[idx] = "0"
        return "".join(chars)
        
    return texto

# ── Documentos permanentes ────────────────────────────────────────────────────
DOCS_PERMANENTES = {"acta_nacimiento", "acta_matrimonio", "escritura", "poder_notarial", "acta_constitutiva"}

# ── Prompts por tipo de documento ─────────────────────────────────────────────
PROMPTS_EXTRACCION = {
    "ine": """Analiza esta Credencial para Votar (INE/IFE) mexicana y extrae TODOS los campos visibles.
Devuelve SOLO JSON sin markdown:
{
  "tipo_detectado": "ine",
  "confianza_general": 0.0-1.0,
  "campos": {
    "ine.nombre": {"valor": "", "confianza": 0.0, "critico": true},
    "ine.apellido_paterno": {"valor": "", "confianza": 0.0, "critico": true},
    "ine.apellido_materno": {"valor": "", "confianza": 0.0, "critico": true},
    "ine.curp": {"valor": "", "confianza": 0.0, "critico": true},
    "ine.clave_elector": {"valor": "", "confianza": 0.0, "critico": false},
    "ine.fecha_nacimiento": {"valor": "AAAA-MM-DD", "confianza": 0.0, "critico": true},
    "ine.sexo": {"valor": "H o M", "confianza": 0.0, "critico": false},
    "ine.domicilio": {"valor": "", "confianza": 0.0, "critico": false},
    "ine.seccion": {"valor": "", "confianza": 0.0, "critico": false},
    "ine.vigencia": {"valor": "AAAA", "confianza": 0.0, "critico": true},
    "ine.cic_ocr": {"valor": "", "confianza": 0.0, "critico": false}
  },
  "vigente": true,
  "observaciones": ""
}
Reglas: nombres en MAYÚSCULAS, CURP exactamente 18 chars, fechas ISO 8601, si vigencia < año actual vigente=false""",

    "curp": """Analiza esta Constancia de CURP mexicana y extrae todos los campos.
Devuelve SOLO JSON sin markdown:
{
  "tipo_detectado": "curp",
  "confianza_general": 0.0-1.0,
  "campos": {
    "curp.clave": {"valor": "", "confianza": 0.0, "critico": true},
    "curp.nombre": {"valor": "", "confianza": 0.0, "critico": true},
    "curp.apellido_paterno": {"valor": "", "confianza": 0.0, "critico": true},
    "curp.apellido_materno": {"valor": "", "confianza": 0.0, "critico": true},
    "curp.sexo": {"valor": "H o M", "confianza": 0.0, "critico": false},
    "curp.fecha_nacimiento": {"valor": "AAAA-MM-DD", "confianza": 0.0, "critico": true},
    "curp.entidad_nacimiento": {"valor": "", "confianza": 0.0, "critico": false},
    "curp.nacionalidad": {"valor": "", "confianza": 0.0, "critico": false},
    "curp.folio": {"valor": "", "confianza": 0.0, "critico": false},
    "curp.fecha_emision": {"valor": "AAAA-MM-DD", "confianza": 0.0, "critico": false}
  },
  "vigente": true,
  "observaciones": ""
}
Reglas: CURP exactamente 18 chars, nombres en MAYÚSCULAS, fechas ISO 8601""",

    "constancia_fiscal": """Analiza esta Constancia de Situación Fiscal del SAT mexicano y extrae todos los campos.
Devuelve SOLO JSON sin markdown:
{
  "tipo_detectado": "constancia_fiscal",
  "confianza_general": 0.0-1.0,
  "campos": {
    "fiscal.rfc": {"valor": "", "confianza": 0.0, "critico": true},
    "fiscal.nombre_razon_social": {"valor": "", "confianza": 0.0, "critico": true},
    "fiscal.id_cif": {"valor": "", "confianza": 0.0, "critico": false},
    "fiscal.regimen": {"valor": "", "confianza": 0.0, "critico": true},
    "fiscal.estatus_padron": {"valor": "ACTIVO o SUSPENDIDO", "confianza": 0.0, "critico": true},
    "fiscal.domicilio": {"valor": "", "confianza": 0.0, "critico": true},
    "fiscal.cp": {"valor": "", "confianza": 0.0, "critico": true},
    "fiscal.fecha_inicio_ops": {"valor": "AAAA-MM-DD", "confianza": 0.0, "critico": false},
    "fiscal.fecha_emision": {"valor": "AAAA-MM-DD", "confianza": 0.0, "critico": false}
  },
  "vigente": true,
  "observaciones": ""
}
Reglas: RFC 12 chars moral / 13 física, si fecha_emision > 3 meses vigente=false""",

    "comprobante_domicilio": """Analiza este comprobante de domicilio mexicano y extrae todos los campos.
Devuelve SOLO JSON sin markdown:
{
  "tipo_detectado": "comprobante_domicilio",
  "confianza_general": 0.0-1.0,
  "campos": {
    "domicilio.tipo": {"valor": "CFE, AGUA, PREDIAL o TEL", "confianza": 0.0, "critico": false},
    "domicilio.titular": {"valor": "", "confianza": 0.0, "critico": true},
    "domicilio.calle": {"valor": "", "confianza": 0.0, "critico": true},
    "domicilio.num_ext": {"valor": "", "confianza": 0.0, "critico": true},
    "domicilio.num_int": {"valor": "", "confianza": 0.0, "critico": false},
    "domicilio.colonia": {"valor": "", "confianza": 0.0, "critico": true},
    "domicilio.cp": {"valor": "", "confianza": 0.0, "critico": true},
    "domicilio.municipio": {"valor": "", "confianza": 0.0, "critico": true},
    "domicilio.estado": {"valor": "", "confianza": 0.0, "critico": true},
    "domicilio.periodo": {"valor": "", "confianza": 0.0, "critico": false},
    "domicilio.fecha_emision": {"valor": "AAAA-MM-DD", "confianza": 0.0, "critico": true}
  },
  "vigente": true,
  "observaciones": ""
}
Reglas: si fecha_emision > 3 meses vigente=false""",

    "acta_nacimiento": """Analiza esta Acta de Nacimiento mexicana y extrae todos los campos.
Devuelve SOLO JSON sin markdown:
{
  "tipo_detectado": "acta_nacimiento",
  "confianza_general": 0.0-1.0,
  "campos": {
    "acta_nac.curp": {"valor": "", "confianza": 0.0, "critico": true},
    "acta_nac.nombre_completo": {"valor": "", "confianza": 0.0, "critico": true},
    "acta_nac.fecha_nacimiento": {"valor": "AAAA-MM-DD", "confianza": 0.0, "critico": true},
    "acta_nac.lugar_nacimiento": {"valor": "", "confianza": 0.0, "critico": false},
    "acta_nac.sexo": {"valor": "H o M", "confianza": 0.0, "critico": false},
    "acta_nac.padre": {"valor": "", "confianza": 0.0, "critico": false},
    "acta_nac.madre": {"valor": "", "confianza": 0.0, "critico": false},
    "acta_nac.numero_acta": {"valor": "", "confianza": 0.0, "critico": true},
    "acta_nac.libro": {"valor": "", "confianza": 0.0, "critico": false},
    "acta_nac.fecha_registro": {"valor": "AAAA-MM-DD", "confianza": 0.0, "critico": false},
    "acta_nac.cadena_digital": {"valor": "", "confianza": 0.0, "critico": false}
  },
  "vigente": true,
  "observaciones": ""
}
Reglas: documento permanente vigente=true siempre, nombres MAYÚSCULAS""",

    "acta_matrimonio": """Analiza esta Acta de Matrimonio mexicana y extrae todos los campos.
Devuelve SOLO JSON sin markdown:
{
  "tipo_detectado": "acta_matrimonio",
  "confianza_general": 0.0-1.0,
  "campos": {
    "matrimonio.conyuge_1": {"valor": "", "confianza": 0.0, "critico": true},
    "matrimonio.curp_1": {"valor": "", "confianza": 0.0, "critico": true},
    "matrimonio.conyuge_2": {"valor": "", "confianza": 0.0, "critico": true},
    "matrimonio.curp_2": {"valor": "", "confianza": 0.0, "critico": true},
    "matrimonio.regimen": {"valor": "SOCIEDAD o SEPARACION", "confianza": 0.0, "critico": true},
    "matrimonio.fecha": {"valor": "AAAA-MM-DD", "confianza": 0.0, "critico": true},
    "matrimonio.entidad": {"valor": "", "confianza": 0.0, "critico": false},
    "matrimonio.oficialia": {"valor": "", "confianza": 0.0, "critico": false},
    "matrimonio.libro_acta_foja": {"valor": "", "confianza": 0.0, "critico": false},
    "matrimonio.anotaciones": {"valor": "", "confianza": 0.0, "critico": true}
  },
  "vigente": true,
  "observaciones": ""
}
Reglas: documento permanente vigente=true siempre, nombres MAYÚSCULAS, CURP 18 chars""",

    "identificacion_oficial": """Analiza esta identificación oficial y extrae todos los campos. Puede ser INE, pasaporte, licencia, tarjeta de residente permanente, FM2, FM3 u otro documento de identidad.
Devuelve SOLO JSON sin markdown:
{
  "tipo_detectado": "identificacion_oficial",
  "confianza_general": 0.0-1.0,
  "campos": {
    "id_oficial.tipo": {"valor": "INE, PASAPORTE, LICENCIA, RESIDENTE_PERMANENTE, FM2, FM3 u OTRO", "confianza": 0.0, "critico": true},
    "id_oficial.nombre_completo": {"valor": "", "confianza": 0.0, "critico": true},
    "id_oficial.curp": {"valor": "", "confianza": 0.0, "critico": false},
    "id_oficial.fecha_nacimiento": {"valor": "AAAA-MM-DD", "confianza": 0.0, "critico": true},
    "id_oficial.sexo": {"valor": "H o M", "confianza": 0.0, "critico": false},
    "id_oficial.nacionalidad": {"valor": "", "confianza": 0.0, "critico": false},
    "id_oficial.numero_documento": {"valor": "", "confianza": 0.0, "critico": false},
    "id_oficial.condicion_estancia": {"valor": "", "confianza": 0.0, "critico": false},
    "id_oficial.vigencia": {"valor": "AAAA-MM-DD o AAAA o PERMANENTE", "confianza": 0.0, "critico": true}
  },
  "vigente": true,
  "observaciones": ""
}
Reglas: si vigencia dice PERMANENTE o INDEFINIDA vigente=true siempre, solo vigente=false si hay fecha explícita anterior a hoy""",
}

PROMPT_GENERICO = """Analiza este documento y extrae toda la información relevante.
Devuelve SOLO JSON sin markdown:
{
  "tipo_detectado": "tipo del documento",
  "confianza_general": 0.0-1.0,
  "campos": {
    "texto_completo": {"valor": "texto extraído", "confianza": 0.9, "critico": false}
  },
  "vigente": true,
  "observaciones": ""
}"""


def _pdf_a_imagen_b64(contenido: bytes) -> Optional[str]:
    try:
        import pymupdf
        doc  = pymupdf.open(stream=contenido, filetype="pdf")
        page = doc[0]
        mat  = pymupdf.Matrix(1.5, 1.5)  # ← bajar de 2.5 a 1.5
        pix  = page.get_pixmap(matrix=mat)
        # Comprimir más el JPEG
        return base64.b64encode(pix.tobytes("jpeg", jpg_quality=75)).decode()
    except Exception as e:
        print(f">>> Error convirtiendo PDF: {e}")
        return None


async def analizar_con_vision(imagen_b64: str, tipo: str) -> dict:
    """Usa GPT-4o Vision para extraer campos estructurados de una imagen"""
    if not AZURE_OAI_BASE or not AZURE_OAI_KEY:
        print(">>> Azure OpenAI no configurado")
        return {}

    prompt = PROMPTS_EXTRACCION.get(tipo, PROMPT_GENERICO)

    messages = [{
        "role": "user",
        "content": [
            {
                "type": "image_url",
                "image_url": {
                    "url":    f"data:image/jpeg;base64,{imagen_b64}",
                    "detail": "high"
                }
            },
            {
                "type": "text",
                "text": prompt
            }
        ]
    }]

    try:
        async with httpx.AsyncClient(timeout=60) as client:
            url  = f"{AZURE_OAI_BASE}/openai/deployments/{AZURE_OAI_DEPLOY}/chat/completions?api-version=2024-02-01"
            resp = await client.post(
                url,
                headers={"api-key": AZURE_OAI_KEY, "Content-Type": "application/json"},
                json={"messages": messages, "max_tokens": 2000, "temperature": 0.1}
            )
            if resp.status_code != 200:
                print(f">>> GPT error {resp.status_code}: {resp.text[:200]}")
                return {}

            content = resp.json()["choices"][0]["message"]["content"].strip()
            content = content.replace("```json", "").replace("```", "").strip()
            resultado = json.loads(content)
            print(f">>> GPT resultado: tipo={resultado.get('tipo_detectado')} confianza={resultado.get('confianza_general')}")
            return resultado

    except Exception as e:
        print(f">>> GPT Vision error: {e}")
        return {}


async def analizar_documento(
    contenido:            bytes,
    content_type:         str,
    tipo:                 str,
    descripcion_vigencia: str = "",
    nombre_archivo:       str = "",
) -> dict:
    """
    Pipeline principal — usa GPT-4o Vision directamente.
    1. Si es imagen → base64 → GPT-4o Vision
    2. Si es PDF → convertir a imagen → base64 → GPT-4o Vision
    """
    # Detectar tipo por nombre si viene como default
    if tipo == "default" and nombre_archivo:
        nombre_lower = nombre_archivo.lower()
        if any(x in nombre_lower for x in ["ine", "credencial"]):
            tipo = "ine"
        elif "curp" in nombre_lower:
            tipo = "curp"
        elif any(x in nombre_lower for x in ["fiscal", "sat", "rfc", "cif"]):
            tipo = "constancia_fiscal"
        elif any(x in nombre_lower for x in ["domicilio", "cfe", "agua", "luz", "comprobante"]):
            tipo = "comprobante_domicilio"
        elif "nacimiento" in nombre_lower:
            tipo = "acta_nacimiento"
        elif "matrimonio" in nombre_lower:
            tipo = "acta_matrimonio"
        elif any(x in nombre_lower for x in ["identificacion", "identificación", "pasaporte"]):
            tipo = "identificacion_oficial"

    print(f">>> Analizando con GPT-4o Vision: tipo={tipo}")

    # Convertir a imagen base64
    imagen_b64 = None

    if content_type.startswith("image/"):
        # Ya es imagen
        imagen_b64 = base64.b64encode(contenido).decode()
        print(f">>> Imagen directa: {len(imagen_b64)} chars")

    elif content_type == "application/pdf" or nombre_archivo.lower().endswith(".pdf"):
        # Convertir PDF a imagen
        imagen_b64 = _pdf_a_imagen_b64(contenido)
        if imagen_b64:
            print(f">>> PDF convertido a imagen: {len(imagen_b64)} chars")
        else:
            print(f">>> No se pudo convertir PDF — usando texto plano")

    if not imagen_b64:
        # Fallback — marcar para revisión manual
        return {
            "tipo_doc":      tipo,
            "confianza":     0.0,
            "estado_ia":     "revision_requerida",
            "mensaje_ia":    "No se pudo procesar el archivo. Sube una imagen clara o PDF legible.",
            "vigente":       True,
            "campos":        {},
            "texto_ocr":     "",
            "observaciones": "Error al procesar archivo",
            "validaciones":  [],
        }

    # Analizar con GPT-4o Vision
    resultado = await analizar_con_vision(imagen_b64, tipo)

    if not resultado:
        return {
            "tipo_doc":      tipo,
            "confianza":     0.0,
            "estado_ia":     "revision_requerida",
            "mensaje_ia":    "Error al analizar con IA. Intenta de nuevo.",
            "vigente":       True,
            "campos":        {},
            "texto_ocr":     "",
            "observaciones": "Error en GPT-4o Vision",
            "validaciones":  [],
        }

    campos    = resultado.get("campos", {})
    confianza = resultado.get("confianza_general", 0.0)
    vigente   = resultado.get("vigente", True)

    # Documentos permanentes nunca vencen
    if tipo in DOCS_PERMANENTES:
        vigente = True

    # Normalizar ceros/O y validar CURP / RFC en los campos extraídos
    for clave, campo in campos.items():
        if isinstance(campo, dict) and "valor" in campo:
            val = campo.get("valor", "")
            
            if "curp" in clave.lower():
                val_corregido = _normalizar_ceros_y_o(val, es_curp=True)
                campo["valor"] = val_corregido
                if len(val_corregido) != 18:
                    campo["confianza"] = min(campo.get("confianza", 0), 0.5)
                    campo["observacion"] = f"CURP inválido: {len(val_corregido)} chars"
                    
            elif "rfc" in clave.lower():
                val_corregido = _normalizar_ceros_y_o(val, es_rfc=True)
                campo["valor"] = val_corregido

    # Determinar estado IA
    campos_criticos_vacios = [
        k for k, v in campos.items()
        if isinstance(v, dict) and v.get("critico") and not v.get("valor")
    ]

    if not vigente:
        estado_ia  = "rechazado"
        mensaje_ia = "Documento vencido"
    elif len(campos_criticos_vacios) > 2:
        estado_ia  = "revision_requerida"
        mensaje_ia = f"Faltan campos críticos: {', '.join(campos_criticos_vacios[:3])}"
    elif confianza >= 0.85:
        estado_ia  = "validado"
        mensaje_ia = "Documento válido"
    else:
        estado_ia  = "revision_requerida"
        mensaje_ia = f"Confianza baja: {confianza:.0%}"

    return {
        "tipo_doc":      resultado.get("tipo_detectado", tipo),
        "confianza":     confianza,
        "estado_ia":     estado_ia,
        "mensaje_ia":    mensaje_ia,
        "vigente":       vigente,
        "campos":        campos,
        "texto_ocr":     "",
        "observaciones": resultado.get("observaciones", ""),
        "validaciones":  [],
    }