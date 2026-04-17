import os
from typing import Optional

def _get_client():
    try:
        from twilio.rest import Client
        sid   = os.getenv("TWILIO_ACCOUNT_SID")
        token = os.getenv("TWILIO_AUTH_TOKEN")
        if not sid or not token:
            return None
        return Client(sid, token)
    except:
        return None

def _from_number():
    return f"whatsapp:{os.getenv('TWILIO_WHATSAPP_FROM', '+14155238886')}"

async def send_wa_confirmacion(telefono: str, nombre: str, tramite: str, numero_ticket: str) -> bool:
    client = _get_client()
    mensaje = f"Hola {nombre}, tu solicitud de *{tramite}* fue recibida en Notaría No. 3. Tu número de seguimiento es *{numero_ticket}*."

    if not client:
        print(f"[WA MOCK] Confirmación → {telefono}: {mensaje}")
        return True

    try:
        client.messages.create(from_=_from_number(), to=f"whatsapp:{telefono}", body=mensaje)
        return True
    except Exception as e:
        print(f"Twilio error: {e}")
        return False

async def send_wa_recordatorio(telefono: str, nombre: str, numero_ticket: str, mensaje_extra: Optional[str] = None) -> bool:
    client = _get_client()
    mensaje = mensaje_extra or f"Hola {nombre}, te escribimos de Notaría No. 3 sobre tu trámite *{numero_ticket}*. Por favor comunícate con nosotros."

    if not client:
        print(f"[WA MOCK] Recordatorio → {telefono}: {mensaje}")
        return True

    try:
        client.messages.create(from_=_from_number(), to=f"whatsapp:{telefono}", body=mensaje)
        return True
    except Exception as e:
        print(f"Twilio error: {e}")
        return False