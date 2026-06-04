from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional
from services.notaria_ai import chat_notaria_ai, get_contexto_ticket
from services.supabase_client import get_db

router = APIRouter()

class ImagenPayload(BaseModel):
    data:      str
    mime_type: str

class MensajeRequest(BaseModel):
    mensaje:         str
    historial:       list = []
    ticket_id:       Optional[str] = None
    conversacion_id: Optional[str] = None
    usuario_id:      Optional[str] = None
    imagenes:        Optional[list[ImagenPayload]] = None

@router.post("/mensaje")
async def enviar_mensaje(payload: MensajeRequest):
    if not payload.mensaje.strip() and not payload.imagenes:
        raise HTTPException(400, "El mensaje no puede estar vacío")

    db       = get_db()
    contexto = await get_contexto_ticket(payload.ticket_id) if payload.ticket_id else None
    imagenes = [i.dict() for i in payload.imagenes] if payload.imagenes else None

    try:
        resultado = await chat_notaria_ai(
            mensaje=payload.mensaje or "Analiza esta imagen",
            historial=payload.historial,
            contexto_ticket=contexto,
            imagenes=imagenes,
        )
        respuesta = resultado["respuesta"]
        acciones  = resultado.get("acciones", [])
    except Exception as e:
        import traceback
        print(f">>> ERROR COMPLETO: {traceback.format_exc()}")
        raise HTTPException(500, f"Error al procesar: {str(e)}")

    if payload.conversacion_id:
        try:
            db.table("chat_mensajes").insert([
                {"conversacion_id": payload.conversacion_id, "role": "user",      "content": payload.mensaje or "📎 Archivo adjunto"},
                {"conversacion_id": payload.conversacion_id, "role": "assistant", "content": respuesta},
            ]).execute()
            db.table("chat_conversaciones").update({"updated_at": "now()"}).eq("id", payload.conversacion_id).execute()
        except Exception as e:
            print(f">>> Error guardando: {e}")

    return {"respuesta": respuesta, "contexto": contexto, "acciones": acciones}


@router.post("/conversacion")
async def crear_conversacion(payload: dict):
    db = get_db()
    result = db.table("chat_conversaciones").insert({
        "usuario_id": payload.get("usuario_id"),
        "titulo":     payload.get("titulo", "Nueva conversación"),
        "ticket_id":  payload.get("ticket_id"),
    }).execute()
    if not result.data:
        raise HTTPException(500, "Error al crear conversación")
    return result.data[0]


@router.patch("/conversacion/{conv_id}")
async def actualizar_titulo(conv_id: str, payload: dict):
    db = get_db()
    db.table("chat_conversaciones").update({ "titulo": payload.get("titulo") }).eq("id", conv_id).execute()
    return {"ok": True}


@router.patch("/conversacion/{conv_id}/fijar")
async def fijar_conversacion(conv_id: str, payload: dict):
    db = get_db()
    db.table("chat_conversaciones").update({ "fijada": payload.get("fijada", True) }).eq("id", conv_id).execute()
    return {"ok": True}


@router.delete("/conversacion/{conv_id}")
async def eliminar_conversacion(conv_id: str):
    db = get_db()
    db.table("chat_conversaciones").delete().eq("id", conv_id).execute()
    return {"ok": True}


@router.get("/conversaciones/{usuario_id}")
async def listar_conversaciones(usuario_id: str):
    db = get_db()
    result = db.table("chat_conversaciones").select("*").eq(
        "usuario_id", usuario_id
    ).order("updated_at", desc=True).limit(50).execute()
    return result.data or []


@router.get("/conversacion/{conv_id}/mensajes")
async def listar_mensajes(conv_id: str):
    try:
        db = get_db()
        result = db.table("chat_mensajes").select("*").eq(
            "conversacion_id", conv_id
        ).order("created_at", desc=False).execute()
        return result.data or []
    except Exception as e:
        print(f">>> Error mensajes: {e}")
        raise HTTPException(500, str(e))