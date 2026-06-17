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
    
# @router.post("/analizar-folios")
# async def analizar_folios(request: Request):
#     data     = await request.json()
#     query    = data.get("query", "")
#     tipo     = data.get("tipo", "todos")
#     resultados = data.get("resultados", [])

#     from services.notaria_ai import get_ai_client
#     client = get_ai_client()

#     resumen_texto = "\n".join([
#         f"- Expediente {r['numero']}: {r['tramite']} | Estado: {r['estado']} | Área: {r['area']} | "
#         f"Cliente(s): {r['clientes']} | Folio DBA: {r['folio_dba']} | Folio Escritura: {r['folio_esc']} | Creado: {r['fecha']}"
#         for r in resultados
#     ])

#     response = client.chat.completions.create(
#         model=os.getenv("AZURE_OPENAI_DEPLOYMENT", "notaria-ai"),
#         messages=[{
#             "role": "system",
#             "content": "Eres el asistente de Inteligencia Artificial de la Notaría Pública No. 3 de Celaya, Guanajuato. Eres experto en derecho notarial mexicano."
#         }, {
#             "role": "user",
#             "content": f"""Se realizó una búsqueda con el término "{query}" (tipo: {tipo}) y se encontraron {len(resultados)} expediente(s):

# {resumen_texto}

# Proporciona un análisis profesional y detallado en español que incluya:
# 1. Resumen de los expedientes encontrados y su contexto notarial
# 2. Estado actual de cada expediente y qué significa en el proceso
# 3. Si hay folios DBA o escritura vinculados, explica su importancia
# 4. Alertas o recomendaciones si algún expediente requiere atención
# 5. Próximos pasos sugeridos

# Sé muy profesional, usa terminología notarial apropiada. Máximo 4 párrafos, sin listas con guiones."""
#         }],
#         max_tokens=1000,
#         temperature=0.3,
#     )

#     return { "resumen": response.choices[0].message.content }