"""
Envío de mensajes por WhatsApp Cloud API (Meta directo).
Variables en Railway:
  META_ACCESS_TOKEN  -> token permanente del system user n3api
  META_API_VERSION   -> opcional, default v25.0
"""
import os
import asyncio
import logging
import requests

logger = logging.getLogger("meta_service")

META_API_VERSION = os.getenv("META_API_VERSION", "v25.0")
GRAPH_URL = f"https://graph.facebook.com/{META_API_VERSION}"


class MetaError(Exception):
    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


class MetaVentanaExpirada(MetaError):
    """El cliente no ha escrito en 24 hrs: solo se puede mandar plantilla."""


def _token() -> str:
    token = os.getenv("META_ACCESS_TOKEN")
    if not token:
        raise MetaError("META_ACCESS_TOKEN no está configurado en Railway")
    return token


def normalizar_para_meta(telefono: str) -> str:
    """Meta usa solo dígitos: 52 + 10 dígitos (sin + y sin el 1 extra)."""
    digitos = "".join(c for c in (telefono or "") if c.isdigit())
    if len(digitos) == 10:
        digitos = "52" + digitos
    if digitos.startswith("521") and len(digitos) == 13:
        digitos = "52" + digitos[3:]
    return digitos


def normalizar_para_crm(telefono: str) -> str:
    """Mismo formato que guarda el lado de Twilio: +52XXXXXXXXXX (13 chars)."""
    return "+" + normalizar_para_meta(telefono)


def _post_mensaje(phone_number_id: str, payload: dict) -> dict:
    url = f"{GRAPH_URL}/{phone_number_id}/messages"
    resp = requests.post(
        url,
        headers={
            "Authorization": f"Bearer {_token()}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=20,
    )
    try:
        data = resp.json()
    except ValueError:
        data = {}

    if resp.status_code >= 400 or "error" in data:
        err = data.get("error", {})
        code = err.get("code")
        msg = err.get("error_user_msg") or err.get("message") or resp.text
        logger.error(f"[META] Error enviando | code={code} | {msg} | payload_to={payload.get('to')}")
        if code == 131047:
            raise MetaVentanaExpirada(msg, code)
        raise MetaError(msg, code)

    return data


async def enviar_texto(phone_number_id: str, telefono: str, texto: str) -> str | None:
    """Texto libre. Solo funciona dentro de la ventana de 24 hrs."""
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": normalizar_para_meta(telefono),
        "type": "text",
        "text": {"preview_url": True, "body": texto},
    }
    data = await asyncio.to_thread(_post_mensaje, phone_number_id, payload)
    wamid = (data.get("messages") or [{}])[0].get("id")
    logger.info(f"[META] Texto enviado | from_id={phone_number_id} to={payload['to']} wamid={wamid}")
    return wamid


async def enviar_plantilla(
    phone_number_id: str,
    telefono: str,
    nombre_plantilla: str,
    idioma: str = "es_MX",
    parametros_body: list | None = None,
) -> str | None:
    """Plantilla aprobada. Sirve para iniciar conversación o fuera de la ventana."""
    template = {"name": nombre_plantilla, "language": {"code": idioma}}
    if parametros_body:
        template["components"] = [{
            "type": "body",
            "parameters": [{"type": "text", "text": str(p)} for p in parametros_body],
        }]

    payload = {
        "messaging_product": "whatsapp",
        "to": normalizar_para_meta(telefono),
        "type": "template",
        "template": template,
    }
    data = await asyncio.to_thread(_post_mensaje, phone_number_id, payload)
    wamid = (data.get("messages") or [{}])[0].get("id")
    logger.info(f"[META] Plantilla '{nombre_plantilla}' enviada | to={payload['to']} wamid={wamid}")
    return wamid