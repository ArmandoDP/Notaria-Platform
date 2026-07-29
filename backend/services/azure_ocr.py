import os
import json
import base64
import httpx
from typing import Optional

# ── Configuración Azure ───────────────────────────────────────────────────────
AZURE_ENDPOINT   = os.getenv("AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT")
AZURE_KEY        = os.getenv("AZURE_DOCUMENT_INTELLIGENCE_KEY")
AZURE_OAI_BASE   = os.getenv("AZURE_OPENAI_ENDPOINT")
AZURE_OAI_KEY    = os.getenv("AZURE_OPENAI_KEY")
AZURE_OAI_DEPLOY = os.getenv("AZURE_OPENAI_DEPLOYMENT", "notaria-ai")

# ── Documentos permanentes — sin validación de vigencia ───────────────────────
DOCS_PERMANENTES = {"acta_nacimiento", "acta_matrimonio", "escritura", "poder_notarial", "acta_constitutiva"}

# ── Reglas de vigencia por tipo ───────────────────────────────────────────────
REGLAS_VIGENCIA = {
    "ine":                    {"meses": None,  "modelo": "prebuilt-idDocument", "usa_expiry": True },
    "curp":                   {"meses": 6,     "modelo": "prebuilt-read",       "usa_expiry": False},
    "constancia_fiscal":      {"meses": 3,     "modelo": "prebuilt-read",       "usa_expiry": False},
    "comprobante_domicilio":  {"meses": 3,     "modelo": "prebuilt-read",       "usa_expiry": False},
    "acta_nacimiento":        {"meses": None,  "modelo": "prebuilt-read",       "usa_expiry": False},
    "acta_matrimonio":        {"meses": None,  "modelo": "prebuilt-read",       "usa_expiry": False},
    "identificacion_oficial": {"meses": None,  "modelo": "prebuilt-idDocument", "usa_expiry": True },
    "pasaporte":              {"meses": None,  "modelo": "prebuilt-idDocument", "usa_expiry": True },
    "acta_constitutiva":      {"meses": None,  "modelo": "prebuilt-read",       "usa_expiry": False},
    "poder_notarial":         {"meses": None,  "modelo": "prebuilt-read",       "usa_expiry": False},
    "default":                {"meses": None,  "modelo": "prebuilt-read",       "usa_expiry": False},
}

# ── Prompts de extracción por tipo de documento ───────────────────────────────
PROMPTS_EXTRACCION = {
    "ine": """Eres un extractor de datos notariales mexicano. Analiza esta Credencial para Votar (INE/IFE) y extrae TODOS los campos disponibles.

Devuelve SOLO un JSON con esta estructura exacta (sin markdown, sin explicaciones):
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
    "ine.cic_ocr": {"valor": "", "confianza": 0.0, "critico": false},
    "ine.emision": {"valor": "", "confianza": 0.0, "critico": false}
  },
  "vigente": true,
  "observaciones": ""
}
Reglas:
- Nombres en MAYÚSCULAS con acentos
- CURP: exactamente 18 caracteres alfanuméricos
- Fecha en formato ISO 8601 (AAAA-MM-DD)
- Si no encuentras un campo, deja valor vacío y confianza 0.0
- Si la INE está vencida (vigencia < año actual), vigente = false
- Si la vigencia dice "PERMANENTE" o "INDEFINIDA", vigente = true siempre
- Las tarjetas de residente permanente NO vencen — si ves "RESIDENTE PERMANENTE" vigente = true
- Solo marca vigente = false si hay una fecha explícita de vencimiento anterior a hoy""",

    "curp": """Eres un extractor de datos notariales mexicano. Analiza esta Constancia de CURP y extrae todos los campos.

Devuelve SOLO un JSON (sin markdown):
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
Reglas:
- CURP: exactamente 18 caracteres
- Nombres en MAYÚSCULAS con acentos
- Fechas en ISO 8601""",

    "constancia_fiscal": """Eres un extractor de datos notariales mexicano. Analiza esta Constancia de Situación Fiscal del SAT y extrae todos los campos.

Devuelve SOLO un JSON (sin markdown):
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
    "fiscal.fecha_actualizacion": {"valor": "AAAA-MM-DD", "confianza": 0.0, "critico": false},
    "fiscal.fecha_emision": {"valor": "AAAA-MM-DD", "confianza": 0.0, "critico": false}
  },
  "vigente": true,
  "observaciones": ""
}
Reglas:
- RFC: 12 caracteres para personas morales, 13 para físicas
- Si la fecha de emisión es mayor a 3 meses, vigente = false""",

    "comprobante_domicilio": """Eres un extractor de datos notariales mexicano. Analiza este comprobante de domicilio y extrae todos los campos.

Devuelve SOLO un JSON (sin markdown):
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
    "domicilio.num_servicio": {"valor": "", "confianza": 0.0, "critico": false},
    "domicilio.periodo": {"valor": "", "confianza": 0.0, "critico": false},
    "domicilio.fecha_emision": {"valor": "AAAA-MM-DD", "confianza": 0.0, "critico": true}
  },
  "vigente": true,
  "observaciones": ""
}
Reglas:
- Si la fecha de emisión es mayor a 3 meses, vigente = false""",

    "acta_nacimiento": """Eres un extractor de datos notariales mexicano. Analiza esta Acta de Nacimiento y extrae todos los campos.

Devuelve SOLO un JSON (sin markdown):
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
    "acta_nac.entidad_registro": {"valor": "", "confianza": 0.0, "critico": false},
    "acta_nac.municipio_registro": {"valor": "", "confianza": 0.0, "critico": false},
    "acta_nac.numero_acta": {"valor": "", "confianza": 0.0, "critico": true},
    "acta_nac.libro": {"valor": "", "confianza": 0.0, "critico": false},
    "acta_nac.foja": {"valor": "", "confianza": 0.0, "critico": false},
    "acta_nac.fecha_registro": {"valor": "AAAA-MM-DD", "confianza": 0.0, "critico": false},
    "acta_nac.cadena_digital": {"valor": "", "confianza": 0.0, "critico": false}
  },
  "vigente": true,
  "observaciones": ""
}
Reglas:
- Nombres en MAYÚSCULAS con acentos
- Fechas en ISO 8601
- Documento permanente, siempre vigente""",

    "acta_matrimonio": """Eres un extractor de datos notariales mexicano. Analiza esta Acta de Matrimonio y extrae todos los campos.

Devuelve SOLO un JSON (sin markdown):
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
Reglas:
- Nombres en MAYÚSCULAS con acentos
- CURP: exactamente 18 caracteres
- Documento permanente, siempre vigente
- Régimen patrimonial y anotaciones marginales SIEMPRE críticos""",

    "identificacion_oficial": """Eres un extractor de datos notariales mexicano. Analiza esta identificación oficial y extrae todos los campos disponibles.

Devuelve SOLO un JSON (sin markdown):
{
  "tipo_detectado": "identificacion_oficial",
  "confianza_general": 0.0-1.0,
  "campos": {
    "id_oficial.tipo": {"valor": "INE, PASAPORTE, LICENCIA, RESIDENTE_PERMANENTE, FM2, FM3 u OTRO", "confianza": 0.0, "critico": true},
    "id_oficial.nombre_completo": {"valor": "", "confianza": 0.0, "critico": true},
    "id_oficial.curp": {"valor": "", "confianza": 0.0, "critico": true},
    "id_oficial.fecha_nacimiento": {"valor": "AAAA-MM-DD", "confianza": 0.0, "critico": true},
    "id_oficial.sexo": {"valor": "H o M", "confianza": 0.0, "critico": false},
    "id_oficial.vigencia": {"valor": "AAAA-MM-DD o AAAA", "confianza": 0.0, "critico": true},
    "id_oficial.nacionalidad": {"valor": "", "confianza": 0.0, "critico": false},
    "id_oficial.numero_documento": {"valor": "", "confianza": 0.0, "critico": false},
    "id_oficial.condicion_estancia": {"valor": "", "confianza": 0.0, "critico": false},
  },
  "vigente": true,
  "observaciones": ""
}""",
}

# Prompt genérico para documentos no clasificados
PROMPT_GENERICO = """Eres un extractor de datos notariales mexicano. Analiza este documento y:
1. Identifica qué tipo de documento es
2. Extrae todos los datos relevantes que encuentres

Devuelve SOLO un JSON (sin markdown):
{
  "tipo_detectado": "tipo del documento",
  "confianza_general": 0.0-1.0,
  "campos": {
    "texto_completo": {"valor": "texto extraído completo", "confianza": 0.9, "critico": false}
  },
  "vigente": true,
  "observaciones": "cualquier observación relevante"
}"""


async def extraer_texto_azure(contenido: bytes, content_type: str, modelo: str = "prebuilt-read") -> str:
    """Extrae texto usando Azure Document Intelligence"""
    if not AZURE_ENDPOINT or not AZURE_KEY:
        return ""
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            url    = f"{AZURE_ENDPOINT}/documentintelligence/documentModels/{modelo}:analyze?api-version=2024-02-29-preview"
            resp   = await client.post(url, headers={"Ocp-Apim-Subscription-Key": AZURE_KEY, "Content-Type": content_type}, content=contenido)
            if resp.status_code != 202:
                return ""
            op_url = resp.headers.get("Operation-Location", "")
            if not op_url:
                return ""
            import asyncio
            for _ in range(30):
                await asyncio.sleep(2)
                poll = await client.get(op_url, headers={"Ocp-Apim-Subscription-Key": AZURE_KEY})
                data = poll.json()
                if data.get("status") == "succeeded":
                    pages = data.get("analyzeResult", {}).get("pages", [])
                    lines = []
                    for page in pages:
                        for line in page.get("lines", []):
                            lines.append(line.get("content", ""))
                    return "\n".join(lines)
                elif data.get("status") == "failed":
                    return ""
    except Exception as e:
        print(f">>> Azure DI error: {e}")
        return ""
    return ""


async def analizar_con_gpt(texto: str, tipo_doc: str, imagen_base64: str = None) -> dict:
    """Extrae campos estructurados usando GPT-4o"""
    if not AZURE_OAI_BASE or not AZURE_OAI_KEY:
        return {"tipo_detectado": tipo_doc, "confianza_general": 0.0, "campos": {"texto_completo": {"valor": texto, "confianza": 0.5, "critico": False}}, "vigente": True, "observaciones": ""}

    prompt_sistema = PROMPTS_EXTRACCION.get(tipo_doc, PROMPT_GENERICO)

    messages = [{"role": "system", "content": prompt_sistema}]

    # Si tenemos imagen, mandamos imagen + texto
    if imagen_base64:
        messages.append({
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{imagen_base64}", "detail": "high"}},
                {"type": "text",  "text": f"Texto extraído por OCR:\n{texto}\n\nExtrae todos los campos del documento."}
            ]
        })
    else:
        messages.append({"role": "user", "content": f"Texto del documento:\n{texto}\n\nExtrae todos los campos."})

    try:
        async with httpx.AsyncClient(timeout=60) as client:
            url  = f"{AZURE_OAI_BASE}/openai/deployments/{AZURE_OAI_DEPLOY}/chat/completions?api-version=2024-02-01"
            resp = await client.post(url, headers={"api-key": AZURE_OAI_KEY, "Content-Type": "application/json"}, json={"messages": messages, "max_tokens": 2000, "temperature": 0.1})
            if resp.status_code != 200:
                print(f">>> GPT error: {resp.status_code} {resp.text[:200]}")
                return {}
            content = resp.json()["choices"][0]["message"]["content"].strip()
            # Limpiar markdown si viene
            content = content.replace("```json", "").replace("```", "").strip()
            return json.loads(content)
    except Exception as e:
        print(f">>> GPT parsing error: {e}")
        return {}


async def analizar_documento(
    contenido:            bytes,
    content_type:         str,
    tipo:                 str,
    descripcion_vigencia: str = "",
    nombre_archivo:       str = "",
) -> dict:
    """
    Pipeline principal de análisis de documentos.
    Retorna el dict completo para guardar en datos_ocr.
    """
    # Detectar tipo por nombre si viene como "default"
    if tipo == "default" and nombre_archivo:
        nombre_lower = nombre_archivo.lower()
        if any(x in nombre_lower for x in ["ine", "credencial", "ifes"]):
            tipo = "ine"
        elif "curp" in nombre_lower:
            tipo = "curp"
        elif any(x in nombre_lower for x in ["fiscal", "sat", "cif", "rfc"]):
            tipo = "constancia_fiscal"
        elif any(x in nombre_lower for x in ["domicilio", "cfe", "agua", "luz"]):
            tipo = "comprobante_domicilio"
        elif "nacimiento" in nombre_lower:
            tipo = "acta_nacimiento"
        elif "matrimonio" in nombre_lower:
            tipo = "acta_matrimonio"

    regla   = REGLAS_VIGENCIA.get(tipo, REGLAS_VIGENCIA["default"])
    modelo  = regla["modelo"]

    # 1. Extraer texto con Azure Document Intelligence
    print(f">>> Extrayendo texto con Azure DI: modelo={modelo}")
    texto = await extraer_texto_azure(contenido, content_type, modelo)
    print(f">>> Texto extraído: {len(texto)} chars")

    # Si no extrajo nada con el modelo principal, intentar con prebuilt-read
    if len(texto) < 10 and modelo != "prebuilt-read":
        print(f">>> Fallback a prebuilt-read")
        texto = await extraer_texto_azure(contenido, content_type, "prebuilt-read")
        print(f">>> Texto con fallback: {len(texto)} chars")

    # Si sigue sin texto y es PDF — convertir a imagen
    if len(texto) < 10 and content_type == "application/pdf":
        print(f">>> PDF escaneado — convirtiendo a imagen")
        try:
            import fitz  # PyMuPDF
            doc_pdf = fitz.open(stream=contenido, filetype="pdf")
            page    = doc_pdf[0]
            mat     = fitz.Matrix(2, 2)  # 2x zoom para mejor calidad
            pix     = page.get_pixmap(matrix=mat)
            imagen_b64 = base64.b64encode(pix.tobytes("jpeg")).decode()
            print(f">>> PDF convertido a imagen: {len(imagen_b64)} chars")
        except Exception as e:
            print(f">>> Error convirtiendo PDF: {e}")
            imagen_b64 = None

    # 2. Preparar imagen en base64 si es imagen
    imagen_b64 = None
    if content_type.startswith("image/"):
        imagen_b64 = base64.b64encode(contenido).decode()

    # 3. Analizar con GPT-4o para extraer campos estructurados
    print(f">>> Analizando con GPT-4o: tipo={tipo}")
    resultado = await analizar_con_gpt(texto, tipo, imagen_b64)

    if not resultado:
        resultado = {
            "tipo_detectado": tipo,
            "confianza_general": 0.0,
            "campos": {"texto_completo": {"valor": texto, "confianza": 0.5, "critico": False}},
            "vigente": True,
            "observaciones": "Error en extracción estructurada"
        }

    # 4. Validaciones adicionales
    campos      = resultado.get("campos", {})
    confianza   = resultado.get("confianza_general", 0.0)
    vigente     = resultado.get("vigente", True)
    observaciones = resultado.get("observaciones", "")

    # Validar CURP si existe
    for clave, campo in campos.items():
        if "curp" in clave.lower():
            curp_val = campo.get("valor", "")
            if curp_val and len(curp_val) != 18:
                campo["confianza"] = min(campo.get("confianza", 0), 0.5)
                campo["observacion"] = f"CURP inválido: {len(curp_val)} caracteres"

    # Validar RFC si existe
    for clave, campo in campos.items():
        if "rfc" in clave.lower():
            rfc_val = campo.get("valor", "")
            if rfc_val and len(rfc_val) not in (12, 13):
                campo["confianza"] = min(campo.get("confianza", 0), 0.5)
                campo["observacion"] = f"RFC inválido: {len(rfc_val)} caracteres"

    # Determinar estado IA
    campos_criticos_sin_validar = [
        k for k, v in campos.items()
        if v.get("critico") and not v.get("valor")
    ]

    if not vigente:
        estado_ia  = "rechazado"
        mensaje_ia = "Documento vencido"
    elif len(campos_criticos_sin_validar) > 2:
        estado_ia  = "revision_requerida"
        mensaje_ia = f"Faltan campos críticos: {', '.join(campos_criticos_sin_validar[:3])}"
    elif confianza >= 0.85:
        estado_ia  = "validado"
        mensaje_ia = "Documento válido"
    else:
        estado_ia  = "revision_requerida"
        mensaje_ia = f"Confianza baja: {confianza:.0%}"

    return {
        "tipo_doc":     resultado.get("tipo_detectado", tipo),
        "confianza":    confianza,
        "estado_ia":    estado_ia,
        "mensaje_ia":   mensaje_ia,
        "vigente":      vigente,
        "campos":       campos,
        "texto_ocr":    texto,
        "observaciones": observaciones,
        "validaciones": [],
    }