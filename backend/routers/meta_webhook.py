import os
import logging
from collections import deque
from fastapi import APIRouter, Request, Query, HTTPException, BackgroundTasks
from fastapi.responses import PlainTextResponse
from services.supabase_client import get_db
from services.meta_service import enviar_texto, normalizar_para_crm, MetaError
from .wa_state import get_estado
from .wa_flujos import procesar_mensaje

logger = logging.getLogger("meta_webhook")

# El prefix va aquí; en main.py se incluye SIN prefix
router = APIRouter(prefix="/api/meta", tags=["meta"])

META_VERIFY_TOKEN = os.getenv("META_VERIFY_TOKEN")

# Meta a veces reintenta el mismo evento: evitamos procesarlo dos veces
_procesados = deque(maxlen=1000)
_procesados_set = set()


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


def _extraer_contenido(msg: dict) -> str:
    tipo = msg.get("type")
    if tipo == "text":
        return (msg.get("text", {}).get("body") or "").strip()
    if tipo == "button":
        return msg.get("button", {}).get("text", "")
    if tipo == "interactive":
        inter = msg.get("interactive", {})
        reply = inter.get("button_reply") or inter.get("list_reply") or {}
        return reply.get("title", "")
    if tipo in ("image", "document", "video", "audio", "sticker"):
        media = msg.get(tipo, {})
        extra = media.get("caption") or media.get("filename") or ""
        etiqueta = {
            "image": "📷 Imagen",
            "document": "📄 Documento",
            "video": "🎥 Video",
            "audio": "🎤 Audio",
            "sticker": "Sticker",
        }[tipo]
        return f"[{etiqueta}] {extra}".strip()
    if tipo == "location":
        return "[📍 Ubicación]"
    if tipo == "contacts":
        return "[👤 Contacto]"
    return f"[{tipo}]"


def _nombre_contacto(contactos: list, wa_id: str) -> str:
    for c in contactos or []:
        if c.get("wa_id") == wa_id:
            return c.get("profile", {}).get("name", "")
    return ""


@router.get("/webhook")
async def verificar_webhook(
    hub_mode: str = Query(None, alias="hub.mode"),
    hub_verify_token: str = Query(None, alias="hub.verify_token"),
    hub_challenge: str = Query(None, alias="hub.challenge"),
):
    """Meta llama este GET una sola vez al guardar la URL del webhook."""
    if hub_mode == "subscribe" and hub_verify_token == META_VERIFY_TOKEN:
        logger.info("Webhook de Meta verificado")
        return PlainTextResponse(content=hub_challenge, status_code=200)
    logger.warning(f"Verificación fallida: mode={hub_mode}")
    raise HTTPException(status_code=403, detail="Verify token inválido")


@router.post("/webhook")
async def recibir_webhook(request: Request, background: BackgroundTasks):
    """Responde 200 de inmediato y procesa en segundo plano (Meta exige respuesta rápida)."""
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
                        logger.info(f"[META] Duplicado ignorado: {msg.get('id')}")
                        continue
                    background.add_task(_procesar_entrante, phone_number_id, msg, contactos)

                for status in value.get("statuses", []):
                    logger.info(
                        f"[META] Estado | id={status.get('id')} status={status.get('status')} "
                        f"para={status.get('recipient_id')} errores={status.get('errors')}"
                    )
    except Exception as e:
        logger.exception(f"Error leyendo webhook de Meta: {e}")

    return {"status": "ok"}


async def _procesar_entrante(phone_number_id: str, msg: dict, contactos: list):
    try:
        wa_id = msg.get("from")
        if not wa_id:
            # Usuarios con username de WhatsApp pueden no traer número
            logger.warning(f"[META] Mensaje sin número (solo user_id={msg.get('from_user_id')}), se ignora por ahora")
            return

        db = get_db()

        # Área por phone_number_id. Si no está mapeado (ej. pruebas del panel), no tocamos la BD
        area_row = db.table("areas").select("id, nombre").eq(
            "meta_phone_number_id", phone_number_id
        ).limit(1).execute()
        if not area_row.data:
            logger.warning(f"[META] phone_number_id {phone_number_id} sin área asignada, no se guarda")
            return

        area_id = area_row.data[0]["id"]
        area_nombre = area_row.data[0]["nombre"]
        from_number = normalizar_para_crm(wa_id)
        body = _extraer_contenido(msg)
        profile = _nombre_contacto(contactos, wa_id)

        # Crear o actualizar conversación (misma lógica que Twilio)
        conv_id = None
        conv_result = db.table("conversaciones_wa").select("id, no_leidos").eq(
            "telefono", from_number
        ).eq("activa", True).eq("area_id", area_id).limit(1).execute()

        if conv_result.data:
            conv_id = conv_result.data[0]["id"]
            db.table("conversaciones_wa").update({
                "ultimo_mensaje": body,
                "ultimo_mensaje_at": "now()",
                "no_leidos": (conv_result.data[0].get("no_leidos") or 0) + 1,
            }).eq("id", conv_id).execute()
        else:
            nueva = db.table("conversaciones_wa").insert({
                "telefono": from_number,
                "nombre": profile or from_number,
                "area_id": area_id,
                "ultimo_mensaje": body,
                "ultimo_mensaje_at": "now()",
                "no_leidos": 1,
                "activa": True,
            }).execute()
            if nueva.data:
                conv_id = nueva.data[0]["id"]

        if conv_id:
            db.table("mensajes_wa").insert({
                "conversacion_id": conv_id,
                "direccion": "entrante",
                "contenido": body,
            }).execute()

        # Notificar al área
        if conv_id:
            try:
                usuarios_area = db.table("usuarios_sistema").select("id").eq(
                    "area_id", area_id
                ).eq("activo", True).execute().data or []
                notifs = [{
                    "usuario_id": u["id"],
                    "tipo": "wa_recibido",
                    "titulo": f"💬 Nuevo mensaje WA — {area_nombre}",
                    "descripcion": f"{profile or from_number}: {body[:80]}",
                    "ticket_id": None,
                } for u in usuarios_area]
                if notifs:
                    db.table("notificaciones").insert(notifs).execute()
            except Exception as e:
                logger.error(f"[META] Error notificando área: {e}")

        # Bot: igual que en Twilio, solo para Recepción
        if area_nombre != "Recepción" or msg.get("type") not in ("text", "button", "interactive"):
            return

        estado = get_estado(from_number)
        texto_respuesta = await procesar_mensaje(from_number, body, estado)
        if not texto_respuesta:
            return

        try:
            await enviar_texto(phone_number_id, from_number, texto_respuesta)
        except MetaError as e:
            logger.error(f"[META] No se pudo enviar respuesta del bot: {e}")
            return

        if conv_id:
            db.table("mensajes_wa").insert({
                "conversacion_id": conv_id,
                "direccion": "saliente",
                "contenido": texto_respuesta,
            }).execute()
            db.table("conversaciones_wa").update({
                "ultimo_mensaje": texto_respuesta[:100],
                "ultimo_mensaje_at": "now()",
            }).eq("id", conv_id).execute()

    except Exception as e:
        logger.exception(f"[META] Error procesando mensaje entrante: {e}")