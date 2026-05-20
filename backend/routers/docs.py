from typing import Optional

from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from services.azure_storage import upload_to_blob
from services.azure_ocr import process_document_ocr
from services.azure_ai import generar_alerta_ia
from services.supabase_client import get_db
from datetime import datetime

router = APIRouter()

@router.post("/upload")
async def subir_documento(
    ticket_id:   str = Form(...),
    doc_tipo_id: str = Form(...),
    parte_id:    str = Form(None),
    archivo:     UploadFile = File(...),
):
    # Validar tipo
    allowed = {"image/jpeg", "image/png", "image/webp", "application/pdf"}
    if archivo.content_type not in allowed:
        raise HTTPException(400, "Tipo de archivo no permitido. Usa JPG, PNG o PDF")

    db = get_db()

    # Obtener config del doc tipo
    doc_tipo = db.table("doc_tipos_config").select("*").eq(
        "id", doc_tipo_id
    ).single().execute()

    if not doc_tipo.data:
        raise HTTPException(404, "Tipo de documento no encontrado")

    contenido = await archivo.read()

    # 1. Subir a Azure Blob Storage
    blob_url = await upload_to_blob(
        contenido=contenido,
        filename=archivo.filename,
        content_type=archivo.content_type,
        ticket_id=ticket_id,
        doc_tipo_id=doc_tipo_id,
    )

    # 2. OCR con Azure Document Intelligence
    datos_ocr = {}
    alerta_ia = None
    fecha_vigencia = None

    try:
        ocr_result = await process_document_ocr(
            blob_url=blob_url,
            doc_tipo=doc_tipo.data,
        )
        datos_ocr      = ocr_result.get("campos", {})
        fecha_raw = datos_ocr.get("fecha_vigencia") or datos_ocr.get("fecha_vencimiento")
        fecha_vigencia = None
        if fecha_raw:
            try:
                from datetime import datetime
                # Intentar varios formatos
                for fmt in ["%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%Y"]:
                    try:
                        fecha_vigencia = datetime.strptime(str(fecha_raw), fmt).date().isoformat()
                        break
                    except:
                        continue
            except:
                fecha_vigencia = None

        # 3. Alerta con Claude si aplica
        if doc_tipo.data.get("alerta_ia") and datos_ocr:
            alerta_ia = await generar_alerta_ia(
                campos_ocr=datos_ocr,
                doc_tipo=doc_tipo.data,
            )
            if alerta_ia == "OK":
                alerta_ia = None

    except Exception as e:
        print(f"OCR error: {e}")
        alerta_ia = "No se pudo procesar automáticamente. Revisión manual requerida."

    # 4. Guardar en Supabase
    doc_data = {
        "ticket_id":         ticket_id,
        "doc_tipo_id":       doc_tipo_id,
        "parte_id":          parte_id,
        "estado":            "ocr_procesado" if datos_ocr else "recibido",
        "archivo_url":       blob_url,
        "datos_ocr":         datos_ocr,
        "alerta_ia":         alerta_ia,
        "fecha_vigencia_doc": fecha_vigencia,
    }

    existing = db.table("documentos").select("id").eq(
        "ticket_id", ticket_id
    ).eq("doc_tipo_id", doc_tipo_id).execute()

    if existing.data:
        result = db.table("documentos").update(doc_data).eq(
            "id", existing.data[0]["id"]
        ).execute()
    else:
        result = db.table("documentos").insert(doc_data).execute()

    # 5. Registrar evento
    db.table("ticket_eventos").insert({
        "ticket_id":   ticket_id,
        "tipo":        "doc_subido",
        "descripcion": f"Documento subido: {doc_tipo.data['nombre']}",
        "metadata":    {"alerta": alerta_ia, "ocr_campos": list(datos_ocr.keys())},
    }).execute()

    return {
        "documento": result.data[0],
        "datos_ocr": datos_ocr,
        "alerta_ia": alerta_ia,
    }


@router.patch("/{doc_id}/validar")
async def validar_documento(doc_id: str, usuario_id: str):
    db = get_db()
    result = db.table("documentos").update({
        "estado":       "validado",
        "validado_por": usuario_id,
        "validado_at":  datetime.utcnow().isoformat(),
    }).eq("id", doc_id).execute()

    if not result.data:
        raise HTTPException(404, "Documento no encontrado")
    return result.data[0]

@router.post("/upload-publico")
async def upload_publico(
    ticket_id:    str = Form(...),
    doc_tipo_id:  str = Form(...),
    archivo:      UploadFile = File(...),
    upload_token: str = Form(...),
    parte_id:     Optional[str] = Form(None),
):
    db = get_db()

    # Verificar token
    ticket_result = db.table("tickets").select("id, upload_token_activo").eq(
        "id", ticket_id
    ).eq("upload_token", upload_token).eq("upload_token_activo", True).single().execute()

    if not ticket_result.data:
        raise HTTPException(status_code=403, detail="Token inválido o expirado")

    # Reusar la lógica existente de upload
    return await subir_documento(
        ticket_id=ticket_id,
        doc_tipo_id=doc_tipo_id,
        archivo=archivo,
        parte_id=parte_id,
    )