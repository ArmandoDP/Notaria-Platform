from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from fastapi.responses import Response
from services.twilio_service import send_wa_recordatorio
from services.supabase_client import get_db
from typing import Optional
from twilio.rest import Client
import os

router = APIRouter()
# Estado temporal para cuando la conversación aún no existe en BD
_estados_temp: dict = {}

def set_estado(db, telefono: str, estado: dict):
    try:
        # Intentar actualizar primero
        result = db.table("conversaciones_wa").update({
            "bot_estado": estado
        }).eq("telefono", telefono).eq("activa", True).execute()
        
        if result.data:
            print(f">>> Estado guardado para {telefono}: {estado.get('paso')}")
        else:
            # La conversación aún no existe — guardar en memoria temporal
            _estados_temp[telefono] = estado
            print(f">>> Estado guardado en memoria para {telefono}: {estado.get('paso')}")
    except Exception as e:
        print(f">>> Error guardando estado bot: {e}")
        _estados_temp[telefono] = estado

def get_estado(db, telefono: str) -> dict:
    # Primero revisar memoria temporal
    if telefono in _estados_temp:
        return _estados_temp[telefono]
    try:
        result = db.table("conversaciones_wa").select("bot_estado").eq(
            "telefono", telefono
        ).eq("activa", True).limit(1).execute()
        if result.data and result.data[0].get("bot_estado"):
            estado = result.data[0]["bot_estado"]
            if estado:  # no vacío
                return estado
    except:
        pass
    return {"paso": "inicio"}

class RecordatorioRequest(BaseModel):
    ticket_id:             str
    mensaje_personalizado: Optional[str] = None

@router.post("/recordatorio")
async def enviar_recordatorio(payload: RecordatorioRequest):
    db     = get_db()
    ticket = db.table("tickets").select(
        "numero, tramites_config(nombre), areas(nombre)"
    ).eq("id", payload.ticket_id).single().execute()
    
    if not ticket.data:
        raise HTTPException(404, "Ticket no encontrado")
    
    partes = db.table("partes").select(
        "nombre_completo, telefono"
    ).eq("ticket_id", payload.ticket_id).not_.is_("telefono", "null").order("orden").limit(1).execute()
    
    if not partes.data or not partes.data[0].get("telefono"):
        raise HTTPException(400, "No hay número de teléfono en este ticket")
    
    parte       = partes.data[0]
    area_nombre = ticket.data.get("areas", {}).get("nombre") if ticket.data.get("areas") else None
    tramite     = ticket.data.get("tramites_config", {}).get("nombre", "") if ticket.data.get("tramites_config") else ""

    from services.twilio_service import send_wa_recordatorio
    await send_wa_recordatorio(
        telefono      = parte["telefono"],
        nombre        = parte["nombre_completo"] or "Cliente",
        numero_ticket = ticket.data["numero"],
        tramite       = tramite,
        area_nombre   = area_nombre,
        mensaje_extra = payload.mensaje_personalizado,
    )
    
    db.table("ticket_eventos").insert({
        "ticket_id":   payload.ticket_id,
        "tipo":        "wa_enviado",
        "descripcion": f"Recordatorio WA enviado a {parte['telefono']}",
    }).execute()
    
    return {"status": "enviado", "telefono": parte["telefono"]}


@router.post("/webhook")
async def webhook_whatsapp(request: Request):
    form        = await request.form()
    body        = form.get("Body",  "").strip()
    profile     = form.get("ProfileName", "")

    # Normalizar from_number
    from_number = form.get("From", "").replace("whatsapp:", "")
    if from_number.startswith("+521") and len(from_number) == 14:
        from_number = "+52" + from_number[4:]

    # Normalizar to_number
    to_raw    = form.get("To", "")
    to_number = to_raw.replace("whatsapp:", "")
    print(f">>> To RAW: '{to_raw}' | sin whatsapp: '{to_number}' | len: {len(to_number)}")
    if to_number.startswith("+521") and len(to_number) == 14:
        to_number = "+52" + to_number[4:]
    print(f">>> To normalizado: '{to_number}'")

    NUMERO_RECEPCION = "+524613140516"

    print(f">>> WA recibido de {from_number}: {body}")
    print(f">>> To: {to_number} | Es recepción: {to_number == NUMERO_RECEPCION}")

    db = get_db()

    # Buscar área por número To
    area_id = None
    try:
        area_result = db.table("areas").select("id").eq("numero_twilio", to_number).limit(1).execute()
        if area_result.data:
            area_id = area_result.data[0]["id"]
    except:
        pass

    # Buscar o crear conversación
    conv_id = None
    try:
        conv_result = db.table("conversaciones_wa").select("id, no_leidos").eq("telefono", from_number).eq("activa", True).eq("area_id", area_id).limit(1).execute()
        if conv_result.data:
            conv_id   = conv_result.data[0]["id"]
            no_leidos = conv_result.data[0]["no_leidos"] + 1
            db.table("conversaciones_wa").update({
                "ultimo_mensaje":    body,
                "ultimo_mensaje_at": "now()",
                "no_leidos":         no_leidos,
            }).eq("id", conv_id).execute()
        else:
            nueva_conv = db.table("conversaciones_wa").insert({
                "telefono":          from_number,
                "nombre":            profile or from_number,
                "area_id":           area_id,
                "ultimo_mensaje":    body,
                "ultimo_mensaje_at": "now()",
                "no_leidos":         1,
            }).execute()
            if nueva_conv.data:
                conv_id = nueva_conv.data[0]["id"]
    except Exception as e:
        print(f"Error guardando conversación: {e}")

    # Guardar mensaje entrante
    if conv_id:
        try:
            db.table("mensajes_wa").insert({
                "conversacion_id": conv_id,
                "direccion":       "entrante",
                "contenido":       body,
            }).execute()
        except Exception as e:
            print(f"Error guardando mensaje entrante: {e}")

    # Detectar si es número de Recepción
    es_recepcion = to_number == NUMERO_RECEPCION

    # Procesar bot solo si es Recepción
    texto_respuesta = ""
    if es_recepcion:
        db_local        = get_db()
        estado          = get_estado(db_local, from_number)
        texto_respuesta = await procesar_mensaje(from_number, body, estado, db_local)
        set_estado(db_local, from_number, estado)
    else:
        # Los otros números solo reciben — sin bot automático
        # Solo notificar al área correspondiente
        if area_id and conv_id:
            try:
                db = get_db()
                usuarios_area = db.table("usuarios_sistema").select("id").eq(
                    "area_id", area_id
                ).eq("activo", True).execute().data or []

                area_nombre_result = db.table("areas").select("nombre").eq(
                    "id", area_id
                ).single().execute()
                area_nombre = area_nombre_result.data["nombre"] if area_nombre_result.data else "Área"

                notifs = [{
                    "usuario_id":  u["id"],
                    "tipo":        "wa_recibido",
                    "titulo":      f"💬 Nuevo mensaje WA — {area_nombre}",
                    "descripcion": f"{profile or from_number}: {body[:80]}",
                    "ticket_id":   None,
                } for u in usuarios_area]
                if notifs:
                    db.table("notificaciones").insert(notifs).execute()
            except Exception as e:
                print(f">>> Error notificando área: {e}")

    # Guardar mensaje saliente
    if conv_id and texto_respuesta:
        try:
            db.table("mensajes_wa").insert({
                "conversacion_id": conv_id,
                "direccion":       "saliente",
                "contenido":       texto_respuesta,
            }).execute()
            db.table("conversaciones_wa").update({
                "ultimo_mensaje":    texto_respuesta,
                "ultimo_mensaje_at": "now()",
            }).eq("id", conv_id).execute()
        except Exception as e:
            print(f"Error guardando mensaje saliente: {e}")

    # Enviar via Twilio
    # Enviar via TwiML — respuesta directa al mensaje entrante
    twiml_response = ""
    if texto_respuesta:
        texto_escapado = (texto_respuesta
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace("'", "&apos;")
            .replace('"', "&quot;")
        )
        twiml_response = f"<Message>{texto_escapado}</Message>"

    return Response(
        content=f"<?xml version='1.0' encoding='UTF-8'?><Response>{twiml_response}</Response>",
        media_type="application/xml"
    )


@router.post("/enviar")
async def enviar_mensaje_manual(request: Request):
    data     = await request.json()
    telefono = data.get("telefono")
    mensaje  = data.get("mensaje")
    conv_id  = data.get("conversacion_id")

    if not telefono or not mensaje:
        raise HTTPException(status_code=400, detail="telefono y mensaje son requeridos")

    db = get_db()

    # Obtener el número del área desde la conversación
    numero_from = None
    if conv_id:
        try:
            conv = db.table("conversaciones_wa").select(
                "area_id, areas(numero_twilio)"
            ).eq("id", conv_id).single().execute()
            if conv.data and conv.data.get("areas"):
                numero_from = conv.data["areas"].get("numero_twilio")
        except Exception as e:
            print(f">>> Error obteniendo número del área: {e}")

    # Fallback al número de Recepción si no hay número del área
    if not numero_from:
        try:
            recepcion = db.table("areas").select("numero_twilio").eq(
                "nombre", "Recepción"
            ).single().execute()
            if recepcion.data:
                numero_from = recepcion.data["numero_twilio"]
        except:
            pass

    # Último fallback — sandbox
    if not numero_from:
        numero_from = os.getenv("TWILIO_WHATSAPP_FROM", "+14155238886")

    # Normalizar número destino — agregar +521 si es necesario
    tel_destino = telefono.replace(" ", "").replace("-", "")
    if not tel_destino.startswith("+"):
        tel_destino = f"+521{tel_destino}"
    elif tel_destino.startswith("+52") and len(tel_destino) == 13:
        tel_destino = "+521" + tel_destino[3:]

    print(f">>> Enviando WA desde {numero_from} a {tel_destino}: {mensaje[:50]}")

    from services.twilio_service import _get_client
    client = _get_client()
    if client:
        try:
            # numero_from viene de la BD como +524613140516
            # Twilio lo tiene como +5214613140516 — hay que agregar el 1
            numero_from_twilio = numero_from.strip().replace(" ", "")
            if numero_from_twilio.startswith("+52") and not numero_from_twilio.startswith("+521"):
                numero_from_twilio = "+521" + numero_from_twilio[3:]

            print(f">>> From Twilio final: '{numero_from_twilio}'")

            print(f">>> From Twilio: 'whatsapp:{numero_from_twilio}'")
            print(f">>> numero_from BD: '{numero_from}'")
            print(f">>> numero_from_twilio: '{numero_from_twilio}'")
            print(f">>> tel_destino: '{tel_destino}'")
            print(f">>> telefono raw del request: '{telefono}'")
            print(f">>> tel_destino final: '{tel_destino}'")
            print(f">>> numero_from_twilio: '{numero_from_twilio}'")

            client.messages.create(
                from_=f"whatsapp:{numero_from_twilio}",
                to=f"whatsapp:{tel_destino}",
                body=mensaje
            )
            print(f">>> WA enviado exitosamente")
        except Exception as e:
            print(f">>> Error enviando WA: {e}")
            raise HTTPException(500, f"Error enviando WhatsApp: {str(e)}")

    if conv_id:
        db.table("mensajes_wa").insert({
            "conversacion_id": conv_id,
            "direccion":       "saliente",
            "contenido":       mensaje,
        }).execute()
        db.table("conversaciones_wa").update({
            "ultimo_mensaje":    mensaje,
            "ultimo_mensaje_at": "now()",
        }).eq("id", conv_id).execute()

    return {"ok": True}


# ─────────────────────────────────────────────
# CONSTANTES
# ─────────────────────────────────────────────

MENU_TEXTO = (
    "Bienvenido a la *Notaría Pública No. 3* de Celaya. 🏛️\n"
    "Soy el asistente virtual.\n\n"
    "¿En qué podemos ayudarte? Escribe el número:\n\n"
    "1️⃣ Cancelación de hipoteca\n"
    "2️⃣ Compraventa de un inmueble\n"
    "3️⃣ Testamento\n"
    "4️⃣ Poder notarial\n"
    "5️⃣ Copias certificadas o Testimonio\n"
    "6️⃣ Otros: Donaciones, Actos de Sociedades, etc.\n\n"
    "0️⃣ Hablar con un asesor"
)

OPCIONES_TRAMITE = {
    "2": "Compraventa de inmueble",
    "3": "Testamento",
    "4": "Poder notarial",
    "5": "Copias certificadas o Testimonio",
}

TRAMITE_SLUGS = {
    "Cancelación de hipoteca":          "cancelacion-hipoteca-bancos",
    "Compraventa de inmueble":           "compraventa-pf",
    "Compraventa persona física":        "compraventa-pf",
    "Testamento":                        "testamento",
    "Testamento público abierto":        "testamento",
    "Poder notarial":                    "poder-pf",
    "Poder notarial — persona física":   "poder-pf",
    "Copias certificadas o Testimonio": "nuevo-tramite-1780679314221582127",
    "asesoría":                          "asesoria-por-asignar",
}

CHECKLISTS = {
    "Cancelación de hipoteca": (
        "📋 *Estimado cliente, te compartimos los requisitos para tu trámite:*\n\n"
        "• Carta de instrucción de cancelación dirigida al Notario\n"
        "  _(se solicita a la institución donde te otorgaron tu crédito)_\n"
        "• Certificado de gravamen con vigencia no mayor a 6 meses\n"
        "  _(se solicita en el Registro Público de la Propiedad del municipio donde se encuentra tu inmueble)_\n"
        "• Copia de identificación oficial vigente del titular\n"
        "• Constancia de Situación Fiscal ACTUALIZADA (no mayor a 3 meses)\n"
        "• Llenado de datos generales _(se entrega en notaría al momento de comenzar el trámite)_\n"
        "• Copia de la escritura tomada de la original _(solamente cuando sea de otra notaría)_\n\n"
        "*EN CASO DE SOLICITAR POR DEFUNCIÓN:*\n"
        "• Acta de defunción del titular\n"
        "• Copia de identificación oficial vigente del solicitante\n\n"
        "_Notaría Pública No. 3 · Celaya, Gto. 🏛️_"
    ),
    "Compraventa de inmueble": (
        "📋 *Estimado cliente, te compartimos los requisitos para tu trámite:*\n\n"
        "*DOCUMENTACIÓN DEL COMPRADOR:*\n"
        "• Dos identificaciones oficiales vigentes\n"
        "  _(credencial para votar, licencia de conducir, pasaporte)_\n"
        "• Acta de nacimiento original con código QR _(vigencia no mayor a 6 meses)_\n"
        "• Acta de matrimonio original\n"
        "• Comprobante de domicilio actual _(no mayor a 3 meses, no puede ser predial ni agua)_\n"
        "• CURP actualizada\n"
        "• Constancia de Situación Fiscal ACTUALIZADA _(obligatorio)_\n\n"
        "*DOCUMENTACIÓN DEL VENDEDOR:*\n"
        "• Dos identificaciones oficiales vigentes\n"
        "• Acta de nacimiento original con código QR _(vigencia no mayor a 6 meses)_\n"
        "• Acta de matrimonio original\n"
        "  _(si está casado por sociedad conyugal deberá comparecer el cónyuge)_\n"
        "• Comprobante de domicilio actual _(no mayor a 3 meses)_\n"
        "• CURP\n"
        "• Constancia de Situación Fiscal ACTUALIZADA _(obligatorio)_\n\n"
        "*INFORMACIÓN Y DOCUMENTACIÓN DEL INMUEBLE:*\n"
        "• Precio de venta acordado entre las partes\n"
        "• Forma de pago\n"
        "• Escritura de propiedad con anexos\n"
        "• Pago de predial al corriente o constancia de no adeudo\n"
        "• Pago de agua al corriente o constancia de no adeudo\n"
        "• Pago de luz al corriente\n"
        "• Avalúo fiscal con sellos de autorización de catastro\n"
        "• Certificado de clave catastral _(solo inmuebles en Celaya)_\n\n"
        "⚠️ _Si el inmueble fue adquirido con crédito hipotecario, deberá presentar la escritura de cancelación de hipoteca._\n\n"
        "_La solicitud de más documentación queda supeditada a la revisión._\n\n"
        "_Notaría Pública No. 3 · Celaya, Gto. 🏛️_"
    ),
    "Testamento": (
        "📋 *Estimado cliente, te compartimos los requisitos para tu trámite:*\n\n"
        "• Acta de nacimiento del testador en ORIGINAL actualizada _(no mayor a 6 meses)_\n"
        "• Copia de identificación oficial reciente con fotografía y firma\n"
        "  _(credencial de elector, pasaporte, etc.)_\n"
        "  _Es necesario presentar el original al momento de la firma_\n"
        "• CURP\n"
        "• Constancia de Situación Fiscal actualizada\n"
        "• Llenar el formulario proporcionado por la notaría\n"
        "• Copia del acta de nacimiento de los herederos y albacea\n\n"
        "_Notaría Pública No. 3 · Celaya, Gto. 🏛️_"
    ),
    "Poder notarial": (
        "📋 *Estimado cliente, te compartimos los requisitos para tu trámite:*\n\n"
        "*DOCUMENTACIÓN DEL PODERDANTE _(persona que otorga el poder)_:*\n"
        "• INE o Pasaporte vigente\n"
        "• Copia del acta de nacimiento actualizada\n"
        "• CURP\n"
        "• Constancia de Situación Fiscal _(fecha de emisión reciente)_\n"
        "• Comprobante de domicilio reciente _(del mes en curso)_\n"
        "• Copia del acta de matrimonio _(en su caso)_\n\n"
        "*DOCUMENTACIÓN DEL APODERADO _(persona a quien se le otorga el poder)_:*\n"
        "• INE o Pasaporte vigente\n"
        "• Constancia de Situación Fiscal _(fecha de emisión reciente)_\n\n"
        "_Notaría Pública No. 3 · Celaya, Gto. 🏛️_"
    ),
    "Copias certificadas o Testimonio": (
        "📋 *Estimado cliente, te compartimos los requisitos para tu solicitud:*\n\n"
        "• Identificación oficial vigente del titular\n\n"
        "_Notaría Pública No. 3 · Celaya, Gto. 🏛️_"
    ),
}

TEXTO_ASESOR = (
    "Por supuesto, con gusto te ayudamos. 😊\n\n"
    "En un momento un asesor te atenderá directamente.\n\n"
    "🕐 Horario: Lun–Vie 9:00–18:00 hrs.\n"
    "📞 461 613 1144"
)

TEXTO_NO_ENTENDI = "No entendí tu respuesta 😊\nPor favor responde *SÍ* o *NO*."

def _normalizar(msg: str) -> str:
    m = msg.strip().lower()
    m = m.replace('í','i').replace('é','e').replace('á','a').replace('ó','o').replace('ú','u').replace('ü','u')
    return ''.join(c for c in m if c.isalnum() or c == ' ').strip()

def es_si(msg: str) -> bool:
    return _normalizar(msg) in {
        "si", "s", "yes", "claro", "correcto", "ok", "dale", "arre",
        "afirmativo", "efectivamente", "por supuesto", "de acuerdo",
        "va", "sale", "simon", "yep", "yap", "1", "sip", "sep",
        "asi es", "exacto", "exactamente", "confirmo", "confirmado"
    }

def es_no(msg: str) -> bool:
    return _normalizar(msg) in {
        "no", "n", "nel", "nop", "nope", "negativo", "para nada",
        "todavia no", "aun no", "0", "negado", "nanai", "nones"
    }

def es_valido_sino(msg: str) -> bool:
    return es_si(msg) or es_no(msg)


# ─────────────────────────────────────────────
# BOT — Flujo principal
# ─────────────────────────────────────────────

async def procesar_mensaje(telefono: str, mensaje: str, estado: dict, db=None) -> str:
    paso = estado.get("paso", "inicio")
    msg  = mensaje.strip()

    # Palabras clave globales
    if msg.lower() in ["nuevo", "nueva solicitud", "otro tramite", "otro trámite"]:
        set_estado(db, telefono, {"paso": "menu"})
        return MENU_TEXTO

    if msg.lower() in ["asesor", "hablar con asesor", "ayuda", "help"]:
        conversaciones[telefono] = {"paso": "fin"}
        return TEXTO_ASESOR

    # Si ya terminó el flujo
    if paso == "fin":
        db = get_db()
        try:
            conv_result = db.table("conversaciones_wa").select(
                "ticket_id, nombre"
            ).eq("telefono", telefono).eq("activa", True).limit(1).execute()

            if conv_result.data and conv_result.data[0].get("ticket_id"):
                nombre_cliente = conv_result.data[0].get("nombre", "").split()[0] or "Cliente"
                ticket_result  = db.table("tickets").select("numero").eq(
                    "id", conv_result.data[0]["ticket_id"]
                ).single().execute()

                if ticket_result.data:
                    numero = ticket_result.data["numero"]
                    return (
                        f"Hola {nombre_cliente} 👋\n\n"
                        f"Tu solicitud *{numero}* está siendo atendida por nuestro equipo.\n\n"
                        f"¿En qué más te podemos ayudar?\n\n"
                        f"Escribe *nuevo* para hacer otra solicitud\n"
                        f"Escribe *asesor* para hablar directamente con alguien 👤"
                    )
        except Exception as e:
            print(f">>> Error verificando ticket activo: {e}")

        set_estado(db, telefono, {"paso": "menu"})
        return MENU_TEXTO

    # Reinicio con hola
    if msg.lower() in ["hola", "hi", "buenas", "buenos días", "menu", "menú", "inicio", "reiniciar"]:
        set_estado(db, telefono, {"paso": "menu"})
        return MENU_TEXTO

    # Inicio
    if paso == "inicio":
        set_estado(db, telefono, {"paso": "menu"})
        return MENU_TEXTO

    # ── MENÚ ──
    if paso == "menu":
        if msg == "0":
            conversaciones[telefono] = {"paso": "fin"}
            return TEXTO_ASESOR

        elif msg == "1":
            # Flujo especial cancelación de hipoteca
            conversaciones[telefono] = {"paso": "cancelacion_nombre", "tramite": "Cancelación de hipoteca"}
            return (
                "Perfecto. Para iniciar tu solicitud de *Cancelación de hipoteca* "
                "necesitamos algunos datos.\n\n¿Cuál es tu nombre completo?"
            )

        elif msg in OPCIONES_TRAMITE:
            tramite = OPCIONES_TRAMITE[msg]
            conversaciones[telefono] = {"paso": "nombre", "tramite": tramite}
            return (
                f"Perfecto. Para iniciar tu solicitud de *{tramite}* "
                f"necesitamos algunos datos.\n\n¿Cuál es tu nombre completo?"
            )

        elif msg == "6":
            conversaciones[telefono] = {"paso": "descripcion_otro"}
            return (
                "Por supuesto, con gusto te ayudamos con cualquier trámite notarial. 😊\n\n"
                "¿Puedes describirnos brevemente qué necesitas?\n"
                "No te preocupes si no sabes el nombre exacto, nuestro equipo te orientará."
            )

        elif msg == "7":
            conversaciones[telefono] = {"paso": "fin"}
            return (
                "Para trámites administrativos comunícate directamente con nuestra área administrativa:\n\n"
                "📞 461 613 1144\n"
                "Horario: Lun-Vie 9am-6pm\n\n"
                "*Notaría Pública No. 3 · Celaya, Gto.*"
            )

        else:
            return "Por favor escribe el número de la opción que deseas (0-7) 😊"

    # ── FLUJO TRÁMITES 2-5 ──
    elif paso == "nombre":
        msg_limpio = msg.strip()
        # Validar nombre — mínimo 3 chars, debe tener al menos un espacio (nombre y apellido)
        if len(msg_limpio) < 3 or msg_limpio.isdigit():
            return (
                "Por favor escribe tu nombre completo (nombre y apellido) 😊\n"
                "Ejemplo: *Juan García*"
            )
        conversaciones[telefono] = {**estado, "paso": "telefono", "nombre": msg_limpio}
        return f"Gracias {msg_limpio.split()[0]} 😊\n¿A qué número de teléfono podemos contactarte?\nEj: 461 123 4567"

    elif paso == "telefono":
        msg_limpio = msg.strip().replace(" ", "").replace("-", "")
        # Validar teléfono — mínimo 10 dígitos
        digitos = ''.join(c for c in msg_limpio if c.isdigit())
        if len(digitos) < 10:
            return (
                "Por favor escribe un número de teléfono válido de 10 dígitos 📞\n"
                "Ejemplo: *461 123 4567*"
            )
        conversaciones[telefono] = {**estado, "paso": "correo", "telefono_contacto": msg_limpio}
        return "¿Cuál es tu correo electrónico?\nLo usaremos para confirmarte tu solicitud.\n\n_Si no tienes correo escribe: *sin correo*_"

    elif paso == "correo":
        msg_limpio    = msg.strip().lower()
        sin_correo    = msg_limpio in {"sin correo", "no tengo", "no tengo correo", "no", "ninguno", "n/a", "na"}
        tiene_formato = "@" in msg_limpio and "." in msg_limpio.split("@")[-1] if not sin_correo else True

        if not sin_correo and not tiene_formato:
            return (
                "Por favor escribe un correo válido 📧\n"
                "Ejemplo: *juan@gmail.com*\n\n"
                "_Si no tienes correo escribe: *sin correo*_"
            )

        correo_final = "" if sin_correo else msg_limpio
        tramite      = estado.get("tramite", "")

        # Compraventa — preguntar parte antes de crear ticket
        if tramite == "Compraventa de inmueble":
            conversaciones[telefono] = {
                **estado,
                "paso":    "compraventa_parte",
                "correo":  correo_final,
            }
            return (
                "Una última pregunta 😊\n\n"
                "¿Eres el *COMPRADOR* o el *VENDEDOR* del inmueble?\n\n"
                "1️⃣ Comprador\n"
                "2️⃣ Vendedor"
            )

        # Resto de trámites — crear ticket directo
        datos           = {**estado, "correo": correo_final}
        conversaciones[telefono] = {"paso": "fin"}
        nombre_completo = datos.get("nombre", "").strip()

        try:
            await _crear_ticket_desde_bot(
                tramite_nombre=tramite,
                nombre=nombre_completo,
                telefono=datos.get("telefono_contacto", ""),
                correo=correo_final,
                canal="whatsapp",
                wa_from=telefono,
            )
        except Exception as e:
            print(f">>> Error creando ticket: {e}")

        checklist = CHECKLISTS.get(tramite, "")
        confirmacion = (
            f"Tu solicitud fue recibida ✅\n\n"
            f"📋 Trámite: {tramite}\n"
            f"👤 Nombre: {nombre_completo}\n"
            f"📞 Teléfono: {datos.get('telefono_contacto', '')}\n"
            f"📧 Correo: {correo_final if correo_final else 'Sin correo'}\n\n"
            f"Te compartimos el checklist de la documentación requerida, "
            f"un asesor te contactará para continuar.\n\n"
            f"*Notaría Pública No. 3 — Celaya, Gto.*"
        )
        if checklist:
            return confirmacion + f"\n\n{checklist}"
        return confirmacion

    # ── FLUJO OPCIÓN 6 ──
    elif paso == "descripcion_otro":
        conversaciones[telefono] = {**estado, "paso": "nombre_otro", "descripcion": msg}
        return (
            "Entendido, gracias por compartirlo. Un asesor especializado te contactará "
            "para orientarte sobre el proceso y los requisitos exactos.\n\n"
            "Para registrar tu solicitud, ¿cuál es tu nombre completo?"
        )

    elif paso == "nombre_otro":
        msg_limpio = msg.strip()
        if len(msg_limpio) < 3 or msg_limpio.isdigit():
            return (
                "Por favor escribe tu nombre completo 😊\n"
                "Ejemplo: *Juan García López*"
            )
        conversaciones[telefono] = {**estado, "paso": "telefono_otro", "nombre": msg_limpio}
        return f"Gracias {msg_limpio.split()[0]} 😊\n¿A qué teléfono podemos contactarte? Incluye LADA\nEj: 461 123 4567"

    elif paso == "telefono_otro":
        digitos = ''.join(c for c in msg if c.isdigit())
        if len(digitos) < 10:
            return (
                "Por favor escribe un número de teléfono válido de 10 dígitos 📞\n"
                "Ejemplo: *461 123 4567*"
            )
        conversaciones[telefono] = {**estado, "paso": "correo_otro", "telefono_contacto": msg.strip()}
        return "¿Cuál es tu correo electrónico?\n_(para enviarte la confirmación)_\n\n_Si no tienes correo escribe: *sin correo*_"

    elif paso == "correo_otro":
        msg_limpio    = msg.strip().lower()
        sin_correo    = msg_limpio in {"sin correo", "no tengo", "no tengo correo", "no", "ninguno", "n/a", "na"}
        tiene_formato = "@" in msg_limpio and "." in msg_limpio.split("@")[-1] if not sin_correo else True

        if not sin_correo and not tiene_formato:
            return (
                "Por favor escribe un correo válido 📧\n"
                "Ejemplo: *juan@gmail.com*\n\n"
                "_Si no tienes correo escribe: *sin correo*_"
            )

        correo_final    = "" if sin_correo else msg_limpio
        datos           = {**estado, "correo": correo_final}
        conversaciones[telefono] = {"paso": "fin"}
        nombre_completo = datos.get("nombre", "").strip()

        try:
            await _crear_ticket_desde_bot(
                tramite_nombre="asesoría",
                nombre=nombre_completo,
                telefono=datos.get("telefono_contacto", ""),
                correo=correo_final,
                canal="whatsapp",
                descripcion=datos.get("descripcion", ""),
                wa_from=telefono,
            )
        except Exception as e:
            print(f">>> Error creando ticket asesoría: {e}")

        return (
            f"Tu solicitud fue registrada ✅\n\n"
            f"📋 Trámite: Por definir con asesor\n"
            f"📝 Descripción: {datos.get('descripcion', '')}\n"
            f"👤 Nombre: {nombre_completo}\n"
            f"📞 Teléfono: {datos.get('telefono_contacto', '')}\n"
            f"📧 Correo: {correo_final if correo_final else 'Sin correo'}\n\n"
            f"Un asesor especializado te contactará a la brevedad.\n\n"
            f"*Notaría Pública No. 3 — Celaya, Gto.*"
        )

    # ── FLUJO CANCELACIÓN DE HIPOTECA ──
    elif paso == "cancelacion_nombre":
        msg_limpio = msg.strip()
        if len(msg_limpio) < 3 or msg_limpio.isdigit():
            return (
                "Por favor escribe tu nombre completo (nombre y apellido) 😊\n"
                "Ejemplo: *Juan García López*"
            )
        conversaciones[telefono] = {**estado, "paso": "cancelacion_telefono", "nombre": msg_limpio}
        return f"Gracias {msg_limpio.split()[0]} 😊\n¿A qué teléfono podemos contactarte? Incluye LADA\nEj: 461 123 4567"

    elif paso == "cancelacion_telefono":
        digitos = ''.join(c for c in msg if c.isdigit())
        if len(digitos) < 10:
            return (
                "Por favor escribe un número de teléfono válido de 10 dígitos 📞\n"
                "Ejemplo: *461 123 4567*"
            )
        conversaciones[telefono] = {**estado, "paso": "cancelacion_correo", "telefono_contacto": msg.strip()}
        return "¿Cuál es tu correo electrónico?\nLo usaremos para confirmarte tu solicitud.\n\n_Si no tienes correo escribe: *sin correo*_"

    elif paso == "cancelacion_correo":
        msg_limpio    = msg.strip().lower()
        sin_correo    = msg_limpio in {"sin correo", "no tengo", "no tengo correo", "no", "ninguno", "n/a", "na"}
        tiene_formato = "@" in msg_limpio and "." in msg_limpio.split("@")[-1] if not sin_correo else True

        if not sin_correo and not tiene_formato:
            return (
                "Por favor escribe un correo válido 📧\n"
                "Ejemplo: *juan@gmail.com*\n\n"
                "_Si no tienes correo escribe: *sin correo*_"
            )

        correo_final    = "" if sin_correo else msg_limpio
        datos           = {**estado, "correo": correo_final}
        nombre_completo = datos.get("nombre", "").strip()

        ticket_data = None
        try:
            ticket_data = await _crear_ticket_desde_bot(
                tramite_nombre="Cancelación de hipoteca",
                nombre=nombre_completo,
                telefono=datos.get("telefono_contacto", ""),
                correo=correo_final,
                canal="whatsapp",
                wa_from=telefono,
            )
        except Exception as e:
            print(f">>> Error creando ticket cancelación: {e}")

        numero_ticket = ticket_data["numero"] if ticket_data else "N3-2026-XXXX"
        ticket_id     = ticket_data["id"]     if ticket_data else None

        conversaciones[telefono] = {
            **datos,
            "paso":            "cancelacion_p1",
            "numero":          numero_ticket,
            "ticket_id":       ticket_id,
            "nombre_completo": nombre_completo,
        }

        return (
            f"✅ *¡Tu solicitud fue registrada exitosamente!*\n\n"
            f"📋 *Trámite:* Cancelación de hipoteca\n"
            f"🎫 *Número de solicitud:* {numero_ticket}\n"
            f"👤 *Nombre:* {nombre_completo}\n\n"
            f"Para asignarte al equipo correcto y agilizar tu proceso, "
            f"necesitamos hacerte *4 preguntas rápidas*.\n\n"
            f"Por favor responde solo *SÍ* o *NO* a cada una. 👇\n\n"
            f"*Pregunta 1 de 4* 🏦\n\n"
            f"¿Ya tienes la *carta instrucción de cancelación* emitida por tu banco "
            f"o institución financiera (INFONAVIT, FOVISSSTE, etc.)?\n\n"
            f"Responde *SÍ* o *NO*"
        )

    elif paso == "cancelacion_p1":
        if not es_valido_sino(msg):
            return TEXTO_NO_ENTENDI
        p1 = "SÍ" if es_si(msg) else "NO"
        conversaciones[telefono] = {**estado, "p1": p1}
        if es_si(msg):
            conversaciones[telefono]["paso"] = "cancelacion_p2"
            return (
                "*Pregunta 2 de 4* 💳\n\n"
                "¿Tu crédito ya fue *liquidado totalmente* ante tu institución financiera?\n\n"
                "Responde *SÍ* o *NO*"
            )
        else:
            return await _cancelacion_fin_no(telefono, {**estado, "p1": p1}, "p1")

    elif paso == "cancelacion_p2":
        if not es_valido_sino(msg):
            return TEXTO_NO_ENTENDI
        p2 = "SÍ" if es_si(msg) else "NO"
        conversaciones[telefono] = {**estado, "p2": p2}
        if es_si(msg):
            conversaciones[telefono]["paso"] = "cancelacion_p3"
            return (
                "*Pregunta 3 de 4* 📄\n\n"
                "¿Tu escritura fue otorgada en la *Notaría Pública No. 3 de Celaya*?\n\n"
                "Responde *SÍ* o *NO*"
            )
        else:
            return await _cancelacion_fin_no(telefono, {**estado, "p2": p2}, "p2")

    elif paso == "cancelacion_p3":
        if not es_valido_sino(msg):
            return TEXTO_NO_ENTENDI
        p3 = "SÍ" if es_si(msg) else "NO"
        conversaciones[telefono] = {**estado, "p3": p3}
        if es_si(msg):
            conversaciones[telefono]["paso"] = "cancelacion_p4"
            return (
                "*Pregunta 4 de 4* 👤\n\n"
                "¿El titular del crédito se encuentra *con vida*?\n\n"
                "Responde *SÍ* o *NO*"
            )
        else:
            return await _cancelacion_otra_notaria(telefono, {**estado, "p3": p3})

    elif paso == "cancelacion_p4":
        if not es_valido_sino(msg):
            return TEXTO_NO_ENTENDI
        p4 = "SÍ" if es_si(msg) else "NO"
        datos_finales = {**estado, "p4": p4}
        conversaciones[telefono] = {**datos_finales, "paso": "fin"}
        if es_si(msg):
            return await _cancelacion_fin_si(telefono, datos_finales)
        else:
            return await _cancelacion_fin_titular_fallecido(telefono, datos_finales)

    elif paso == "compraventa_parte":
        if msg.strip() == "1":
            rol_cliente = "comprador"
            parte_label = "Comprador"
        elif msg.strip() == "2":
            rol_cliente = "Vendedor"
            parte_label = "Vendedor"
        else:
            return (
                "Por favor responde *1* para Comprador o *2* para Vendedor 😊\n\n"
                "1️⃣ Comprador\n"
                "2️⃣ Vendedor"
            )

        datos           = {**estado, "parte": rol_cliente}
        conversaciones[telefono] = {"paso": "fin"}
        nombre_completo = datos.get("nombre", "").strip()
        correo_final    = datos.get("correo", "")

        try:
            await _crear_ticket_desde_bot(
                tramite_nombre="Compraventa de inmueble",
                nombre=nombre_completo,
                telefono=datos.get("telefono_contacto", ""),
                correo=correo_final,
                canal="whatsapp",
                wa_from=telefono,
                rol_override=rol_cliente,
            )
        except Exception as e:
            print(f">>> Error creando ticket compraventa: {e}")

        checklist = CHECKLISTS.get("Compraventa de inmueble", "")
        confirmacion = (
            f"Tu solicitud fue recibida ✅\n\n"
            f"📋 Trámite: Compraventa de inmueble\n"
            f"👤 Nombre: {nombre_completo} _{parte_label}_\n"
            f"📞 Teléfono: {datos.get('telefono_contacto', '')}\n"
            f"📧 Correo: {correo_final if correo_final else 'Sin correo'}\n\n"
            f"Te compartimos el checklist de documentación requerida, "
            f"un asesor te contactará para continuar.\n\n"
            f"*Notaría Pública No. 3 — Celaya, Gto.*"
        )
        if checklist:
            return confirmacion + f"\n\n{checklist}"
        return confirmacion
    
    # Fallback
    set_estado(db, telefono, {"paso": "menu"})
    return MENU_TEXTO


# ─────────────────────────────────────────────
# HELPERS — Cancelación de hipoteca
# ─────────────────────────────────────────────

async def _guardar_respuestas_cancelacion(ticket_id: str, estado: dict):
    if not ticket_id:
        return
    db = get_db()
    preguntas = [
        ("¿Ya tienes la carta instrucción de cancelación?",    estado.get("p1")),
        ("¿Tu crédito ya fue liquidado totalmente?",           estado.get("p2")),
        ("¿Tu escritura fue otorgada en la Notaría No. 3?",    estado.get("p3")),
        ("¿El titular del crédito se encuentra con vida?",     estado.get("p4")),
    ]
    for i, (pregunta, respuesta) in enumerate(preguntas):
        if respuesta:
            try:
                db.table("ticket_preguntas").insert({
                    "ticket_id": ticket_id,
                    "pregunta":  pregunta,
                    "respuesta": respuesta,
                    "orden":     i,
                }).execute()
            except Exception as e:
                print(f">>> Error guardando pregunta {i}: {e}")


async def _cancelacion_fin_si(telefono: str, estado: dict) -> str:
    ticket_id     = estado.get("ticket_id")
    numero_ticket = estado.get("numero", "N3-2026-XXXX")
    nombre        = estado.get("nombre_completo", "")

    await _guardar_respuestas_cancelacion(ticket_id, estado)

    try:
        from services.email_service import send_nuevo_ticket
        db = get_db()
        recepcion = db.table("areas").select("id").eq("nombre", "Recepción").single().execute()
        if recepcion.data:
            lead = db.table("usuarios_sistema").select("nombre, email").eq(
                "area_id", recepcion.data["id"]
            ).eq("rol", "area_lead").single().execute()
            if lead.data:
                await send_nuevo_ticket(
                    destinatario_email="armando@mark-rev.net",
                    destinatario_nombre=lead.data["nombre"],
                    ticket_numero=numero_ticket,
                    tramite_nombre="Cancelación de hipoteca — ✅ LISTA PARA ATENDER (todas las respuestas SÍ)",
                    area_nombre="Recepción",
                    cliente_nombre=nombre,
                    canal="whatsapp",
                    ticket_id=ticket_id or "",
                )
    except Exception as e:
        print(f">>> Error enviando email cancelación: {e}")

    checklist = CHECKLISTS.get("Cancelación de hipoteca", "")
    conversaciones[telefono] = {"paso": "fin"}
    return (
        f"✅ *¡Perfecto, tienes todo listo!*\n\n"
        f"Tus respuestas indican que tu trámite de cancelación de hipoteca "
        f"puede avanzar sin problema. 🎉\n\n"
        f"📋 *Solicitud:* {numero_ticket}\n"
        f"📌 *Estado:* Asignada al equipo de cancelaciones\n\n"
        f"Un asesor de la notaría se pondrá en contacto contigo a la brevedad "
        f"para confirmar tu cita y los documentos que debes traer el día de la firma.\n\n"
        f"Si tienes una duda urgente puedes llamarnos al *461 613 1144* "
        f"en horario de Lunes a Viernes de 9am a 6pm.\n\n"
        f"_Notaría Pública No. 3 · Celaya, Gto. 🏛️_\n\n"
        f"{checklist}"
    )


async def _cancelacion_fin_no(telefono: str, estado: dict, pregunta_no: str) -> str:
    ticket_id     = estado.get("ticket_id")
    numero_ticket = estado.get("numero", "N3-2026-XXXX")

    await _guardar_respuestas_cancelacion(ticket_id, estado)

    if ticket_id:
        try:
            db = get_db()
            db.table("ticket_eventos").insert({
                "ticket_id":   ticket_id,
                "tipo":        "nota",
                "descripcion": f"Cliente respondió NO en pregunta {pregunta_no} — requiere asesoría previa",
            }).execute()
        except Exception as e:
            print(f">>> Error guardando evento: {e}")

    conversaciones[telefono] = {"paso": "fin"}
    return (
        f"Entendido, gracias por tu respuesta. 😊\n\n"
        f"Para este tipo de caso un *asesor especializado* de la notaría "
        f"se pondrá en contacto contigo a la brevedad para orientarte sobre "
        f"los pasos previos que necesitas completar antes de iniciar el trámite.\n\n"
        f"🎫 *Tu solicitud:* {numero_ticket}\n"
        f"📌 *Estado:* En espera de asesoría\n\n"
        f"Si tienes una duda urgente puedes llamarnos al *461 613 1144* "
        f"en horario de Lunes a Viernes de 9am a 6pm.\n\n"
        f"_Notaría Pública No. 3 · Celaya, Gto. 🏛️_"
    )


async def _cancelacion_otra_notaria(telefono: str, estado: dict) -> str:
    ticket_id     = estado.get("ticket_id")
    numero_ticket = estado.get("numero", "N3-2026-XXXX")

    await _guardar_respuestas_cancelacion(ticket_id, estado)

    if ticket_id:
        try:
            db = get_db()
            db.table("ticket_eventos").insert({
                "ticket_id":   ticket_id,
                "tipo":        "nota",
                "descripcion": "Escritura otorgada en otra notaría — requiere copia de escritura original como documento adicional",
            }).execute()
        except Exception as e:
            print(f">>> Error guardando evento: {e}")

    conversaciones[telefono] = {"paso": "fin"}
    return (
        f"¡No hay problema! 😊 La Notaría No. 3 puede realizar tu cancelación "
        f"aunque tu escritura haya sido otorgada en otra notaría.\n\n"
        f"Solo necesitarás traer una *copia de tu escritura original* como documento adicional.\n\n"
        f"Un asesor se pondrá en contacto contigo para explicarte exactamente "
        f"qué necesitas y coordinar tu cita.\n\n"
        f"🎫 *Tu solicitud:* {numero_ticket}\n\n"
        f"_Notaría Pública No. 3 · Celaya, Gto. 🏛️_\n"
        f"_461 613 1144 · Lun-Vie 9am–6pm_"
    )


async def _cancelacion_fin_titular_fallecido(telefono: str, estado: dict) -> str:
    ticket_id     = estado.get("ticket_id")
    numero_ticket = estado.get("numero", "N3-2026-XXXX")

    await _guardar_respuestas_cancelacion(ticket_id, estado)

    if ticket_id:
        try:
            db = get_db()
            db.table("ticket_eventos").insert({
                "ticket_id":   ticket_id,
                "tipo":        "nota",
                "descripcion": "Titular del crédito fallecido — el trámite cambia de naturaleza, requiere asesoría especializada",
            }).execute()
        except Exception as e:
            print(f">>> Error guardando evento: {e}")

    conversaciones[telefono] = {"paso": "fin"}
    return (
        f"Entendido. Lamentamos tu situación. 🙏\n\n"
        f"Para casos donde el titular del crédito ha fallecido el proceso tiene "
        f"características especiales. Un *asesor de la notaría* se pondrá en contacto "
        f"contigo para explicarte con detalle los documentos y pasos a seguir.\n\n"
        f"🎫 *Tu solicitud:* {numero_ticket}\n\n"
        f"_Notaría Pública No. 3 · Celaya, Gto. 🏛️_\n"
        f"_461 613 1144 · Lun-Vie 9am–6pm_"
    )


# ─────────────────────────────────────────────
# HELPER — Crear ticket desde bot
# ─────────────────────────────────────────────

async def _crear_ticket_desde_bot(
    tramite_nombre: str,
    nombre: str,
    telefono: str,
    correo: str,
    canal: str = "whatsapp",
    descripcion: str = "",
    wa_from: str = "",
    rol_override: str = None,
) -> dict:
    from routers.tickets import crear_ticket, TicketCreate, ParteCreate
    db = get_db()

    tel = telefono.replace(" ", "").replace("-", "")
    if not tel.startswith("+"):
        tel = f"+521{tel}" if not tel.startswith("52") else f"+{tel}"

    recepcion = db.table("areas").select("id").eq("nombre", "Recepción").single().execute()
    area_id_recepcion = recepcion.data["id"] if recepcion.data else None

    slug = TRAMITE_SLUGS.get(tramite_nombre)
    if slug:
        tramite_result = db.table("tramites_config").select(
            "id, requiere_partes"
        ).eq("slug", slug).limit(1).execute()
    else:
        tramite_result = db.table("tramites_config").select(
            "id, requiere_partes"
        ).ilike("nombre", f"%{tramite_nombre}%").limit(1).execute()

    if tramite_result.data:
        tramite_id      = tramite_result.data[0]["id"]
        requiere_partes = tramite_result.data[0].get("requiere_partes") or []
    else:
        tramite_result2 = db.table("tramites_config").select(
            "id, requiere_partes"
        ).eq("slug", "asesoria-por-asignar").single().execute()
        tramite_id      = tramite_result2.data["id"] if tramite_result2.data else None
        requiere_partes = tramite_result2.data.get("requiere_partes") or [] if tramite_result2.data else []

    if not tramite_id or not area_id_recepcion:
        print(f">>> No se encontró trámite ni área para: {tramite_nombre}")
        return {}

    # Obtener el rol de la primera parte del trámite
    rol_cliente = rol_override  # usar override si existe
    if not rol_cliente:
        if requiere_partes and len(requiere_partes) > 0:
            rol_cliente = requiere_partes[0].get("rol", "solicitante")
        else:
            rol_cliente = "solicitante"

    print(f">>> Usando rol: {rol_cliente} para trámite: {tramite_nombre}")

    ticket_payload = TicketCreate(
        tramite_id=tramite_id,
        canal=canal,
        area_id=area_id_recepcion,
        areas_adicionales=[],
        partes=[ParteCreate(
            rol=rol_cliente,
            nombre_completo=nombre,
            telefono=tel,
            email=correo,
            orden=0,
        )]
    )

    ticket = await crear_ticket(ticket_payload)
    print(f">>> Ticket creado: {ticket['numero']}")

    if descripcion:
        db.table("ticket_eventos").insert({
            "ticket_id":   ticket["id"],
            "tipo":        "nota",
            "descripcion": f"Descripción del cliente vía WA: {descripcion}",
        }).execute()

    numero_wa = wa_from or tel
    if numero_wa:
        try:
            conv_result = db.table("conversaciones_wa").select("id").eq(
                "telefono", numero_wa
            ).eq("activa", True).limit(1).execute()
            if conv_result.data:
                db.table("conversaciones_wa").update({
                    "ticket_id": ticket["id"]
                }).eq("id", conv_result.data[0]["id"]).execute()
                print(f">>> Conversación vinculada al ticket {ticket['numero']}")
        except Exception as e:
            print(f">>> Error vinculando conversación: {e}")

    return ticket