import os
import asyncio
import httpx

async def process_document_ocr(blob_url: str, doc_tipo: dict) -> dict:
    endpoint = os.getenv("AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT")
    key      = os.getenv("AZURE_DOCUMENT_INTELLIGENCE_KEY")

    nombre_doc = doc_tipo.get("nombre", "").lower()
    if any(x in nombre_doc for x in ["ine", "credencial", "pasaporte"]):
        model_id = "prebuilt-idDocument"
    elif any(x in nombre_doc for x in ["constancia", "fiscal", "rfc"]):
        model_id = "prebuilt-document"
    else:
        model_id = "prebuilt-document"

    analyze_url = f"{endpoint}/documentintelligence/documentModels/{model_id}:analyze?api-version=2024-02-29-preview"

    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            analyze_url,
            headers={"Ocp-Apim-Subscription-Key": key, "Content-Type": "application/json"},
            json={"urlSource": blob_url},
        )

        if response.status_code not in (200, 202):
            raise RuntimeError(f"Azure OCR error {response.status_code}: {response.text}")

        operation_url = response.headers.get("Operation-Location")
        if not operation_url:
            raise RuntimeError("No se recibió Operation-Location de Azure")

        # Polling
        for _ in range(30):
            await asyncio.sleep(2)
            result_resp = await client.get(
                operation_url,
                headers={"Ocp-Apim-Subscription-Key": key},
            )
            result_data = result_resp.json()

            if result_data.get("status") == "succeeded":
                return _extraer_campos(result_data, model_id)
            elif result_data.get("status") == "failed":
                raise RuntimeError("Azure OCR falló")

    return {"campos": {}}


def _extraer_campos(result_data: dict, model_id: str) -> dict:
    campos = {}
    try:
        docs = result_data.get("analyzeResult", {}).get("documents", [])

        if model_id == "prebuilt-idDocument" and docs:
            fields = docs[0].get("fields", {})
            campo_map = {
                "FirstName":        "nombre",
                "LastName":         "apellido",
                "DocumentNumber":   "clave_elector",
                "DateOfBirth":      "fecha_nacimiento",
                "DateOfExpiration": "fecha_vigencia",
                "Address":          "domicilio",
                "PersonalNumber":   "curp",
            }
            for az_field, nuestro_campo in campo_map.items():
                if az_field in fields:
                    valor = fields[az_field]
                    campos[nuestro_campo] = valor.get("valueString") or valor.get("content", "") if isinstance(valor, dict) else str(valor)

            if "nombre" in campos and "apellido" in campos:
                campos["nombre_completo"] = f"{campos['nombre']} {campos['apellido']}".strip()

        else:
            # Para otros documentos extraer texto raw
            pages = result_data.get("analyzeResult", {}).get("pages", [])
            texto = ""
            for page in pages:
                for line in page.get("lines", []):
                    texto += line.get("content", "") + "\n"
            campos["texto_raw"] = texto[:3000]

    except Exception as e:
        campos["error"] = str(e)

    return {"campos": campos}