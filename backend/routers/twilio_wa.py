from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from fastapi.responses import Response
from services.twilio_service import send_wa_recordatorio
from services.supabase_client import get_db
from typing import Optional

router = APIRouter()

# Estado de conversaciones en memoria
conversaciones = {}

class RecordatorioRequest(BaseModel):
    ticket_id:             str
    mensaje_personalizado: Optional[str] = None

@router.post("/recordatorio")
async def enviar_recordatorio(payload: RecordatorioRequest):
    db = get_db()

    ticket = db.table("tickets").select(
        "numero, tramites_config(nombre)"
    ).eq("id", payload.ticket_id).single().execute()

    if not ticket.data:
        raise HTTPException(404, "Ticket no encontrado")

    partes = db.table("partes").select(
        "nombre_completo, telefono"
    ).eq("ticket_id", payload.ticket_id).not_.is_("telefono", "null").order("orden").limit(1).execute()

    if not partes.data or not partes.data[0].get("telefono"):
        raise HTTPException(400, "No hay número de teléfono en este ticket")

    parte = partes.data[0]

    await send_wa_recordatorio(
        telefono=parte["telefono"],
        nombre=parte["nombre_completo"] or "Cliente",
        numero_ticket=ticket.data["numero"],
        mensaje_extra=payload.mensaje_personalizado,
    )

    db.table("ticket_eventos").insert({
        "ticket_id":   payload.ticket_id,
        "tipo":        "wa_enviado",
        "descripcion": f"Recordatorio WA enviado a {parte['telefono']}",
    }).execute()

    return {"status": "enviado", "telefono": parte["telefono"]}

@router.post("/webhook")
async def webhook_whatsapp(request: Request):
    form = await request.form()
    from_number = form.get("From", "").replace("whatsapp:", "")
    body = form.get("Body", "").strip()
    
    print(f">>> WA recibido de {from_number}: {body}")
    
    estado = conversaciones.get(from_number, {"paso": "inicio"})
    xml = await procesar_mensaje(from_number, body, estado)
    
    # Extraer el texto del XML
    import re
    match = re.search(r'<Message>(.*?)</Message>', xml, re.DOTALL)
    if match:
        texto = match.group(1).strip()
        # Enviar via API directamente
        from services.twilio_service import _get_client
        client = _get_client()
        if client:
            try:
                client.messages.create(
                    from_=f"whatsapp:+14155238886",
                    to=f"whatsapp:{from_number}",
                    body=texto
                )
                print(f">>> WA enviado a {from_number}")
            except Exception as e:
                print(f">>> Error enviando WA: {e}")
    
    return Response(content="<?xml version='1.0'?><Response/>", media_type="application/xml")

async def procesar_mensaje(telefono: str, mensaje: str, estado: dict) -> str:
    paso = estado.get("paso", "inicio")
    
    if paso == "inicio" or mensaje.lower() in ["hola", "hi", "buenas", "buenos días", "inicio"]:
        conversaciones[telefono] = {"paso": "menu"}
        texto = (
            "Bienvenido a *Notaría Pública No. 3* de Celaya 🏛️\n"
            "Soy tu asistente virtual.\n\n"
            "¿En qué podemos ayudarte?\n\n"
            "1️⃣ Cancelación de hipoteca\n"
            "2️⃣ Compraventa de inmueble\n"
            "3️⃣ Testamento\n"
            "4️⃣ Poder notarial\n"
            "5️⃣ Copias certificadas\n"
            "6️⃣ Otro trámite\n"
            "0️⃣ Hablar con un asesor"
        )
    elif paso == "menu":
        opciones = {
            "1": "Cancelación de hipoteca",
            "2": "Compraventa de inmueble", 
            "3": "Testamento",
            "4": "Poder notarial",
            "5": "Copias certificadas",
            "6": "Otro trámite",
            "0": "asesor",
        }
        if mensaje in opciones:
            if mensaje == "0":
                conversaciones[telefono] = {"paso": "fin"}
                texto = (
                    "Un asesor te atenderá directamente 👤\n"
                    "Horario: Lun-Vie 9am-6pm\n"
                    "📞 461 613 1144"
                )
            else:
                tramite = opciones[mensaje]
                conversaciones[telefono] = {"paso": "nombre", "tramite": tramite}
                texto = f"Perfecto, para iniciar tu solicitud de *{tramite}* necesitamos algunos datos.\n\n¿Cuál es tu nombre?"
        else:
            texto = "Por favor escribe el número de la opción que deseas (0-6)"
    
    elif paso == "nombre":
        conversaciones[telefono] = {**estado, "paso": "apellido", "nombre": mensaje}
        texto = f"Gracias {mensaje} 😊\n¿Cuál es tu apellido?"
    
    elif paso == "apellido":
        conversaciones[telefono] = {**estado, "paso": "telefono_confirm", "apellido": mensaje}
        texto = "¿A qué número de teléfono podemos contactarte?\nEj: 461 123 4567"
    
    elif paso == "telefono_confirm":
        conversaciones[telefono] = {**estado, "paso": "correo", "telefono_contacto": mensaje}
        texto = "¿Cuál es tu correo electrónico?\nLo usaremos para enviarte la confirmación."
    
    elif paso == "correo":
        conversaciones[telefono] = {**estado, "paso": "confirmacion", "correo": mensaje}
        datos = conversaciones[telefono]
        texto = (
            f"✅ *Tu solicitud fue recibida*\n\n"
            f"📋 Trámite: {datos.get('tramite')}\n"
            f"👤 Nombre: {datos.get('nombre')} {datos.get('apellido')}\n"
            f"📞 Teléfono: {datos.get('telefono_contacto')}\n"
            f"📧 Correo: {mensaje}\n\n"
            f"Un asesor especializado te contactará en las próximas horas hábiles para orientarte sobre el proceso y los requisitos exactos.\n\n"
            f"*Notaría Pública No. 3 · Celaya, Gto.*"
        )
        # Aquí después creamos el ticket automáticamente
        # Crear ticket automáticamente
        import asyncio
        from routers.tickets import crear_ticket, TicketCreate, ParteCreate

        datos = conversaciones[telefono]
        try:
            # Buscar tramite_id por nombre
            from services.supabase_client import get_db
            db = get_db()
            tramite_result = db.table("tramites_config").select("id").ilike(
                "nombre", f"%{datos.get('tramite')}%"
            ).limit(1).execute()
            
            if tramite_result.data:
                tramite_id = tramite_result.data[0]["id"]
                
                # Buscar area_id del tramite
                area_result = db.table("tramites_config").select(
                    "area_id_default"
                ).eq("id", tramite_id).single().execute()
                area_id = area_result.data["area_id_default"]

                ticket_payload = TicketCreate(
                    tramite_id=tramite_id,
                    canal="whatsapp",
                    area_id=area_id,
                    partes=[ParteCreate(
                        rol="cliente",
                        nombre_completo=f"{datos.get('nombre')} {datos.get('apellido')}",
                        telefono=datos.get('telefono_contacto'),
                        email=datos.get('correo'),
                        orden=0,
                    )]
                )
                ticket = await crear_ticket(ticket_payload)
                print(f">>> Ticket creado automáticamente: {ticket['numero']}")
        except Exception as e:
            print(f">>> Error creando ticket: {e}")

        conversaciones[telefono] = {"paso": "fin"}
    
    elif paso == "fin":
        conversaciones[telefono] = {"paso": "menu"}
        texto = (
            "¿En qué más podemos ayudarte?\n\n"
            "1️⃣ Cancelación de hipoteca\n"
            "2️⃣ Compraventa de inmueble\n"
            "3️⃣ Testamento\n"
            "4️⃣ Poder notarial\n"
            "5️⃣ Copias certificadas\n"
            "6️⃣ Otro trámite\n"
            "0️⃣ Hablar con un asesor"
        )
    else:
        conversaciones[telefono] = {"paso": "inicio"}
        texto = "Hola 👋 Escribe *hola* para comenzar."
    
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Message>{texto}</Message>
</Response>"""