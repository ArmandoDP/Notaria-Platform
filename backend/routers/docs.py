import zipfile
import io


from typing import Optional
from fastapi.responses import StreamingResponse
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

@router.get("/descargar-expediente/{ticket_id}")
async def descargar_expediente(ticket_id: str):
    db = get_db()

    # Traer ticket con documentos
    ticket = db.table("tickets").select(
        "numero, tramites_config(nombre, requiere_partes)"
    ).eq("id", ticket_id).single().execute()

    if not ticket.data:
        raise HTTPException(404, "Ticket no encontrado")

    documentos = db.table("documentos").select(
        "id, estado, archivo_url, doc_tipos_config(nombre, obligatorio, para_rol)"
    ).eq("ticket_id", ticket_id).execute()

    if not documentos.data:
        raise HTTPException(404, "Sin documentos")

    docs = documentos.data

    # Verificar que todos los obligatorios estén subidos
    obligatorios_pendientes = [
        d for d in docs
        if d.get("doc_tipos_config", {}).get("obligatorio") and
        d.get("estado") in ("pendiente", "rechazado") and
        not d.get("archivo_url")
    ]

    if obligatorios_pendientes:
        nombres = [d["doc_tipos_config"]["nombre"] for d in obligatorios_pendientes]
        raise HTTPException(
            status_code=400,
            detail=f"Faltan documentos obligatorios: {', '.join(nombres)}"
        )

    # Filtrar solo docs con archivo subido
    docs_con_archivo = [d for d in docs if d.get("archivo_url")]

    if not docs_con_archivo:
        raise HTTPException(400, "No hay documentos subidos")

    # Obtener partes config para nombres de carpetas
    requiere_partes = ticket.data.get("tramites_config", {}).get("requiere_partes") or []
    rol_a_nombre: dict = {}
    for p in requiere_partes:
        rol_a_nombre[p["rol"]] = p["rol"].replace("_", " ").title()

    numero_ticket = ticket.data["numero"]

    # Generar ZIP en memoria
    zip_buffer = io.BytesIO()

    from services.azure_storage import download_blob_bytes

    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for doc in docs_con_archivo:
            config   = doc.get("doc_tipos_config") or {}
            para_rol = config.get("para_rol", "operacion")
            nombre   = config.get("nombre", "documento")

            # Nombre de carpeta
            if para_rol and para_rol not in ("operacion", "inmueble"):
                carpeta = rol_a_nombre.get(para_rol, para_rol.replace("_", " ").title())
            else:
                carpeta = "Documentos de la operación"

            # Extensión del archivo desde la URL
            blob_url = doc["archivo_url"]
            ext      = blob_url.split(".")[-1].split("?")[0] if "." in blob_url else "pdf"
            nombre_archivo = f"{nombre}.{ext}"

            # Descargar bytes del blob
            try:
                contenido = await download_blob_bytes(blob_url)
                ruta_zip  = f"{numero_ticket}/{carpeta}/{nombre_archivo}"
                zf.writestr(ruta_zip, contenido)
            except Exception as e:
                print(f">>> Error descargando {blob_url}: {e}")
                continue

    zip_buffer.seek(0)

    return StreamingResponse(
        zip_buffer,
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename={numero_ticket}.zip"
        }
    )