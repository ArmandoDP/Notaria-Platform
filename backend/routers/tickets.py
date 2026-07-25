from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime, timedelta
from supabase import create_client
from services.ticket_service import crear_ticket_service
import os
import uuid

def get_db():
    return create_client(
        os.getenv("SUPABASE_URL"),
        os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    )
from services.twilio_service import send_wa_confirmacion

router = APIRouter()

class ParteCreate(BaseModel):
    rol:              str
    nombre_completo:  str = ""
    curp:             str = ""
    rfc:              str = ""
    telefono:         str = ""
    email:            str = ""
    es_persona_moral: bool = False
    es_extranjero:    bool = False   # ← nuevo
    pasaporte:        str = ""       # ← nuevo
    residencia:       str = ""       # ← nuevo
    datos_adicionales: dict = {}
    orden:            int = 0

class TicketCreate(BaseModel):
    tramite_id:        str
    canal:             str
    area_id:           str
    areas_adicionales: List[str] = []
    partes:            List[ParteCreate] = []

def generar_numero():
    db = get_db()
    año = datetime.now().year
    count = db.table("tickets").select(
        "id", count="exact"
    ).like("numero", f"N3-{año}-%").execute()
    siguiente = (count.count or 0) + 1
    return f"N3-{año}-{str(siguiente).zfill(3)}"

@router.post("/")
async def crear_ticket(payload: TicketCreate):
    try:
        partes_list = [p.dict() for p in payload.partes]
        ticket = await crear_ticket_service(
            tramite_id        = payload.tramite_id,
            canal             = payload.canal,
            area_id           = payload.area_id,
            areas_adicionales = payload.areas_adicionales,
            partes            = partes_list,
        )

        # WA de confirmación — solo si no viene de WhatsApp
        if payload.canal != "whatsapp":
            primer_telefono = next((p.telefono for p in payload.partes if p.telefono), None)
            primer_nombre   = next((p.nombre_completo for p in payload.partes if p.nombre_completo), "Cliente")
            if primer_telefono:
                try:
                    db        = get_db()
                    area_data = db.table("areas").select("nombre").eq("id", payload.area_id).single().execute()
                    from services.twilio_service import send_wa_confirmacion
                    await send_wa_confirmacion(
                        telefono      = primer_telefono,
                        nombre        = primer_nombre,
                        tramite       = ticket.get("tramite_nombre", ""),
                        numero_ticket = ticket["numero"],
                        area_nombre   = area_data.data["nombre"] if area_data.data else None,
                    )
                except Exception as e:
                    print(f"WA error: {e}")

        return ticket
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))