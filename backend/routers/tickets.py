from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime, timedelta
from supabase import create_client
import os

def get_db():
    return create_client(
        os.getenv("SUPABASE_URL"),
        os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    )
from services.twilio_service import send_wa_confirmacion

router = APIRouter()

class ParteCreate(BaseModel):
    rol:              str
    nombre_completo:  Optional[str] = None
    curp:             Optional[str] = None
    rfc:              Optional[str] = None
    telefono:         Optional[str] = None
    email:            Optional[str] = None
    es_persona_moral: bool = False
    datos_adicionales: dict = {}
    orden:            int = 0

class TicketCreate(BaseModel):
    tramite_id:        str
    canal:             str
    area_id:           str
    areas_adicionales: List[str] = []
    partes:            List[ParteCreate] = []

def generar_numero():
    return f"N3-{datetime.now().year}-{str(int(datetime.now().timestamp() * 1000))[-6:]}"

@router.post("/")
async def crear_ticket(payload: TicketCreate):
    db = get_db()

    # Obtener SLA del trámite
    tramite = db.table("tramites_config").select(
        "sla_dias_total, nombre"
    ).eq("id", payload.tramite_id).single().execute()

    if not tramite.data:
        raise HTTPException(status_code=404, detail="Trámite no encontrado")

    sla_vence = datetime.utcnow() + timedelta(days=tramite.data["sla_dias_total"])

    # Crear ticket
    ticket_result = db.table("tickets").insert({
        "numero":            generar_numero(),
        "tramite_id":        payload.tramite_id,
        "estado":            "nuevo",
        "canal":             payload.canal,
        "area_id":           payload.area_id,
        "areas_adicionales": payload.areas_adicionales,
        "sla_vence_at":      sla_vence.isoformat(),
    }).execute()

    if not ticket_result.data:
        raise HTTPException(status_code=500, detail="Error al crear el ticket")

    ticket = ticket_result.data[0]
    ticket_id = ticket["id"]

    # Insertar partes
    partes_insertadas = []
    for parte in payload.partes:
        parte_result = db.table("partes").insert({
            "ticket_id":        ticket_id,
            "rol":              parte.rol,
            "nombre_completo":  parte.nombre_completo,
            "curp":             parte.curp,
            "rfc":              parte.rfc,
            "telefono":         parte.telefono,
            "email":            parte.email,
            "es_persona_moral": parte.es_persona_moral,
            "datos_adicionales": parte.datos_adicionales,
            "orden":            parte.orden,
        }).execute()
        if parte_result.data:
            partes_insertadas.append(parte_result.data[0])

    # Insertar checklist de documentos
    doc_tipos = db.table("doc_tipos_config").select("id").eq(
        "tramite_id", payload.tramite_id
    ).eq("activo", True).execute()

    for doc in (doc_tipos.data or []):
        db.table("documentos").insert({
            "ticket_id":   ticket_id,
            "doc_tipo_id": doc["id"],
            "estado":      "pendiente",
        }).execute()

    # Registrar evento
    db.table("ticket_eventos").insert({
        "ticket_id":   ticket_id,
        "tipo":        "estado_cambio",
        "descripcion": f"Ticket creado — canal: {payload.canal}",
    }).execute()

    # Enviar WA de confirmación
    primer_telefono = next((p.telefono for p in payload.partes if p.telefono), None)
    primer_nombre   = next((p.nombre_completo for p in payload.partes if p.nombre_completo), "Cliente")

    if primer_telefono:
        try:
            # Formatear número mexicano correctamente
            tel = primer_telefono.replace(" ", "").replace("-", "")
            if not tel.startswith("+"):
                if tel.startswith("52"):
                    tel = f"+{tel}"
                elif tel.startswith("1"):
                    tel = f"+52{tel}"
                else:
                    tel = f"+521{tel}"

            print(f">>> Intentando enviar WA a: {tel}")
            print(f">>> Desde: {os.getenv('TWILIO_WHATSAPP_FROM')}")

            resultado = await send_wa_confirmacion(
            telefono=tel,
            nombre=primer_nombre,
            tramite=tramite.data["nombre"],
            numero_ticket=ticket["numero"],
            )
            print(f">>> Resultado WA: {resultado}")

            db.table("ticket_eventos").insert({
                "ticket_id":   ticket_id,
                "tipo":        "wa_enviado",
                "descripcion": f"WA de confirmación enviado a {tel}",
            }).execute()
        except Exception as e:
            print(f"WA error: {e}")

    return ticket