from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime, timedelta
from supabase import create_client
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
    db = get_db()

    # Obtener SLA del trámite
    tramite = db.table("tramites_config").select(
        "sla_dias_total, nombre"
    ).eq("id", payload.tramite_id).single().execute()

    if not tramite.data:
        raise HTTPException(status_code=404, detail="Trámite no encontrado")

    sla_vence = datetime.utcnow() + timedelta(days=tramite.data["sla_dias_total"])

    # Canales que nacen como "asignado" (creados desde CRM)
    canales_crm = ["front_desk", "telefono", "mail", "whatsapp_vip"]
    estado_inicial = "asignado" if payload.canal in canales_crm else "nuevo"

    # Crear ticket
    ticket_result = db.table("tickets").insert({
        "numero":            generar_numero(),
        "tramite_id":        payload.tramite_id,
        "estado":            estado_inicial,  # ← aquí
        "canal":             payload.canal,
        "area_id":           payload.area_id,
        "areas_adicionales": payload.areas_adicionales,
        "sla_vence_at":      sla_vence.isoformat(),
    }).execute()

    print(f">>> Canal recibido: {payload.canal}, Estado inicial: {estado_inicial}")
    
    if not ticket_result.data:
        raise HTTPException(status_code=500, detail="Error al crear el ticket")

    ticket = ticket_result.data[0]
    ticket_id = ticket["id"]

    # Obtener todas las partes requeridas por el trámite
    tramite_completo = db.table("tramites_config").select(
        "requiere_partes"
    ).eq("id", payload.tramite_id).single().execute()

    partes_config = tramite_completo.data.get("requiere_partes", []) if tramite_completo.data else []
    
    # Si el trámite no tiene requiere_partes configurado, usar las partes del payload directamente
    if not partes_config and payload.partes:
        partes_config = [{"rol": p.rol} for p in payload.partes]

    # Crear mapa de partes llenadas por el usuario
    partes_payload_map = {p.rol: p for p in payload.partes}

    # Insertar TODAS las partes del trámite — llenadas o vacías
    partes_insertadas = []
    for i, pc in enumerate(partes_config):
        rol = pc.get("rol")
        if not rol or rol in ("empresa", "inmueble", "operacion"):
            continue

        # Si el usuario llenó esta parte, usar sus datos; si no, insertar vacía
        parte = partes_payload_map.get(rol)

        # Fallback — si no coincide el rol, usar la primera parte del payload
        if not parte and partes_payload_map:
            parte = list(partes_payload_map.values())[0]

        parte_result = db.table("partes").insert({
            "ticket_id":         ticket_id,
            "rol":               rol,
            "nombre_completo":   parte.nombre_completo   if parte else "",
            "curp":              parte.curp               if parte else "",
            "rfc":               parte.rfc                if parte else "",
            "telefono":          parte.telefono           if parte else "",
            "email":             parte.email              if parte else "",
            "es_persona_moral":  parte.es_persona_moral  if parte else pc.get("es_pm", False),
            "es_extranjero":     getattr(parte, 'es_extranjero', False) if parte else False,
            "pasaporte":         getattr(parte, 'pasaporte', None) if parte else None,
            "residencia":        getattr(parte, 'residencia', None) if parte else None,
            "datos_adicionales": parte.datos_adicionales if parte else {},
            "orden":             i,
            "upload_token":        str(uuid.uuid4()),
            "upload_token_activo": True,
        }).execute()

        if parte_result.data:
            partes_insertadas.append(parte_result.data[0])

    # Traer docs activos O con activo null (recién creados sin el campo seteado)
    doc_tipos = db.table("doc_tipos_config").select(
        "id, para_rol"
    ).eq("tramite_id", payload.tramite_id).neq("activo", False).execute()

    # Crear mapa rol → parte_id
    rol_a_parte_id: dict = {}
    for parte in partes_insertadas:
        rol_a_parte_id[parte["rol"]] = parte["id"]

    for doc in (doc_tipos.data or []):
        para_rol  = doc.get("para_rol")
        parte_id  = rol_a_parte_id.get(para_rol) if para_rol else None

        db.table("documentos").insert({
            "ticket_id":   ticket_id,
            "doc_tipo_id": doc["id"],
            "estado":      "pendiente",
            "parte_id":    parte_id,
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
                telefono      = tel,
                nombre        = primer_nombre,
                tramite       = tramite.data["nombre"],
                numero_ticket = ticket["numero"],
                area_nombre   = area_data.data["nombre"] if area_data.data else None,
            )
            print(f">>> Resultado WA: {resultado}")

            db.table("ticket_eventos").insert({
                "ticket_id":   ticket_id,
                "tipo":        "wa_enviado",
                "descripcion": f"WA de confirmación enviado a {tel}",
            }).execute()
        except Exception as e:
            print(f"WA error: {e}")
        # Notificar al area_lead del área
    # Notificar a TODO el equipo del área
    try:
        from services.email_service import send_nuevo_ticket

        area_data = db.table("areas").select("nombre").eq("id", payload.area_id).single().execute()
        recepcion = db.table("areas").select("id").eq("nombre", "Recepción").single().execute()

        primer_parte   = next((p for p in payload.partes if p.nombre_completo), None)
        cliente_nombre = primer_parte.nombre_completo if primer_parte else "Cliente"
        area_nombre    = area_data.data["nombre"] if area_data.data else ""

        # Todos los usuarios del área (lead + agentes)
        usuarios_area = db.table("usuarios_sistema").select("id, nombre, email").eq(
            "area_id", payload.area_id
        ).eq("activo", True).execute().data or []

        # Agregar área de Recepción si es diferente
        usuarios_recepcion = []
        if recepcion.data and recepcion.data["id"] != payload.area_id:
            usuarios_recepcion = db.table("usuarios_sistema").select("id, nombre, email").eq(
                "area_id", recepcion.data["id"]
            ).eq("activo", True).execute().data or []

        # Combinar sin duplicados
        ids_vistos = set()
        destinatarios = []
        for u in usuarios_area + usuarios_recepcion:
            if u["id"] not in ids_vistos and u.get("email"):
                ids_vistos.add(u["id"])
                destinatarios.append(u)

        for usuario in destinatarios:
            # Notificación en plataforma — todos
            db.table("notificaciones").insert({
                "usuario_id":  usuario["id"],
                "tipo":        "nuevo_ticket",
                "titulo":      f"Nueva solicitud — {ticket['numero']}",
                "descripcion": f"{tramite.data['nombre']} · {cliente_nombre}",
                "ticket_id":   ticket["id"],
            }).execute()

            # Email — todos (lead + agentes)
            await send_nuevo_ticket(
                destinatario_email=usuario["email"],
                destinatario_nombre=usuario["nombre"],
                ticket_numero=ticket["numero"],
                tramite_nombre=tramite.data["nombre"],
                area_nombre=area_nombre,
                cliente_nombre=cliente_nombre,
                canal=payload.canal,
                ticket_id=ticket["id"],
            )

    except Exception as e:
        print(f">>> Error enviando notificaciones: {e}")

    # Registrar evento
    db.table("ticket_eventos").insert({
        "ticket_id":   ticket_id,
        "tipo":        "estado_cambio",
        "descripcion": f"Ticket creado — canal: {payload.canal}",
    }).execute()

    return ticket