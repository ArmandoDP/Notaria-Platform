import os
import logging
from collections import deque
from fastapi import APIRouter, Request, Query, HTTPException, BackgroundTasks
from fastapi.responses import PlainTextResponse
from services.supabase_client import get_db
from services.meta_service import (
    enviar_texto, descargar_media, normalizar_para_crm, MetaError,
)
from services.wa_store import (
    guardar_mensaje, actualizar_conversacion, subir_a_storage, preview, ahora,
)
from .wa_state import get_estado
from .wa_flujos import procesar_mensaje

logger = logging.getLogger("meta_webhook")

# El prefix va aquí; en main.py se incluye SIN prefix
router = APIRouter(prefix="/api/meta", tags=["meta"])

META_VERIFY_TOKEN = os.getenv("META_VERIFY_TOKEN")

# El bot automático de Recepción (menú 1-7) queda APAGADO. Para prenderlo: BOT_RECEPCION_ACTIVO=true
BOT_RECEPCION_ACTIVO = os.getenv("BOT_RECEPCION_ACTIVO", "false").strip().lower() in ("1", "true", "si", "sí")

# Meta a veces reintenta el mismo evento: evitamos procesarlo dos veces
_procesados = deque(maxlen=2000)
_procesados_set = set()

ESTADO_META = {"sent": "enviado", "delivered": "entregado", "read": "leido", "failed": "fallido"}
ORDEN_ESTADO = {"enviado": 1, "entregado": 2, "leido": 3}
TIPOS_MEDIA = ("image", "video", "audio", "document", "sticker")


def _ya_procesado(msg_id: str | None) -> bool:
    if not msg_id:
        return False
    if msg_id in _procesados_set:
        return True
    if len(_procesados) == _procesados.maxlen:
        _procesados_set.discard(_procesados[0])
    _procesados.append(msg_id)
    _procesados_set.add(msg_id)
    return False


def _nombre_contacto(contactos: list, wa_id: str) -> str:
    for c in contactos or []:
        if c.get("wa_id") == wa_id:
            return c.get("profile", {}).get("name", "")
    return ""


# ─── Verificación ─────────────────────────────────────────────────────────────
@router.get("/webhook")
async def verificar_webhook(
    hub_mode: str = Query(None, alias="hub.mode"),
    hub_verify_token: str = Query(None, alias="hub.verify_token"),
    hub_challenge: str = Query(None, alias="hub.challenge"),
):
    if hub_mode == "subscribe" and hub_verify_token == META_VERIFY_TOKEN:
        logger.info("Webhook de Meta verificado")
        return PlainTextResponse(content=hub_challenge, status_code=200)
    raise HTTPException(status_code=403, detail="Verify token inválido")


# ─── Eventos ──────────────────────────────────────────────────────────────────
@router.post("/webhook")
async def recibir_webhook(request: Request, background: BackgroundTasks):
    """Responde 200 de inmediato y procesa en segundo plano."""
    payload = await request.json()
    try:
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                phone_number_id = value.get("metadata", {}).get("phone_number_id")
                contactos = value.get("contacts", [])

                for msg in value.get("messages", []):
                    logger.info(
                        f"[META] Mensaje entrante | phone_number_id={phone_number_id} "
                        f"de={msg.get('from')} tipo={msg.get('type')} id={msg.get('id')}"
                    )
                    if _ya_procesado(msg.get("id")):
                        continue
                    background.add_task(_procesar_entrante, phone_number_id, msg, contactos)

                for status in value.get("statuses", []):
                    logger.info(
                        f"[META] Estado | id={status.get('id')} status={status.get('status')} "
                        f"para={status.get('recipient_id')} errores={status.get('errors')}"
                    )
                    background.add_task(_actualizar_estado, status)
    except Exception as e:
        logger.exception(f"Error leyendo webhook de Meta: {e}")
    return {"status": "ok"}


# ─── Palomitas ────────────────────────────────────────────────────────────────
async def _actualizar_estado(status: dict):
    try:
        wamid = status.get("id")
        nuevo = ESTADO_META.get(status.get("status"))
        if not wamid or not nuevo:
            return
        db = get_db()
        r = db.table("mensajes_wa").select("id, estado").eq("wa_message_id", wamid).limit(1).execute()
        if not r.data:
            return
        actual = r.data[0].get("estado")
        # Nunca regresar de "leído" a "entregado" (Meta no siempre manda los eventos en orden)
        if nuevo != "fallido" and ORDEN_ESTADO.get(actual, 0) >= ORDEN_ESTADO[nuevo]:
            return
        cambios = {"estado": nuevo}
        if nuevo == "fallido":
            err = (status.get("errors") or [{}])[0]
            cambios["error"] = (
                (err.get("error_data") or {}).get("details")
                or err.get("title")
                or err.get("message")
                or "No se pudo entregar"
            )[:300]
        db.table("mensajes_wa").update(cambios).eq("id", r.data[0]["id"]).execute()
    except Exception as e:
        logger.exception(f"[META] Error actualizando estado: {e}")


# ─── Mensajes entrantes ───────────────────────────────────────────────────────
async def _procesar_entrante(phone_number_id: str, msg: dict, contactos: list):
    try:
        wa_id = msg.get("from")
        if not wa_id:
            logger.warning(f"[META] Mensaje sin número (user_id={msg.get('from_user_id')}), se ignora")
            return

        db = get_db()
        tipo = msg.get("type", "unsupported")

        # Reacciones: se pegan al mensaje original, no crean mensaje nuevo
        if tipo == "reaction":
            reaccion = msg.get("reaction", {})
            if reaccion.get("message_id"):
                db.table("mensajes_wa").update({"reaccion": reaccion.get("emoji") or None}).eq(
                    "wa_message_id", reaccion["message_id"]
                ).execute()
            return

        area_row = db.table("areas").select("id, nombre").eq(
            "meta_phone_number_id", phone_number_id
        ).limit(1).execute()
        if not area_row.data:
            logger.warning(f"[META] phone_number_id {phone_number_id} sin área asignada, no se guarda")
            return
        area_id = area_row.data[0]["id"]
        area_nombre = area_row.data[0]["nombre"]

        from_number = normalizar_para_crm(wa_id)
        profile = _nombre_contacto(contactos, wa_id)

        # Conversación
        conv_result = db.table("conversaciones_wa").select("id, no_leidos").eq(
            "telefono", from_number
        ).eq("activa", True).eq("area_id", area_id).limit(1).execute()
        if conv_result.data:
            conv_id = conv_result.data[0]["id"]
            no_leidos = (conv_result.data[0].get("no_leidos") or 0) + 1
        else:
            nueva = db.table("conversaciones_wa").insert({
                "telefono": from_number,
                "nombre": profile or from_number,
                "area_id": area_id,
                "ultimo_mensaje": "",
                "ultimo_mensaje_at": ahora(),
                "no_leidos": 0,
                "activa": True,
            }).execute()
            if not nueva.data:
                return
            conv_id = nueva.data[0]["id"]
            no_leidos = 1

        # Contenido según el tipo
        campos: dict = {
            "wa_message_id": msg.get("id"),
            "responde_a": (msg.get("context") or {}).get("id"),
        }
        contenido = ""

        if tipo == "text":
            contenido = (msg.get("text", {}).get("body") or "").strip()
        elif tipo == "button":
            contenido = msg.get("button", {}).get("text", "")
        elif tipo == "interactive":
            inter = msg.get("interactive", {})
            contenido = (inter.get("button_reply") or inter.get("list_reply") or {}).get("title", "")
        elif tipo in TIPOS_MEDIA:
            media = msg.get(tipo, {})
            contenido = media.get("caption") or ""
            campos["media_nombre"] = media.get("filename")
            try:
                data, mime, tamano = await descargar_media(media["id"])
                campos["media_mime"] = mime
                campos["media_tamano"] = tamano
                campos["media_url"] = subir_a_storage(db, conv_id, data, mime, media.get("filename"))
            except Exception as e:
                logger.error(f"[META] No se pudo descargar media {media.get('id')}: {e}")
                campos["error"] = "No se pudo descargar el archivo"
        elif tipo == "location":
            loc = msg.get("location", {})
            campos["ubicacion"] = {
                "lat": loc.get("latitude"),
                "lng": loc.get("longitude"),
                "nombre": loc.get("name"),
                "direccion": loc.get("address"),
            }
            contenido = loc.get("name") or loc.get("address") or ""
        elif tipo == "contacts":
            partes = []
            for c in msg.get("contacts", []):
                nombre = (c.get("name") or {}).get("formatted_name", "Contacto")
                tels = ", ".join(p.get("phone", "") for p in c.get("phones", []))
                partes.append(f"{nombre}: {tels}" if tels else nombre)
            contenido = "\n".join(partes)
        else:
            tipo = "unsupported"
            contenido = "Mensaje no compatible (verlo en el celular)"

        guardar_mensaje(db, conv_id, "entrante", tipo, contenido, **campos)
        texto_preview = preview(tipo, contenido, campos.get("media_nombre"))
        actualizar_conversacion(db, conv_id, texto_preview, "entrante", no_leidos=no_leidos)

        # Notificar al área
        try:
            usuarios_area = db.table("usuarios_sistema").select("id").eq(
                "area_id", area_id
            ).eq("activo", True).execute().data or []
            notifs = [{
                "usuario_id": u["id"],
                "tipo": "wa_recibido",
                "titulo": f"💬 Nuevo mensaje WA — {area_nombre}",
                "descripcion": f"{profile or from_number}: {texto_preview[:80]}",
                "ticket_id": None,
            } for u in usuarios_area]
            if notifs:
                db.table("notificaciones").insert(notifs).execute()
        except Exception as e:
            logger.error(f"[META] Error notificando área: {e}")

        # Bot apagado por defecto. Los toques de botón de las plantillas llegan como mensaje normal.
        if not BOT_RECEPCION_ACTIVO or area_nombre != "Recepción" or tipo not in ("text", "button", "interactive"):
            return

        estado = get_estado(from_number)
        texto_respuesta = await procesar_mensaje(from_number, contenido, estado)
        if not texto_respuesta:
            return
        try:
            wamid = await enviar_texto(phone_number_id, from_number, texto_respuesta)
        except MetaError as e:
            logger.error(f"[META] No se pudo enviar respuesta del bot: {e}")
            return
        guardar_mensaje(
            db, conv_id, "saliente", "text", texto_respuesta,
            wa_message_id=wamid, estado="enviado",
        )
        actualizar_conversacion(db, conv_id, texto_respuesta, "saliente")

    except Exception as e:
        logger.exception(f"[META] Error procesando mensaje entrante: {e}")