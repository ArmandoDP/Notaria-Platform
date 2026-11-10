# meta_webhook.py
import os
import logging
from fastapi import APIRouter, Request, Query, HTTPException
from fastapi.responses import PlainTextResponse

logger = logging.getLogger("meta_webhook")

router = APIRouter(prefix="/api/meta", tags=["meta"])

META_VERIFY_TOKEN = os.getenv("META_VERIFY_TOKEN")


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
async def recibir_webhook(request: Request):
    """Meta manda aquí los mensajes entrantes y los estados (sent, delivered, read)."""
    payload = await request.json()

    try:
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                phone_number_id = value.get("metadata", {}).get("phone_number_id")
                numero_area = value.get("metadata", {}).get("display_phone_number")

                for msg in value.get("messages", []):
                    logger.info(
                        f"[META] Mensaje entrante | area_num={numero_area} "
                        f"phone_number_id={phone_number_id} de={msg.get('from')} "
                        f"tipo={msg.get('type')} data={msg}"
                    )

                for status in value.get("statuses", []):
                    logger.info(
                        f"[META] Estado | id={status.get('id')} "
                        f"status={status.get('status')} para={status.get('recipient_id')}"
                    )
    except Exception as e:
        logger.exception(f"Error procesando webhook de Meta: {e}")

    # Siempre responder 200 rápido, si no Meta reintenta y acaba desactivando el webhook
    return {"status": "ok"}