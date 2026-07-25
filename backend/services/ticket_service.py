"""
ticket_service.py — Lógica de negocio para crear tickets
Usado por tickets.py y wa_helpers.py sin circular imports
"""
import os
import uuid
from datetime import datetime, timedelta
from supabase import create_client


def get_db():
    return create_client(
        os.getenv("SUPABASE_URL"),
        os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    )


def generar_numero(db):
    año    = datetime.now().year
    count  = db.table("tickets").select("id", count="exact").like("numero", f"N3-{año}-%").execute()
    siguiente = (count.count or 0) + 1
    return f"N3-{año}-{str(siguiente).zfill(3)}"


async def crear_ticket_service(
    tramite_id:        str,
    canal:             str,
    area_id:           str,
    areas_adicionales: list,
    partes:            list,  # lista de dicts con rol, nombre_completo, telefono, email, orden
) -> dict:
    db = get_db()

    # Obtener SLA del trámite
    tramite = db.table("tramites_config").select(
        "sla_dias_total, nombre"
    ).eq("id", tramite_id).single().execute()

    if not tramite.data:
        raise Exception(f"Trámite no encontrado: {tramite_id}")

    sla_vence = datetime.utcnow() + timedelta(days=tramite.data["sla_dias_total"])

    canales_crm   = ["front_desk", "telefono", "mail", "whatsapp_vip"]
    estado_inicial = "asignado" if canal in canales_crm else "nuevo"

    # Crear ticket
    numero = generar_numero(db)
    ticket_result = db.table("tickets").insert({
        "numero":            numero,
        "tramite_id":        tramite_id,
        "estado":            estado_inicial,
        "canal":             canal,
        "area_id":           area_id,
        "areas_adicionales": areas_adicionales,
        "sla_vence_at":      sla_vence.isoformat(),
    }).execute()

    print(f">>> Canal recibido: {canal}, Estado inicial: {estado_inicial}")

    if not ticket_result.data:
        raise Exception("Error al crear ticket")

    ticket    = ticket_result.data[0]
    ticket_id = ticket["id"]

    # Registrar evento de creación
    db.table("ticket_eventos").insert({
        "ticket_id":   ticket_id,
        "tipo":        "creacion",
        "descripcion": f"Ticket creado vía {canal}",
    }).execute()

    # Partes del payload
    partes_payload_map = {p["rol"]: p for p in partes}

    # Obtener partes del trámite
    tramite_completo = db.table("tramites_config").select(
        "requiere_partes"
    ).eq("id", tramite_id).single().execute()

    partes_config = tramite_completo.data.get("requiere_partes", []) if tramite_completo.data else []

    if not partes_config and partes:
        partes_config = [{"rol": p["rol"]} for p in partes]

    # Insertar partes
    for i, parte_cfg in enumerate(partes_config):
        rol   = parte_cfg.get("rol", "")
        parte = partes_payload_map.get(rol)

        upload_token = str(uuid.uuid4())
        db.table("partes").insert({
            "ticket_id":         ticket_id,
            "rol":               rol,
            "nombre_completo":   parte["nombre_completo"] if parte else "",
            "curp":              parte.get("curp", "") if parte else "",
            "rfc":               parte.get("rfc", "") if parte else "",
            "telefono":          parte["telefono"] if parte else "",
            "email":             parte.get("email", "") if parte else "",
            "es_persona_moral":  parte.get("es_persona_moral", False) if parte else False,
            "es_extranjero":     parte.get("es_extranjero", False) if parte else False,
            "datos_adicionales": parte.get("datos_adicionales", {}) if parte else {},
            "orden":             i,
            "upload_token":      upload_token,
            "upload_token_activo": True,
        }).execute()

    # Obtener docs del trámite
    doc_tipos = db.table("doc_tipos_config").select(
        "id, para_rol"
    ).eq("tramite_id", tramite_id).neq("activo", False).execute()

    # Obtener IDs de partes insertadas
    partes_insertadas = db.table("partes").select(
        "id, rol"
    ).eq("ticket_id", ticket_id).execute().data or []
    partes_id_map = {p["rol"]: p["id"] for p in partes_insertadas}

    # Insertar documentos
    for doc in (doc_tipos.data or []):
        para_rol = doc.get("para_rol", "operacion")
        parte_id = partes_id_map.get(para_rol)
        db.table("documentos").insert({
            "ticket_id":   ticket_id,
            "doc_tipo_id": doc["id"],
            "parte_id":    parte_id,
            "estado":      "pendiente",
            "datos_ocr":   {},
        }).execute()

    # Notificar al área
    try:
        usuarios_area = db.table("usuarios_sistema").select(
            "id, nombre, email"
        ).eq("area_id", area_id).eq("activo", True).execute().data or []

        area_data = db.table("areas").select("nombre").eq("id", area_id).single().execute()
        area_nombre = area_data.data["nombre"] if area_data.data else ""

        notifs = [{
            "usuario_id":  u["id"],
            "tipo":        "nuevo_ticket",
            "titulo":      f"📋 Nuevo ticket — {numero}",
            "descripcion": f"{tramite.data['nombre']} · {canal}",
            "ticket_id":   ticket_id,
        } for u in usuarios_area]

        if notifs:
            db.table("notificaciones").insert(notifs).execute()

        # Email al área
        from services.email_service import send_nuevo_ticket
        for u in usuarios_area:
            if u.get("email"):
                try:
                    await send_nuevo_ticket(
                        destinatario_email  = u["email"],
                        destinatario_nombre = u["nombre"],
                        ticket_numero       = numero,
                        tramite_nombre      = tramite.data["nombre"],
                        canal               = canal,
                        area_nombre         = area_nombre,
                        ticket_id           = ticket_id,
                    )
                except Exception as e:
                    print(f">>> Error email: {e}")
    except Exception as e:
        print(f">>> Error notificaciones: {e}")

    return ticket