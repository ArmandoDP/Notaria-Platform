"""Guardado de mensajes, archivos y conversaciones de WhatsApp en Supabase."""
import os
import uuid
import logging
import mimetypes
from datetime import datetime, timezone

logger = logging.getLogger("wa_store")

BUCKET = os.getenv("META_MEDIA_BUCKET", "whatsapp-media")

_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "audio/ogg": ".ogg",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/aac": ".aac",
    "audio/amr": ".amr",
    "video/mp4": ".mp4",
    "video/3gpp": ".3gp",
    "application/pdf": ".pdf",
}

_PREVIEW = {
    "image": "📷 Foto",
    "video": "🎥 Video",
    "audio": "🎤 Nota de voz",
    "document": "📄 Documento",
    "sticker": "Sticker",
    "location": "📍 Ubicación",
    "contacts": "👤 Contacto",
}


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat()


def extension(mime: str | None, nombre: str | None = None) -> str:
    if nombre and "." in nombre:
        return "." + nombre.rsplit(".", 1)[1].lower()[:8]
    base = (mime or "").split(";")[0].strip().lower()
    return _EXT.get(base) or mimetypes.guess_extension(base) or ".bin"


def subir_a_storage(db, conv_id: str, data: bytes, mime: str, nombre: str | None = None) -> str | None:
    """Guarda el archivo en el bucket privado y regresa su ruta (o None si falla)."""
    ruta = f"{conv_id}/{uuid.uuid4().hex}{extension(mime, nombre)}"
    try:
        db.storage.from_(BUCKET).upload(
            ruta, data, {"content-type": (mime or "application/octet-stream"), "upsert": "true"}
        )
        return ruta
    except Exception as e:
        logger.error(f"[STORAGE] No se pudo subir {ruta}: {e}")
        return None


def descargar_de_storage(db, ruta: str) -> bytes:
    """Regresa los bytes de un archivo del bucket privado."""
    return db.storage.from_(BUCKET).download(ruta)


def preview(tipo: str, contenido: str | None, media_nombre: str | None = None) -> str:
    contenido = (contenido or "").strip()
    if tipo in ("text", "button", "interactive", "template"):
        return contenido[:100]
    base = _PREVIEW.get(tipo, "Mensaje")
    if tipo == "document" and media_nombre:
        base = f"📄 {media_nombre}"
    if contenido and tipo in ("image", "video", "document"):
        return f"{base} · {contenido}"[:100]
    return base[:100]


def guardar_mensaje(db, conv_id: str, direccion: str, tipo: str = "text", contenido: str = "", **extra) -> dict | None:
    fila = {
        "conversacion_id": conv_id,
        "direccion": direccion,
        "tipo": tipo,
        "contenido": contenido or "",
    }
    fila.update({k: v for k, v in extra.items() if v is not None})
    r = db.table("mensajes_wa").insert(fila).execute()
    return r.data[0] if r.data else None


def actualizar_conversacion(
    db,
    conv_id: str,
    texto_preview: str,
    direccion: str,
    no_leidos: int | None = None,
):
    cambios = {
        "ultimo_mensaje": (texto_preview or "")[:100],
        "ultimo_mensaje_at": ahora(),
        "ultimo_mensaje_direccion": direccion,
    }
    if direccion == "entrante":
        cambios["ultimo_entrante_at"] = cambios["ultimo_mensaje_at"]
    if no_leidos is not None:
        cambios["no_leidos"] = no_leidos
    db.table("conversaciones_wa").update(cambios).eq("id", conv_id).execute()


def buscar_o_crear_conversacion(db, telefono_crm: str, area_id: str, nombre: str | None = None) -> dict | None:
    r = db.table("conversaciones_wa").select("id, no_leidos, nombre, ticket_id").eq(
        "telefono", telefono_crm
    ).eq("activa", True).eq("area_id", area_id).limit(1).execute()
    if r.data:
        return r.data[0]
    nueva = db.table("conversaciones_wa").insert({
        "telefono": telefono_crm,
        "nombre": nombre or telefono_crm,
        "area_id": area_id,
        "ultimo_mensaje": "",
        "ultimo_mensaje_at": ahora(),
        "no_leidos": 0,
        "activa": True,
    }).execute()
    return nueva.data[0] if nueva.data else None