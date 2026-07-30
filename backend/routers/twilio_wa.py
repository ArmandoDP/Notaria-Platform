from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
from typing import Optional
from services.supabase_client import get_db
from services.twilio_service  import send_wa_recordatorio
from .wa_state   import get_estado
from .wa_flujos  import procesar_mensaje
import os

router = APIRouter()


class RecordatorioRequest(BaseModel):
    ticket_id:             str
    mensaje_personalizado: Optional[str] = None


@router.post("/webhook")
async def webhook_whatsapp(request: Request):
    form    = await request.form()
    body    = form.get("Body", "").strip()
    profile = form.get("ProfileName", "")

    # Normalizar from_number
    from_number = form.get("From", "").replace("whatsapp:", "")
    if from_number.startswith("+521") and len(from_number) == 14:
        from_number = "+52" + from_number[4:]

    # Normalizar to_number
    to_number = form.get("To", "").replace("whatsapp:", "")
    to_raw    = form.get("To", "")
    print(f">>> To RAW: '{to_raw}' | sin whatsapp: '{to_number}' | len: {len(to_number)}")
    if to_number.startswith("+521") and len(to_number) == 14:
        to_number = "+52" + to_number[4:]

    NUMERO_RECEPCION = "+524613140516"
    print(f">>> WA recibido de {from_number}: {body}")
    print(f">>> To: {to_number} | Es recepción: {to_number == NUMERO_RECEPCION}")

    db = get_db()

    # Detectar área del número To
    area_id  = None
    area_row = db.table("areas").select("id, nombre").eq("numero_twilio", to_number).limit(1).execute()
    if area_row.data:
        area_id = area_row.data[0]["id"]

    # Crear o actualizar conversación
    conv_id = None
    conv_result = db.table("conversaciones_wa").select(
        "id, no_leidos"
    ).eq("telefono", from_number).eq("activa", True).eq("area_id", area_id).limit(1).execute()

    if conv_result.data:
        conv_id = conv_result.data[0]["id"]
        db.table("conversaciones_wa").update({
            "ultimo_mensaje":    body,
            "ultimo_mensaje_at": "now()",
            "no_leidos":         (conv_result.data[0].get("no_leidos") or 0) + 1,
        }).eq("id", conv_id).execute()
    else:
        nueva_conv = db.table("conversaciones_wa").insert({
            "telefono":          from_number,
            "nombre":            profile or from_number,
            "area_id":           area_id,
            "ultimo_mensaje":    body,
            "ultimo_mensaje_at": "now()",
            "no_leidos":         1,
            "activa":            True,
        }).execute()
        if nueva_conv.data:
            conv_id = nueva_conv.data[0]["id"]

    # Guardar mensaje entrante
    if conv_id:
        db.table("mensajes_wa").insert({
            "conversacion_id": conv_id,
            "direccion":       "entrante",
            "contenido":       body,
        }).execute()

    # Solo Recepción tiene bot
    es_recepcion    = to_number == NUMERO_RECEPCION
    texto_respuesta = ""

    # Notificar al área — aplica a TODOS los números incluyendo Recepción
    if area_id and conv_id:
        try:
            usuarios_area = db.table("usuarios_sistema").select("id").eq(
                "area_id", area_id
            ).eq("activo", True).execute().data or []

            area_nombre_r = db.table("areas").select("nombre").eq(
                "id", area_id
            ).single().execute()
            area_nombre = area_nombre_r.data["nombre"] if area_nombre_r.data else "Área"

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

    # Solo Recepción tiene bot
    texto_respuesta = ""
    if es_recepcion:
        estado          = get_estado(from_number)
        texto_respuesta = await procesar_mensaje(from_number, body, estado)
        print(f">>> es_recepcion: {es_recepcion} | texto len: {len(texto_respuesta) if texto_respuesta else 0} | conv_id: {conv_id}")

    # Responder con TwiML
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

    # Guardar mensaje saliente del bot
    print(f">>> Guardando mensaje bot — conv_id: {conv_id}, texto: {texto_respuesta[:50]}")
    if texto_respuesta and conv_id:
        db.table("mensajes_wa").insert({
            "conversacion_id": conv_id,
            "direccion":       "saliente",
            "contenido":       texto_respuesta,
        }).execute()
        db.table("conversaciones_wa").update({
            "ultimo_mensaje":    texto_respuesta[:100],
            "ultimo_mensaje_at": "now()",
        }).eq("id", conv_id).execute()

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

    # Obtener número del área desde la conversación
    numero_from = None
    if conv_id:
        try:
            print(f">>> conv_id recibido: '{conv_id}'")
            conv = db.table("conversaciones_wa").select(
                "area_id, areas(nombre, numero_twilio)"
            ).eq("id", conv_id).single().execute()
            print(f">>> área de la conv: {conv.data}")
            if conv.data and conv.data.get("areas"):
                numero_from = conv.data["areas"].get("numero_twilio")
        except Exception as e:
            print(f">>> Error obteniendo número del área: {e}")

    # Fallback — número de Recepción
    if not numero_from:
        try:
            recepcion = db.table("areas").select("numero_twilio").eq(
                "nombre", "Recepción"
            ).single().execute()
            if recepcion.data:
                numero_from = recepcion.data["numero_twilio"]
        except:
            pass

    if not numero_from:
        numero_from = os.getenv("TWILIO_WHATSAPP_FROM", "+524613140516")

    # Normalizar números
    # Normalizar destino — también necesita +521
    tel_destino = telefono.replace(" ", "").replace("-", "")
    if not tel_destino.startswith("+"):
        tel_destino = f"+521{tel_destino}"
    elif tel_destino.startswith("+52") and not tel_destino.startswith("+521") and len(tel_destino) == 13:
        tel_destino = "+521" + tel_destino[3:]

    print(f">>> tel_destino normalizado: '{tel_destino}'")

    # Twilio necesita +521 para números mexicanos
    numero_from_twilio = numero_from.strip().replace(" ", "")
    if numero_from_twilio.startswith("+52") and not numero_from_twilio.startswith("+521") and len(numero_from_twilio) == 13:
        numero_from_twilio = "+521" + numero_from_twilio[3:]

    print(f">>> Enviando WA desde {numero_from_twilio} a {tel_destino}: {mensaje[:50]}")
    print(f">>> numero_from BD: '{numero_from}' len: {len(numero_from)}")
    print(f">>> numero_from_twilio: '{numero_from_twilio}'")

    from services.twilio_service import _get_client
    client = _get_client()
    if client:
        try:
            print(f">>> from_ que se manda a Twilio: 'whatsapp:{numero_from_twilio}'")
            print(f">>> to que se manda a Twilio: 'whatsapp:{tel_destino}'")
            msg = client.messages.create(
                from_ = f"whatsapp:{numero_from_twilio}",
                to    = f"whatsapp:{tel_destino}",
                body  = mensaje
            )
            print(f">>> OK — SID: {msg.sid}")
        except Exception as e:
            code = getattr(e, 'code', 0)
            if code == 63016:
                print(f">>> Ventana expirada — usando plantilla reactivar")
                content_sid = get_templates().get("reactivar", "")
                if content_sid:
                    try:
                        # Obtener nombre del cliente desde la conversación
                        db       = get_db()
                        conv     = db.table("conversaciones_wa").select("nombre, ticket_id, tickets(numero)").eq("id", conv_id).single().execute()
                        nombre   = conv.data.get("nombre", "Cliente") if conv.data else "Cliente"
                        numero_t = conv.data.get("tickets", {}).get("numero", "") if conv.data and conv.data.get("tickets") else ""

                        msg = client.messages.create(
                            from_             = f"whatsapp:{numero_from_twilio}",
                            to                = f"whatsapp:{tel_destino}",
                            content_sid       = content_sid,
                            content_variables = f'{{"1": "{nombre}", "2": "{numero_t}"}}'
                        )
                        print(f">>> Plantilla reactivar enviada — SID: {msg.sid}")
                    except Exception as e2:
                        print(f">>> Error plantilla reactivar: {e2}")
                        raise HTTPException(500, f"No se pudo enviar: ventana de 24hrs expirada")
                else:
                    raise HTTPException(500, "Ventana de 24hrs expirada y no hay plantilla configurada")
            else:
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

@router.post("/nueva-conversacion")
async def nueva_conversacion(request: Request):
    print(">>> Entrando a nueva-conversacion")
    try:
        data     = await request.json()
        print(f">>> Data recibida: {data}")
        
        telefono = data.get("telefono", "").strip()
        nombre   = data.get("nombre", "").strip()
        print(f">>> telefono: {telefono}, nombre: {nombre}")

        tel = telefono.replace(" ", "").replace("-", "")
        if not tel.startswith("+"):
            tel = f"+521{tel}"
        print(f">>> tel normalizado: {tel}")

        db = get_db()
        print(">>> db obtenido")

        recepcion = db.table("areas").select("id, numero_twilio").eq(
            "nombre", "Recepción"
        ).single().execute()
        print(f">>> recepcion: {recepcion.data}")

        if not recepcion.data:
            raise HTTPException(500, "No se encontró el área de Recepción")

        area_id     = recepcion.data["id"]
        numero_from = recepcion.data["numero_twilio"]
        print(f">>> area_id: {area_id}, numero_from: {numero_from}")

        numero_from_twilio = numero_from.strip().replace(" ", "")
        if numero_from_twilio.startswith("+52") and not numero_from_twilio.startswith("+521") and len(numero_from_twilio) == 13:
            numero_from_twilio = "+521" + numero_from_twilio[3:]
        print(f">>> numero_from_twilio: {numero_from_twilio}")

        from services.twilio_service import _get_client, get_templates
        client = _get_client()
        print(f">>> client: {client}")

        # Para números que NO son Recepción — usar contacto_area
        # Para Recepción — usar bienvenida (tiene el bot)
        NUMERO_RECEPCION = "+524613140516"
        if numero_from.replace("+521", "+52") == NUMERO_RECEPCION or numero_from == NUMERO_RECEPCION:
            template_key = "bienvenida"
            variables    = f'{{"1": "{nombre or "Cliente"}"}}'
        else:
            template_key = "contacto_area"
            area_nombre_display = recepcion.data.get("nombre", "Atención al Cliente") if recepcion.data else "Atención al Cliente"
            # Obtener área real del número
            area_real = db.table("areas").select("nombre").eq("numero_twilio", numero_from.replace("+521", "+52")).single().execute()
            if area_real.data:
                area_nombre_display = area_real.data["nombre"]
            variables = f'{{"1": "{area_nombre_display}"}}'

        content_sid = get_templates().get(template_key, "")
        print(f">>> content_sid: '{content_sid}'")
        if not content_sid:
            raise HTTPException(500, "Plantilla de bienvenida no configurada")

        try:
            msg = client.messages.create(
                from_                = f"whatsapp:{numero_from_twilio}",
                to                   = f"whatsapp:{tel}",
                content_sid          = content_sid,
                content_variables    = f'{{"1": "{nombre or "Cliente"}"}}'
            )
            print(f">>> Nueva conversación iniciada: {msg.sid}")
        except Exception as e:
            print(f">>> Error iniciando conversación: {e}")
            raise HTTPException(500, f"Error enviando mensaje: {str(e)}")

        # Crear conversación en BD
        tel_normalizado = tel.replace("+521", "+52")
        conv_result = db.table("conversaciones_wa").select("id").eq(
            "telefono", tel_normalizado
        ).eq("area_id", area_id).eq("activa", True).limit(1).execute()

        if conv_result.data:
            conv_id = conv_result.data[0]["id"]
        else:
            nueva = db.table("conversaciones_wa").insert({
                "telefono":          tel.replace("+521", "+52"),
                "nombre":            nombre or tel,
                "area_id":           area_id,
                "ultimo_mensaje":    "Bienvenida enviada",
                "ultimo_mensaje_at": "now()",
                "no_leidos":         0,
                "activa":            True,
            }).execute()
            conv_id = nueva.data[0]["id"] if nueva.data else None

        # Guardar mensaje saliente
        if conv_id:
            db.table("mensajes_wa").insert({
                "conversacion_id": conv_id,
                "direccion":       "saliente",
                "contenido":       (
                    f"Bienvenido a la *Notaría Pública No. 3* de Celaya, Guanajuato 🏛️\n"
                    f"Soy *N3 AI*, el asistente de Inteligencia Artificial de la notaría.\n\n"
                    f"¿En qué podemos ayudarte? Escribe el número:\n\n"
                    f"1️⃣ Cancelación de hipoteca\n"
                    f"2️⃣ Compraventa de un inmueble\n"
                    f"3️⃣ Testamento\n"
                    f"4️⃣ Poder notarial\n"
                    f"5️⃣ Copias certificadas o Testimonio\n"
                    f"6️⃣ Otros: Donaciones, Actos de Sociedades, etc.\n\n"
                    f"0️⃣ Hablar con un asesor"
                ),
            }).execute()

        # Regresar conversación con área
        conv = db.table("conversaciones_wa").select(
            "*, areas(nombre, color_hex)"
        ).eq("id", conv_id).single().execute()

        return conv.data
    except HTTPException:
        raise
    except Exception as e:
        print(f">>> Error completo nueva-conversacion: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(500, str(e))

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