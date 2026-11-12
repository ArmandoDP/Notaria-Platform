import os
import zipfile
import io
import asyncio
import uuid
import httpx

from typing import Optional
from fastapi.responses import StreamingResponse
from fastapi.responses import Response as HTTPResponse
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
        obligatorios = [d for d in docs if (d.get("doc_tipos_config") or {}).get("obligatorio")]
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
            cfg    = d.get("doc_tipos_config") or {}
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

    consulta = db.table("documentos").select("id").eq(
        "ticket_id", ticket_id
    ).eq("doc_tipo_id", doc_tipo_id)
    if parte_id:
        consulta = consulta.eq("parte_id", parte_id)
    existing = consulta.execute()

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
    doc_id:               str,
    blob_url:             str,
    nombre_doc:           str,
    descripcion_vigencia: str,
    ticket_id:            str,
    parte_id:             str | None = None,
):
    db = get_db()
    try:
        # Descargar el archivo desde Azure Blob
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.get(blob_url)
            contenido    = resp.content
            content_type = resp.headers.get("content-type", "application/octet-stream")

        # Detectar tipo por nombre del documento
        nombre_lower = nombre_doc.lower()
        if any(x in nombre_lower for x in ["ine", "credencial"]):
            tipo = "ine"
        elif "curp" in nombre_lower:
            tipo = "curp"
        elif any(x in nombre_lower for x in ["fiscal", "sat", "rfc"]):
            tipo = "constancia_fiscal"
        elif any(x in nombre_lower for x in ["domicilio", "comprobante"]):
            tipo = "comprobante_domicilio"
        elif "nacimiento" in nombre_lower:
            tipo = "acta_nacimiento"
        elif "matrimonio" in nombre_lower:
            tipo = "acta_matrimonio"
        elif any(x in nombre_lower for x in ["identificacion", "identificación"]):
            tipo = "identificacion_oficial"
        else:
            tipo = "default"

        from services.azure_ocr import analizar_documento
        resultado = await analizar_documento(
            contenido            = contenido,
            content_type         = content_type,
            tipo                 = tipo,
            descripcion_vigencia = descripcion_vigencia,
            nombre_archivo       = nombre_doc,
        )

        # Actualizar en Supabase
        db.table("documentos").update({
            "estado":    resultado["estado_ia"],
            "datos_ocr": resultado,
        }).eq("id", doc_id).execute()

        # Verificar parte completa
        await verificar_y_notificar_parte_completa(ticket_id, parte_id, db)

        print(f">>> Doc {doc_id} analizado: {resultado['estado_ia']} — {resultado['mensaje_ia']}")

    except Exception as e:
        import traceback
        print(f">>> ERROR en _analizar_y_actualizar: {e}")
        traceback.print_exc()
        db.table("documentos").update({
            "estado":    "revision_requerida",
            "datos_ocr": {"error": str(e), "tipo_doc": "default", "campos": {}},
        }).eq("id", doc_id).execute()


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
        "id, estado, archivo_url, nombre_archivo, doc_tipo_id, doc_tipos_config(nombre, obligatorio, para_rol)"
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

    usados: set = set()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for doc in docs_con_archivo:
            config   = doc.get("doc_tipos_config") or {}
            blob_url = doc["archivo_url"]
            ext      = blob_url.split(".")[-1].split("?")[0] if "." in blob_url else "pdf"

            if not doc.get("doc_tipo_id"):
                carpeta = "Sin clasificar"
                nombre  = (doc.get("nombre_archivo") or "documento").rsplit(".", 1)[0]
            else:
                para_rol = config.get("para_rol") or "operacion"
                nombre   = config.get("nombre") or "documento"
                carpeta  = rol_a_nombre.get(para_rol, para_rol.replace("_", " ").title()) \
                           if para_rol not in ("operacion", "inmueble") \
                           else "Documentos de la operación"

            ruta = f"{numero_ticket}/{carpeta}/{nombre}.{ext}"
            n = 2
            while ruta in usados:
                ruta = f"{numero_ticket}/{carpeta}/{nombre} ({n}).{ext}"
                n += 1
            usados.add(ruta)

            try:
                contenido = await download_blob_bytes(blob_url)
                zf.writestr(ruta, contenido)
            except Exception as e:
                print(f">>> Error descargando {blob_url}: {e}")
                continue

    zip_buffer.seek(0)

    return StreamingResponse(
        zip_buffer,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename={numero_ticket}.zip"}
    )

@router.get("/generar-solicitud/{ticket_id}")
async def generar_solicitud(
    ticket_id: str,
    parte_id:  str = None,
    doc_id:    str = None,
    formato:   str = "docx",
):
    try:
        from services.doc_generator import generar_solicitud_parte
        contenido = await generar_solicitud_parte(
            ticket_id = ticket_id,
            parte_id  = parte_id,
            formato   = formato,
        )
        content_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document" if formato == "docx" else "application/pdf"
        filename     = f"solicitud_{ticket_id[:8]}.{formato}"
        return HTTPResponse(
            content     = contenido,
            media_type  = content_type,
            headers     = {"Content-Disposition": f"attachment; filename={filename}"}
        )
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(500, str(e))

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


# ═════════════════════════════════════════════════════════════════════════════
# Bandeja de documentos: subida masiva y clasificación
# ═════════════════════════════════════════════════════════════════════════════
import re
import unicodedata
from pydantic import BaseModel

TIPOS_PERMITIDOS = {"image/jpeg", "image/png", "image/webp", "application/pdf"}
MAX_BYTES = 25 * 1024 * 1024

# Palabras que suelen venir en el nombre de archivo y a qué se refieren
SINONIMOS = {
    "ine": {"ine", "ife", "credencial", "elector", "identificacion"},
    "credencial": {"ine", "ife", "credencial", "elector"},
    "identificacion": {"ine", "identificacion", "pasaporte", "credencial"},
    "curp": {"curp"},
    "rfc": {"rfc", "constancia", "fiscal", "csf", "sat", "situacion"},
    "fiscal": {"rfc", "constancia", "fiscal", "csf", "sat"},
    "csf": {"rfc", "constancia", "fiscal", "csf"},
    "domicilio": {"domicilio", "comprobante", "luz", "agua", "cfe", "telmex", "recibo"},
    "comprobante": {"comprobante", "domicilio", "recibo"},
    "nacimiento": {"nacimiento", "acta", "nac"},
    "matrimonio": {"matrimonio", "acta"},
    "acta": {"acta"},
    "escritura": {"escritura", "antecedente", "testimonio"},
    "predial": {"predial", "catastro", "impuesto"},
    "avaluo": {"avaluo", "avaluos"},
    "pasaporte": {"pasaporte", "passport"},
}
VACIAS = {"de", "del", "la", "las", "el", "los", "y", "o", "a", "en", "por", "para", "con", "copia",
          "documento", "doc", "scan", "img", "image", "pdf", "jpg", "jpeg", "png", "file", "archivo", "whatsapp"}


def _normalizar(texto: str) -> set[str]:
    texto = unicodedata.normalize("NFD", (texto or "").lower())
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    return {p for p in re.split(r"[^a-z0-9]+", texto) if len(p) >= 2 and p not in VACIAS and not p.isdigit()}


def _expandir(palabras: set[str]) -> set[str]:
    salida = set(palabras)
    for p in palabras:
        salida |= SINONIMOS.get(p, set())
    return salida


def _etiqueta_slot(slot: dict, partes: dict) -> str:
    cfg = slot.get("doc_tipos_config") or {}
    nombre = cfg.get("nombre") or "Documento"
    parte = partes.get(slot.get("parte_id") or "")
    if parte:
        quien = parte.get("nombre_completo") or (parte.get("rol") or "").replace("_", " ")
        return f"{nombre} · {quien}"
    rol = cfg.get("para_rol")
    if rol and rol not in ("operacion", "inmueble"):
        return f"{nombre} · {rol.replace('_', ' ')}"
    return nombre


def _sugerir_destino(nombre_archivo: str, slots: list[dict], partes: dict) -> tuple[dict | None, int, bool]:
    """Devuelve (slot, puntaje, seguro). Solo es 'seguro' si gana claramente y está vacío."""
    palabras = _expandir(_normalizar(nombre_archivo.rsplit(".", 1)[0]))
    if not palabras:
        return None, 0, False

    puntajes = []
    for slot in slots:
        cfg = slot.get("doc_tipos_config") or {}
        tipo = _expandir(_normalizar(cfg.get("nombre") or ""))
        puntos = 2 * len(palabras & tipo)
        if puntos == 0:
            continue
        parte = partes.get(slot.get("parte_id") or "") or {}
        quien = _normalizar(parte.get("nombre_completo") or "") | _normalizar(parte.get("rol") or cfg.get("para_rol") or "")
        puntos += len(palabras & quien)
        puntajes.append((puntos, slot))

    if not puntajes:
        return None, 0, False
    puntajes.sort(key=lambda x: x[0], reverse=True)
    mejor_puntos, mejor = puntajes[0]
    segundo = puntajes[1][0] if len(puntajes) > 1 else 0
    seguro = mejor_puntos >= 2 and mejor_puntos > segundo and not mejor.get("archivo_url")
    return mejor, mejor_puntos, seguro


def _slots_y_partes(db, ticket_id: str) -> tuple[list[dict], dict]:
    slots = db.table("documentos").select(
        "id, doc_tipo_id, parte_id, estado, archivo_url, doc_tipos_config(nombre, para_rol, descripcion_vigencia)"
    ).eq("ticket_id", ticket_id).not_.is_("doc_tipo_id", "null").execute().data or []
    partes = {p["id"]: p for p in (db.table("partes").select("id, rol, nombre_completo").eq("ticket_id", ticket_id).execute().data or [])}
    return slots, partes


async def _mover_a_slot(db, suelto: dict, slot: dict, partes: dict, motivo: str):
    """Pone el archivo del documento suelto en su lugar y lanza el análisis con IA."""
    cfg = slot.get("doc_tipos_config") or {}
    db.table("documentos").update({
        "archivo_url":    suelto["archivo_url"],
        "nombre_archivo": suelto.get("nombre_archivo"),
        "estado":         "recibido",
        "datos_ocr":      {},
        "sugerencia":     None,
    }).eq("id", slot["id"]).execute()
    db.table("documentos").delete().eq("id", suelto["id"]).execute()

    db.table("ticket_eventos").insert({
        "ticket_id":   suelto["ticket_id"],
        "tipo":        "doc_subido",
        "descripcion": f"{motivo}: {_etiqueta_slot(slot, partes)} ({suelto.get('nombre_archivo') or 'archivo'})",
    }).execute()

    asyncio.create_task(_analizar_y_actualizar(
        doc_id=slot["id"],
        blob_url=suelto["archivo_url"],
        nombre_doc=cfg.get("nombre") or "Documento",
        descripcion_vigencia=cfg.get("descripcion_vigencia") or "",
        ticket_id=suelto["ticket_id"],
        parte_id=slot.get("parte_id"),
    ))


@router.post("/upload-masivo")
async def subir_masivo(
    ticket_id: str = Form(...),
    archivos:  list[UploadFile] = File(...),
):
    """Recibe muchos archivos sin clasificar. Los que se reconocen por nombre se acomodan solos."""
    db = get_db()
    slots, partes = _slots_y_partes(db, ticket_id)
    ocupados: set[str] = set()
    resultados = []

    for archivo in archivos:
        nombre = archivo.filename or "archivo"
        try:
            if archivo.content_type not in TIPOS_PERMITIDOS:
                resultados.append({"nombre": nombre, "ok": False, "error": "Formato no permitido (usa PDF, JPG o PNG)"})
                continue
            contenido = await archivo.read()
            if len(contenido) > MAX_BYTES:
                resultados.append({"nombre": nombre, "ok": False, "error": "El archivo pesa más de 25 MB"})
                continue

            blob_url = await upload_to_blob(
                contenido=contenido,
                filename=nombre,
                content_type=archivo.content_type,
                ticket_id=ticket_id,
                doc_tipo_id="sin-clasificar",
            )
            fila = db.table("documentos").insert({
                "ticket_id":      ticket_id,
                "doc_tipo_id":    None,
                "parte_id":       None,
                "estado":         "sin_clasificar",
                "archivo_url":    blob_url,
                "nombre_archivo": nombre,
                "datos_ocr":      {},
            }).execute().data[0]

            disponibles = [s for s in slots if s["id"] not in ocupados]
            slot, puntos, seguro = _sugerir_destino(nombre, disponibles, partes)

            if slot and seguro:
                await _mover_a_slot(db, fila, slot, partes, "Clasificado automáticamente")
                ocupados.add(slot["id"])
                resultados.append({"nombre": nombre, "ok": True, "clasificado_en": _etiqueta_slot(slot, partes)})
                continue

            if slot:
                db.table("documentos").update({
                    "sugerencia": {"destino_id": slot["id"], "nombre": _etiqueta_slot(slot, partes), "puntaje": puntos},
                }).eq("id", fila["id"]).execute()
            resultados.append({"nombre": nombre, "ok": True, "sugerencia": _etiqueta_slot(slot, partes) if slot else None})
        except Exception as e:
            print(f">>> Error en subida masiva ({nombre}): {e}")
            resultados.append({"nombre": nombre, "ok": False, "error": "No se pudo subir"})

    subidos = sum(1 for r in resultados if r["ok"])
    if subidos:
        db.table("ticket_eventos").insert({
            "ticket_id":   ticket_id,
            "tipo":        "doc_subido",
            "descripcion": f"Se subieron {subidos} archivo{'s' if subidos != 1 else ''} a la bandeja de documentos",
        }).execute()

    return {"resultados": resultados}


class Clasificar(BaseModel):
    destino_id: str
    reemplazar: bool = False


@router.post("/{doc_id}/clasificar")
async def clasificar_documento(doc_id: str, datos: Clasificar):
    """Pone un archivo suelto en el lugar de un documento requerido (tipo + parte)."""
    db = get_db()
    suelto = db.table("documentos").select("*").eq("id", doc_id).single().execute().data
    if not suelto:
        raise HTTPException(404, "Archivo no encontrado")
    if suelto.get("doc_tipo_id"):
        raise HTTPException(400, "Este archivo ya está clasificado")

    slot = db.table("documentos").select(
        "id, ticket_id, doc_tipo_id, parte_id, estado, archivo_url, doc_tipos_config(nombre, para_rol, descripcion_vigencia)"
    ).eq("id", datos.destino_id).single().execute().data
    if not slot or slot["ticket_id"] != suelto["ticket_id"]:
        raise HTTPException(404, "Ese documento no pertenece a este expediente")

    if slot.get("archivo_url") and not datos.reemplazar:
        raise HTTPException(409, {"codigo": "ocupado", "mensaje": "Ese lugar ya tiene un archivo. ¿Quieres reemplazarlo?"})

    _, partes = _slots_y_partes(db, suelto["ticket_id"])
    await _mover_a_slot(db, suelto, slot, partes, "Clasificado")
    return {"ok": True, "destino_id": slot["id"]}