from fastapi import APIRouter, HTTPException
from services.supabase_client import get_db

router = APIRouter()

@router.post("/nuevo")
async def crear_tramite():
    db = get_db()
    result = db.table("tramites_config").insert({
        "nombre":        "Nuevo trámite",
        "slug":          f"nuevo-tramite-{__import__('time').time_ns()}",
        "color_hex":     "#534AB7",
        "sla_dias_total": 15,
        "activo":        True,
        "requiere_partes": [],
        "preguntas_clave": [],
        "riesgos":        [],
    }).execute()
    if not result.data:
        raise HTTPException(500, "Error al crear trámite")
    return result.data[0]

@router.delete("/{tramite_id}")
async def eliminar_tramite(tramite_id: str):
    db = get_db()

    # Verificar si tiene tickets activos
    tickets = db.table("tickets").select("id").eq(
        "tramite_id", tramite_id
    ).limit(1).execute()

    if tickets.data and len(tickets.data) > 0:
        raise HTTPException(
            status_code=400,
            detail="No se puede eliminar — tiene tickets asociados"
        )

    db.table("doc_tipos_config").delete().eq("tramite_id", tramite_id).execute()
    db.table("tramites_config").delete().eq("id", tramite_id).execute()

    return {"ok": True}