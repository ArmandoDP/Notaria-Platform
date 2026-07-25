"""
wa_helpers.py — Funciones auxiliares del bot de WhatsApp
Validaciones, normalización de números, creación de tickets
"""
import os
from services.supabase_client import get_db
from routers.wa_constants import TRAMITE_SLUGS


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


def validar_nombre(msg: str) -> bool:
    m = msg.strip()
    return len(m) >= 3 and not m.isdigit()


def validar_telefono(msg: str) -> bool:
    digitos = ''.join(c for c in msg if c.isdigit())
    return len(digitos) >= 10


def validar_correo(msg: str) -> bool:
    m = msg.strip().lower()
    return "@" in m and "." in m.split("@")[-1]


def es_sin_correo(msg: str) -> bool:
    return _normalizar(msg) in {
        "sin correo", "no tengo", "no tengo correo", "no",
        "ninguno", "n a", "na"
    }


def normalizar_telefono(tel: str) -> str:
    tel = tel.replace(" ", "").replace("-", "")
    if not tel.startswith("+"):
        if tel.startswith("52"):
            tel = f"+{tel}"
        elif tel.startswith("1"):
            tel = f"+52{tel}"
        else:
            tel = f"+521{tel}"
    return tel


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

    tel = normalizar_telefono(telefono)

    # Obtener área de Recepción
    recepcion = db.table("areas").select("id").eq("nombre", "Recepción").single().execute()
    area_id_recepcion = recepcion.data["id"] if recepcion.data else None

    # Buscar trámite por slug o nombre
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
        # Fallback — asesoria
        tramite_fb = db.table("tramites_config").select(
            "id, requiere_partes"
        ).ilike("nombre", "%aseso%").limit(1).execute()
        tramite_id      = tramite_fb.data[0]["id"] if tramite_fb.data else None
        requiere_partes = tramite_fb.data[0].get("requiere_partes") or [] if tramite_fb.data else []

    if not tramite_id or not area_id_recepcion:
        print(f">>> No se encontró trámite o área: {tramite_nombre}")
        return {}

    # Determinar rol de la primera parte
    rol_cliente = rol_override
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

    # Guardar descripción si es trámite "otros"
    if descripcion:
        db.table("ticket_eventos").insert({
            "ticket_id":   ticket["id"],
            "tipo":        "nota",
            "descripcion": f"Descripción del cliente vía WA: {descripcion}",
        }).execute()

    # Vincular conversación al ticket
    numero_wa = wa_from or tel
    if numero_wa:
        try:
            conv = db.table("conversaciones_wa").select("id").eq(
                "telefono", numero_wa
            ).eq("activa", True).limit(1).execute()
            if conv.data:
                db.table("conversaciones_wa").update({
                    "ticket_id": ticket["id"]
                }).eq("id", conv.data[0]["id"]).execute()
                print(f">>> Conversación vinculada al ticket {ticket['numero']}")
        except Exception as e:
            print(f">>> Error vinculando conversación: {e}")

    return ticket