import os
import httpx
import json
from datetime import date

PROMPT = """Sos el asistente de validación documental de una notaría mexicana.
Analizá los datos extraídos de un documento y generá una alerta en español si:
1. El documento está vencido
2. Hay campos obligatorios que no se pudieron extraer
3. Los datos parecen inconsistentes

Si todo está bien responde ÚNICAMENTE con: OK
Si hay problema, responde en máximo 2 oraciones claras para un agente administrativo."""

async def generar_alerta_ia(campos_ocr: dict, doc_tipo: dict) -> str:
    endpoint   = os.getenv("AZURE_OPENAI_ENDPOINT")
    key        = os.getenv("AZURE_OPENAI_KEY")
    deployment = os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o-mini")

    if not endpoint or not key:
        return None

    hoy = date.today().isoformat()
    campos_obligatorios = [
        c["campo"] for c in doc_tipo.get("campos_ocr", []) if c.get("requerido")
    ]
    campos_faltantes = [c for c in campos_obligatorios if not campos_ocr.get(c)]

    # Verificar vencimiento
    fecha_vigencia = campos_ocr.get("fecha_vigencia") or campos_ocr.get("fecha_vencimiento")
    vencido = False
    if fecha_vigencia:
        try:
            from datetime import datetime
            fv = datetime.strptime(str(fecha_vigencia), "%Y-%m-%d").date()
            vencido = fv < date.today()
        except:
            pass

    prompt_usuario = f"""Documento: {doc_tipo.get('nombre')}
Fecha actual: {hoy}
Datos extraídos: {json.dumps(campos_ocr, ensure_ascii=False)}
Campos obligatorios faltantes: {campos_faltantes or 'Ninguno'}
Documento vencido: {'SÍ' if vencido else 'No'}"""

    url = f"{endpoint}/openai/deployments/{deployment}/chat/completions?api-version=2024-02-01"

    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            url,
            headers={"api-key": key, "Content-Type": "application/json"},
            json={
                "messages": [
                    {"role": "system", "content": PROMPT},
                    {"role": "user",   "content": prompt_usuario},
                ],
                "max_tokens": 150,
                "temperature": 0.1,
            }
        )
        if response.status_code != 200:
            return None
        return response.json()["choices"][0]["message"]["content"].strip()