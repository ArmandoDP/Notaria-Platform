import os
import zipfile
import io
import asyncio
import uuid

from typing import Optional
from fastapi.responses import StreamingResponse
from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from services.azure_storage import upload_to_blob
from services.azure_ai import generar_alerta_ia
from services.supabase_client import get_db
from datetime import datetime

router = APIRouter()

# asyncio.create_task(_analizar_y_actualizar(doc_id, blob_url, doc_tipo_id))

async def verificar_y_notificar_parte_completa(ticket_id: str, parte_id: str | None, db):
    """Verifica si la parte completó todos sus docs obligatorios y notifica al área"""
    try:
        # Obtener todos los docs obligatorios de esta parte
        docs_parte = db.table("documentos").select(
            "estado, doc_tipos_config(nombre, obligatorio, para_rol)"
        ).eq("ticket_id", ticket_id).execute()

        if not docs_parte.data:
            return

        # Filtrar docs de esta parte específica
        if parte_id:
            docs_filtrados = db.table("documentos").select(
                "estado, doc_tipos_config(nombre, obligatorio)"
            ).eq("ticket_id", ticket_id).eq("parte_id", parte_id).execute()
            docs = docs_filtrados.data or []
        else:
            # Docs de operación (sin parte_id)
            docs = [d for d in docs_parte.data if not d.get("parte_id")]

        if not docs:
            return

        # Verificar si todos los obligatorios están subidos
        obligatorios = [d for d in docs if d.get("doc_tipos_config", {}).get("obligatorio")]
        if not obligatorios:
            return

        pendientes = [d for d in obligatorios if d["estado"] == "pendiente"]
        if pendientes:
            return  # Aún faltan documentos

        # Todos los obligatorios están subidos — obtener datos del ticket y área
        ticket = db.table("tickets").select(
            "numero, area_id, tramites_config(nombre), partes(nombre_completo, rol, email)"
        ).eq("id", ticket_id).single().execute()

        if not ticket.data:
            return

        t           = ticket.data
        area_id     = t["area_id"]
        numero      = t["numero"]
        tramite     = t.get("tramites_config", {}).get("nombre", "") if t.get("tramites_config") else ""

        # Obtener nombre de la parte
        parte_nombre = "Cliente"
        if parte_id:
            parte_data = db.table("partes").select("nombre_completo, rol").eq("id", parte_id).single().execute()
            if parte_data.data:
                parte_nombre = parte_data.data.get("nombre_completo") or parte_data.data.get("rol", "Cliente")

        # Construir lista de documentos subidos
        docs_info = []
        for d in docs:
            cfg    = d.get("doc_tipos_config", {})
            nombre = cfg.get("nombre", "Documento")
            estado = d["estado"]
            emoji  = "✅" if estado == "validado" else "📎" if estado in ("recibido", "ocr_procesado") else "⚠️"
            docs_info.append(f"{emoji} {nombre} — {estado.replace('_', ' ').title()}")

        docs_str = "\n".join(docs_info)

        # Obtener usuarios del área
        usuarios_area = db.table("usuarios_sistema").select(
            "nombre, email"
        ).eq("area_id", area_id).eq("activo", True).execute().data or []

        if not usuarios_area:
            return

        # Enviar email a todos del área
        from services.email_service import send_parte_completa
        for usuario in usuarios_area:
            if usuario.get("email"):
                await send_parte_completa(
                    destinatario_email = usuario["email"],
                    destinatario_nombre= usuario["nombre"],
                    ticket_numero      = numero,
                    tramite_nombre     = tramite,
                    parte_nombre       = parte_nombre,
                    documentos_str     = docs_str,
                    ticket_id          = ticket_id,
                )

        # Notificación interna también
        notifs = [{
            "usuario_id":  u["id"],
            "tipo":        "parte_completa",
            "titulo":      f"📋 Parte completa — {numero}",
            "descripcion": f"{parte_nombre} completó todos sus documentos en {tramite}",
            "ticket_id":   ticket_id,
        } for u in db.table("usuarios_sistema").select("id").eq("area_id", area_id).eq("activo", True).execute().data or []]

        if notifs:
            db.table("notificaciones").insert(notifs).execute()

        print(f">>> Parte completa notificada: {parte_nombre} en ticket {numero}")

    except Exception as e:
        print(f">>> Error verificando parte completa: {e}")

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
        parte_id=parte_id,
    ))

    return {"documento": result.data[0]}


async def _analizar_y_actualizar(
    doc_id: str,
    blob_url: str,
    nombre_doc: str,
    descripcion_vigencia: str,
    ticket_id: str,
    parte_id: str | None = None,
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

        # Obtener área del ticket para notificar
        ticket = db.table("tickets").select("area_id, numero").eq("id", ticket_id).single().execute()
        if ticket.data:
            usuarios = db.table("usuarios_sistema").select("id").eq(
                "area_id", ticket.data["area_id"]
            ).eq("activo", True).execute().data or []

            # Tipo y título según resultado IA
            if resultado["estado_ia"] == "rechazado":
                tipo   = "doc_rechazado"
                titulo = f"⚠ Documento rechazado — {ticket.data['numero']}"
                desc   = f"{nombre_doc}: {resultado['mensaje_ia']}"
            elif resultado["estado_ia"] == "validado":
                tipo   = "doc_validado"
                titulo = f"✅ Documento validado — {ticket.data['numero']}"
                desc   = f"{nombre_doc} validado por IA"
            else:
                tipo   = "doc_subido"
                titulo = f"📎 Nuevo documento — {ticket.data['numero']}"
                desc   = f"El cliente subió: {nombre_doc}"

            notifs = [{"usuario_id": u["id"], "tipo": tipo, "titulo": titulo, "descripcion": desc, "ticket_id": ticket_id} for u in usuarios]
            if notifs:
                db.table("notificaciones").insert(notifs).execute()

        # Registrar evento con resultado
        db.table("ticket_eventos").insert({
            "ticket_id":   ticket_id,
            "tipo":        "doc_analizado",
            "descripcion": f"IA analizó {nombre_doc}: {resultado['mensaje_ia']}",
        }).execute()

        # Verificar si la parte completó todos sus documentos
        await verificar_y_notificar_parte_completa(ticket_id, parte_id, db)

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

    # ← Ya no verifica obligatorios — descarga lo que haya
    docs_con_archivo = [d for d in documentos.data if d.get("archivo_url")]

    if not docs_con_archivo:
        raise HTTPException(400, "No hay documentos subidos aún")

    requiere_partes = ticket.data.get("tramites_config", {}).get("requiere_partes") or []
    rol_a_nombre: dict = {}
    for p in requiere_partes:
        rol_a_nombre[p["rol"]] = p["rol"].replace("_", " ").title()

    numero_ticket = ticket.data["numero"]
    zip_buffer    = io.BytesIO()

    from services.azure_storage import download_blob_bytes

    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for doc in docs_con_archivo:
            config   = doc.get("doc_tipos_config") or {}
            para_rol = config.get("para_rol", "operacion")
            nombre   = config.get("nombre", "documento")

            carpeta = rol_a_nombre.get(para_rol, para_rol.replace("_", " ").title()) \
                      if para_rol and para_rol not in ("operacion", "inmueble") \
                      else "Documentos de la operación"

            blob_url = doc["archivo_url"]
            ext      = blob_url.split(".")[-1].split("?")[0] if "." in blob_url else "pdf"

            try:
                contenido = await download_blob_bytes(blob_url)
                zf.writestr(f"{numero_ticket}/{carpeta}/{nombre}.{ext}", contenido)
            except Exception as e:
                print(f">>> Error descargando {blob_url}: {e}")
                continue

    zip_buffer.seek(0)

    return StreamingResponse(
        zip_buffer,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename={numero_ticket}.zip"}
    )

@router.post("/upload-parte")
async def upload_por_parte(
    ticket_id:    str = Form(...),
    doc_tipo_id:  str = Form(...),
    archivo:      UploadFile = File(...),
    upload_token: str = Form(...),
    parte_id:     Optional[str] = Form(None),
):
    db = get_db()

    # Verificar token de la parte
    parte_result = db.table("partes").select("id, rol, ticket_id").eq(
        "upload_token", upload_token
    ).eq("upload_token_activo", True).single().execute()

    if not parte_result.data:
        raise HTTPException(status_code=403, detail="Link inválido o expirado")

    parte = parte_result.data

    # Verificar que el ticket coincide
    if parte["ticket_id"] != ticket_id:
        raise HTTPException(status_code=403, detail="Link inválido")

    return await subir_documento(
        ticket_id=ticket_id,
        doc_tipo_id=doc_tipo_id,
        parte_id=parte["id"],
        archivo=archivo,
    )

@router.post("/upload-observacion")
async def upload_observacion(
    archivo:        UploadFile = File(...),
    observacion_id: str        = Form(...),
    ticket_id:      str        = Form(...),
):
    db = get_db()
    
    try:
        # Subir a Azure Blob
        contenido  = await archivo.read()
        ext        = archivo.filename.split('.')[-1] if '.' in archivo.filename else 'bin'
        timestamp  = datetime.now().strftime('%Y%m%d_%H%M%S')
        blob_name  = f"{ticket_id}/observaciones/{observacion_id}/{timestamp}_{uuid.uuid4().hex[:8]}.{ext}"
        
        connect_str = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
        container   = os.getenv("AZURE_STORAGE_CONTAINER", "notaria-docs")
        
        from azure.storage.blob import BlobServiceClient
        blob_client = BlobServiceClient.from_connection_string(connect_str)
        blob        = blob_client.get_blob_client(container=container, blob=blob_name)
        blob.upload_blob(contenido, overwrite=True)
        
        url = f"https://{blob_client.account_name}.blob.core.windows.net/{container}/{blob_name}"
        
        # Actualizar observación con la URL
        db.table("observaciones").update({
            "archivo_url":    url,
            "archivo_nombre": archivo.filename,
        }).eq("id", observacion_id).execute()
        
        return { "url": url, "nombre": archivo.filename }
        
    except Exception as e:
        print(f">>> Error subiendo archivo de observación: {e}")
        raise HTTPException(500, f"Error al subir archivo: {str(e)}")