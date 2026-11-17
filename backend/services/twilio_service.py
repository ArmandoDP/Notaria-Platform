"""
Envíos automáticos del CRM (bienvenida, confirmación, recordatorio, link de carga).

Si el área ya está en Meta (tiene meta_phone_number_id), se envía por la API de Meta
con la plantilla equivalente. Si no, se usa Twilio como antes.
El nombre de este archivo se conserva para no romper los imports existentes.
"""
import os
import logging
from typing import Optional

logger = logging.getLogger("twilio_service")

# ─── Twilio (legado) ─────────────────────────────────────────────────────────
def get_templates() -> dict:
    return {
        "bienvenida":              os.getenv("TWILIO_TEMPLATE_BIENVENIDA",        ""),
        "confirmacion_solicitud":  os.getenv("TWILIO_TEMPLATE_CONFIRMACION",      ""),
        "recordatorio_documentos": os.getenv("TWILIO_TEMPLATE_RECORDATORIO",      ""),
        "link_carga":              os.getenv("TWILIO_TEMPLATE_LINK_CARGA",        ""),
        "reactivar":               os.getenv("TWILIO_TEMPLATE_REACTIVAR",         ""),
        "contacto_area":           os.getenv("TWILIO_TEMPLATE_CONTACTO_AREA",     ""),
        "atencion_cliente":        os.getenv("TWILIO_TEMPLATE_ATENCION_CLIENTE",  ""),
    }


# Plantillas nuevas (Excel de Arturo): {{1}} = área, {{2}} = quien escribe
PLANTILLAS_META = {
    "recordatorio_documentos": "recordatorio_2",
    "reactivar":               "reactivar_2",
}
FIRMA_GENERICA = "el equipo de la notaría"

# Las plantillas viejas que el CRM mandaba solo (confirmación, bienvenida, link de carga)
# quedan APAGADAS. Para volver a prenderlas: ENVIOS_AUTOMATICOS_WA=true
ENVIOS_AUTOMATICOS = os.getenv("ENVIOS_AUTOMATICOS_WA", "false").strip().lower() in ("1", "true", "si", "sí")


def _apagado(tipo: str, telefono: str) -> bool:
    logger.info(f"[WA] Envío automático '{tipo}' a {telefono} desactivado (ENVIOS_AUTOMATICOS_WA=false)")
    return True


def _get_client():
    try:
        from twilio.rest import Client
        sid   = os.getenv("TWILIO_ACCOUNT_SID")
        token = os.getenv("TWILIO_AUTH_TOKEN")
        if not sid or not token:
            return None
        return Client(sid, token)
    except Exception:
        return None


def _from_number(area_nombre: str = None) -> str:
    from services.supabase_client import get_db
    numero = None
    if area_nombre:
        try:
            result = get_db().table("areas").select("numero_twilio").eq("nombre", area_nombre).single().execute()
            if result.data and result.data.get("numero_twilio"):
                numero = result.data["numero_twilio"]
        except Exception:
            pass
    if not numero:
        numero = os.getenv("TWILIO_WHATSAPP_FROM", "+14155238886")
    numero = numero.strip().replace(" ", "")
    if numero.startswith("+52") and not numero.startswith("+521") and len(numero) == 13:
        numero = "+521" + numero[3:]
    return f"whatsapp:{numero}"


def _send_template_twilio(client, to: str, from_number: str, template_key: str, variables: dict) -> bool:
    content_sid = get_templates().get(template_key, "")
    if not content_sid:
        logger.warning(f"[TWILIO] Plantilla '{template_key}' no configurada")
        return False
    try:
        client.messages.create(
            from_=from_number,
            to=f"whatsapp:{to}",
            content_sid=content_sid,
            content_variables=str(variables).replace("'", '"'),
        )
        return True
    except Exception as e:
        logger.error(f"[TWILIO] Error enviando plantilla {template_key}: {e}")
        return False


# ─── Meta ────────────────────────────────────────────────────────────────────
def _area_meta(area_nombre: str | None) -> dict | None:
    """Área (con número de Meta) por nombre; si no tiene, la de Recepción."""
    from services.supabase_client import get_db
    db = get_db()
    for nombre in ([area_nombre] if area_nombre else []) + ["Recepción"]:
        try:
            r = db.table("areas").select("id, nombre, meta_phone_number_id").eq("nombre", nombre).limit(1).execute()
            if r.data and r.data[0].get("meta_phone_number_id"):
                return r.data[0]
        except Exception:
            pass
    return None


def _registrar_en_chat(area: dict, telefono: str, nombre: str, tipo: str, contenido: str, wamid: str | None, plantilla: str | None = None):
    """Deja el mensaje automático en el chat del CRM para que el área lo vea."""
    try:
        from services.supabase_client import get_db
        from services.meta_service import normalizar_para_crm
        from services.wa_store import guardar_mensaje, actualizar_conversacion, buscar_o_crear_conversacion, preview
        db = get_db()
        conv = buscar_o_crear_conversacion(db, normalizar_para_crm(telefono), area["id"], nombre)
        if not conv:
            return
        guardar_mensaje(db, conv["id"], "saliente", tipo, contenido, wa_message_id=wamid, estado="enviado", plantilla=plantilla)
        actualizar_conversacion(db, conv["id"], preview(tipo, contenido), "saliente")
    except Exception as e:
        logger.error(f"[META] No se pudo registrar el mensaje en el chat: {e}")


async def _enviar(
    telefono: str,
    nombre: str,
    template_key: str,
    variables: dict,
    area_nombre: str | None = None,
    texto_libre: str | None = None,
) -> bool:
    area = _area_meta(area_nombre)

    if area:
        from services.meta_service import enviar_texto, enviar_plantilla, MetaError, MetaVentanaExpirada
        phone_id = area["meta_phone_number_id"]
        if texto_libre:
            try:
                wamid = await enviar_texto(phone_id, telefono, texto_libre)
                _registrar_en_chat(area, telefono, nombre, "text", texto_libre, wamid)
                return True
            except MetaVentanaExpirada:
                logger.info("[META] Ventana cerrada, se manda la plantilla en su lugar")
            except MetaError as e:
                logger.error(f"[META] Error enviando texto libre: {e}")
                return False
        if template_key not in PLANTILLAS_META:
            logger.info(f"[META] La plantilla '{template_key}' ya no se usa; no se envía")
            return False
        try:
            params = [area["nombre"], FIRMA_GENERICA]
            wamid, texto, nombre_real = await enviar_plantilla(phone_id, telefono, PLANTILLAS_META[template_key], params)
            _registrar_en_chat(area, telefono, nombre, "template", texto, wamid, nombre_real)
            return True
        except MetaError as e:
            logger.error(f"[META] Error enviando plantilla {template_key}: {e}")
            return False

    # Sin área en Meta: Twilio
    client = _get_client()
    if not client:
        logger.info(f"[WA MOCK] {template_key} → {telefono}: {variables}")
        return True
    if texto_libre:
        try:
            client.messages.create(from_=_from_number(area_nombre), to=f"whatsapp:{telefono}", body=texto_libre)
            return True
        except Exception as e:
            logger.error(f"[TWILIO] Error texto libre: {e}")
            return False
    return _send_template_twilio(client, telefono, _from_number(area_nombre), template_key, variables)


# ─── Funciones públicas (mismas firmas que antes) ────────────────────────────
async def send_wa_confirmacion(
    telefono: str,
    nombre: str,
    tramite: str,
    numero_ticket: str,
    area_nombre: str = None,
) -> bool:
    if not ENVIOS_AUTOMATICOS:
        return _apagado("confirmación", telefono)
    from datetime import datetime
    meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
             "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
    hoy = datetime.now()
    fecha = f"{hoy.day} de {meses[hoy.month - 1]} de {hoy.year}"
    return await _enviar(
        telefono, nombre, "confirmacion_solicitud",
        {"1": nombre, "2": tramite, "3": numero_ticket, "4": fecha},
        area_nombre,
    )


async def send_wa_recordatorio(
    telefono: str,
    nombre: str,
    numero_ticket: str,
    link_carga: str = "",
    tramite: str = "",
    area_nombre: str = None,
    mensaje_extra: Optional[str] = None,
) -> bool:
    return await _enviar(
        telefono, nombre, "recordatorio_documentos",
        {"1": nombre, "2": numero_ticket, "3": tramite, "4": link_carga},
        area_nombre,
        texto_libre=mensaje_extra,
    )


async def send_wa_link_carga(
    telefono: str,
    nombre: str,
    tramite: str,
    numero_ticket: str,
    link: str,
    area_nombre: str = None,
) -> bool:
    if not ENVIOS_AUTOMATICOS:
        return _apagado("link de carga", telefono)
    return await _enviar(
        telefono, nombre, "link_carga",
        {"1": nombre, "2": tramite, "3": numero_ticket, "4": link},
        area_nombre,
    )


async def send_wa_bienvenida(
    telefono: str,
    nombre: str,
    area_nombre: str = None,
) -> bool:
    if not ENVIOS_AUTOMATICOS:
        return _apagado("bienvenida", telefono)
    return await _enviar(telefono, nombre, "bienvenida", {"1": nombre}, area_nombre)