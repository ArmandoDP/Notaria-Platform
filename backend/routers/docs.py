import zipfile
import io
import asyncio

from typing import Optional
from fastapi.responses import StreamingResponse
from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from services.azure_storage import upload_to_blob
from services.azure_ai import generar_alerta_ia
from services.supabase_client import get_db
from datetime import datetime

router = APIRouter()

# asyncio.create_task(_analizar_y_actualizar(doc_id, blob_url, doc_tipo_id))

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

    # 2. Guardar en Supabase primero con estado "recibido"
    doc_data = {
        "ticket_id":   ticket_id,
        "doc_tipo_id": doc_tipo_id,
        "parte_id":    parte_id,
        "estado":      "recibido",
        "archivo_url":    blob_url,
        "datos_ocr":   {},
    }

    existing = db.table("documentos").select("id").eq(
        "ticket_id", ticket_id
    ).eq("doc_tipo_id", doc_tipo_id).execute()

    if existing.data:
        doc_id = existing.data[0]["id"]
        result = db.table("documentos").update(doc_data).eq("id", doc_id).execute()
    else:
        result = db.table("documentos").insert(doc_data).execute()
        doc_id = result.data[0]["id"]

    # 3. Registrar evento
    db.table("ticket_eventos").insert({
        "ticket_id":   ticket_id,
        "tipo":        "doc_subido",
        "descripcion": f"Documento subido: {doc_tipo.data['nombre']}",
    }).execute()

    # 4. Lanzar análisis IA en background
    import asyncio
    asyncio.create_task(_analizar_y_actualizar(
        doc_id=doc_id,
        blob_url=blob_url,
        nombre_doc=doc_tipo.data["nombre"],
        descripcion_vigencia=doc_tipo.data.get("descripcion_vigencia", ""),
        ticket_id=ticket_id,
    ))

    return {"documento": result.data[0]}


async def _analizar_y_actualizar(
    doc_id: str,
    blob_url: str,
    nombre_doc: str,
    descripcion_vigencia: str,
    ticket_id: str,
):
    """Analiza el documento con IA y actualiza el estado en BD"""
    try:
        db = get_db()

        from services.azure_ocr import analizar_documento
        resultado = await analizar_documento(blob_url, nombre_doc, descripcion_vigencia)

        print(f">>> Resultado completo: {resultado}")  # ← agrega esto

        # Mapear estado IA a estado del documento
        estado_map = {
            "validado":  "validado",
            "rechazado": "rechazado",
            "revisar":   "ocr_procesado",
            "error":     "recibido",
        }
        nuevo_estado = estado_map.get(resultado["estado_ia"], "ocr_procesado")

        # Actualizar documento en BD
        update_result = db.table("documentos").update({
            "estado":    nuevo_estado,
            "datos_ocr": {
                "campos":       resultado["campos_extraidos"],
                "validaciones": resultado["validaciones"],
                "estado_ia":    resultado["estado_ia"],
                "mensaje_ia":   resultado["mensaje_ia"],
                "confianza":    resultado["confianza"],
                "tipo_doc":     resultado["tipo_detectado"],
            }
        }).eq("id", doc_id).execute()

        print(f">>> Update result: {update_result.data}")

        # Registrar evento con resultado
        db.table("ticket_eventos").insert({
            "ticket_id":   ticket_id,
            "tipo":        "doc_analizado",
            "descripcion": f"IA analizó {nombre_doc}: {resultado['mensaje_ia']}",
        }).execute()

        print(f">>> Doc {doc_id} analizado: {resultado['estado_ia']} — {resultado['mensaje_ia']}")

    except Exception as e:
        print(f">>> Error analizando doc {doc_id}: {e}")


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

    # Reusar la lógica de upload normal
    return await subir_documento(
        ticket_id=ticket_id,
        doc_tipo_id=doc_tipo_id,
        parte_id=parte_id,
        archivo=archivo,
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