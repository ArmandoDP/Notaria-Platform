from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from services.twilio_service import send_wa_recordatorio
from services.supabase_client import get_db
from typing import Optional

router = APIRouter()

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