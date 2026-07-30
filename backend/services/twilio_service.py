import os
from typing import Optional

# ─── Content SIDs de plantillas aprobadas por Meta ───────────────────────────
# Estos se actualizan cuando Meta apruebe las plantillas en Twilio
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

def _from_number(area_nombre: str = None) -> str:
    """
    Devuelve el número de WhatsApp del área correspondiente.
    Si no hay número configurado para el área, usa el número por defecto.
    """
    from services.supabase_client import get_db
    
    numero = None
    
    if area_nombre:
        try:
            db     = get_db()
            result = db.table("areas").select("numero_twilio").eq("nombre", area_nombre).single().execute()
            if result.data and result.data.get("numero_twilio"):
                numero = result.data["numero_twilio"]
        except:
            pass
    
    if not numero:
        numero = os.getenv("TWILIO_WHATSAPP_FROM", "+14155238886")

    # Normalizar — Twilio necesita +521 para números mexicanos
    numero = numero.strip().replace(" ", "")
    if numero.startswith("+52") and not numero.startswith("+521") and len(numero) == 13:
        numero = "+521" + numero[3:]
        print(f">>> numero antes: '{numero}' len: {len(numero)}")
        # normalización
        print(f">>> numero después: '{numero}'")

    return f"whatsapp:{numero}"

def _send_template(
    client,
    to:           str,
    from_number:  str,
    template_key: str,
    variables:    dict,
) -> bool:
    """
    Envía un mensaje usando plantilla aprobada por Meta.
    Si la plantilla no está configurada aún, usa body= como fallback (sandbox).
    """
    content_sid = get_templates().get(template_key, "")
    
    if content_sid:
        # Producción — usar plantilla aprobada por Meta
        try:
            client.messages.create(
                from_=from_number,
                to=f"whatsapp:{to}",
                content_sid=content_sid,
                content_variables=str(variables).replace("'", '"'),
            )
            return True
        except Exception as e:
            print(f">>> Error enviando plantilla {template_key}: {e}")
            return False
    else:
        # Sandbox / fallback — usar body= libre
        print(f">>> [SANDBOX] Plantilla '{template_key}' no configurada — usando body libre")
        texto = _build_fallback_body(template_key, variables)
        try:
            client.messages.create(
                from_=from_number,
                to=f"whatsapp:{to}",
                body=texto,
            )
            return True
        except Exception as e:
            print(f">>> Error enviando WA fallback: {e}")
            return False

def _build_fallback_body(template_key: str, variables: dict) -> str:
    """Texto de fallback para sandbox cuando no hay plantilla aprobada"""
    if template_key == "bienvenida":
        return (
            f"Hola {variables.get('1', 'Cliente')} 👋\n\n"
            f"Bienvenido a *Notaría Pública No. 3* de Celaya, Guanajuato 🏛️\n\n"
            f"Soy *N3 AI*, el asistente de Inteligencia Artificial de la notaría.\n\n"
            f"Escribe el número de la opción:\n"
            f"1️⃣ Cancelación de hipoteca\n"
            f"2️⃣ Compraventa de inmueble\n"
            f"3️⃣ Testamento\n"
            f"4️⃣ Poder notarial\n"
            f"5️⃣ Copias certificadas\n"
            f"6️⃣ Otro trámite\n"
            f"0️⃣ Hablar con un asesor"
        )
    elif template_key == "confirmacion_solicitud":
        return (
            f"✅ Tu solicitud fue registrada exitosamente\n\n"
            f"Hola {variables.get('1', 'Cliente')}, nuestro sistema de IA ha procesado tu solicitud.\n\n"
            f"📋 Trámite: {variables.get('2', '')}\n"
            f"🎫 Expediente: {variables.get('3', '')}\n"
            f"📅 Fecha: {variables.get('4', '')}\n\n"
            f"Un asesor se pondrá en contacto contigo a la brevedad.\n\n"
            f"_Notaría Pública No. 3 · Celaya, Gto._ 🏛️"
        )
    elif template_key == "recordatorio_documentos":
        return (
            f"📄 Recordatorio — Documentos pendientes\n\n"
            f"Hola {variables.get('1', 'Cliente')}, tu expediente *{variables.get('2', '')}* "
            f"tiene documentos pendientes para el trámite *{variables.get('3', '')}*.\n\n"
            f"Sube tus documentos aquí:\n{variables.get('4', '')}\n\n"
            f"_Notaría Pública No. 3 · Celaya, Gto._ 🏛️"
        )
    elif template_key == "link_carga":
        return (
            f"🔗 Tu enlace para subir documentos\n\n"
            f"Hola {variables.get('1', 'Cliente')}, aquí está tu enlace personalizado "
            f"para el trámite *{variables.get('2', '')}* · Expediente *{variables.get('3', '')}*.\n\n"
            f"👇 Accede aquí:\n{variables.get('4', '')}\n\n"
            f"Este enlace es personal y exclusivo para ti.\n\n"
            f"_Notaría Pública No. 3 · Celaya, Gto._ 🏛️"
        )
    return ""

# ─── Funciones públicas ───────────────────────────────────────────────────────

async def send_wa_confirmacion(
    telefono:      str,
    nombre:        str,
    tramite:       str,
    numero_ticket: str,
    area_nombre:   str = None,
) -> bool:
    client = _get_client()
    from datetime import datetime
    fecha = datetime.now().strftime("%d de %B de %Y")

    if not client:
        print(f"[WA MOCK] Confirmación → {telefono}: {nombre} / {tramite} / {numero_ticket}")
        return True

    return _send_template(
        client      = client,
        to          = telefono,
        from_number = _from_number(area_nombre),
        template_key= "confirmacion_solicitud",
        variables   = {"1": nombre, "2": tramite, "3": numero_ticket, "4": fecha},
    )

async def send_wa_recordatorio(
    telefono:      str,
    nombre:        str,
    numero_ticket: str,
    link_carga:    str = "",
    tramite:       str = "",
    area_nombre:   str = None,
    mensaje_extra: Optional[str] = None,
) -> bool:
    client = _get_client()

    if not client:
        print(f"[WA MOCK] Recordatorio → {telefono}: {nombre} / {numero_ticket}")
        return True

    if mensaje_extra:
        # Mensaje libre personalizado — solo en sandbox
        try:
            client.messages.create(
                from_=_from_number(area_nombre),
                to=f"whatsapp:{telefono}",
                body=mensaje_extra,
            )
            return True
        except Exception as e:
            print(f">>> Error WA recordatorio personalizado: {e}")
            return False

    return _send_template(
        client      = client,
        to          = telefono,
        from_number = _from_number(area_nombre),
        template_key= "recordatorio_documentos",
        variables   = {"1": nombre, "2": numero_ticket, "3": tramite, "4": link_carga},
    )

async def send_wa_link_carga(
    telefono:      str,
    nombre:        str,
    tramite:       str,
    numero_ticket: str,
    link:          str,
    area_nombre:   str = None,
) -> bool:
    client = _get_client()

    if not client:
        print(f"[WA MOCK] Link carga → {telefono}: {link}")
        return True

    return _send_template(
        client      = client,
        to          = telefono,
        from_number = _from_number(area_nombre),
        template_key= "link_carga",
        variables   = {"1": nombre, "2": tramite, "3": numero_ticket, "4": link},
    )

async def send_wa_bienvenida(
    telefono:    str,
    nombre:      str,
    area_nombre: str = None,
) -> bool:
    client = _get_client()

    if not client:
        print(f"[WA MOCK] Bienvenida → {telefono}: {nombre}")
        return True

    return _send_template(
        client      = client,
        to          = telefono,
        from_number = _from_number(area_nombre),
        template_key= "bienvenida",
        variables   = {"1": nombre},
    )