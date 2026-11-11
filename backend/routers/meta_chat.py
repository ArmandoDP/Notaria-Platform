"""
Endpoints que usa el chat del CRM para enviar por Meta:
texto, archivos, notas de voz, ubicación, plantillas, nueva conversación y leídos.
"""
import os
import logging
from fastapi import APIRouter, HTTPException, UploadFile, File, Form
from pydantic import BaseModel
from typing import Optional
from services.supabase_client import get_db
from services.meta_service import (
    enviar_texto, enviar_mensaje, enviar_ubicacion, enviar_plantilla, marcar_leido,
    subir_media, convertir_audio, tipo_para_mime, mime_base, listar_plantillas,
    texto_plantilla, contar_parametros, normalizar_para_crm,
    MetaError, MetaVentanaExpirada, LIMITES,
)
from services.wa_store import (
    guardar_mensaje, actualizar_conversacion, subir_a_storage, preview,
    buscar_o_crear_conversacion,
)

logger = logging.getLogger("meta_chat")

router = APIRouter(prefix="/api/meta", tags=["meta-chat"])

TPL_APERTURA_RECEPCION = os.getenv("META_TPL_APERTURA_RECEPCION", "notaria3_atencion_cliente")
TPL_APERTURA_AREA = os.getenv("META_TPL_APERTURA_AREA", "notaria3_contacto_area")


# ─── Utilidades ───────────────────────────────────────────────────────────────
def _contexto(db, conv_id: str) -> dict:
    r = db.table("conversaciones_wa").select(
        "id, telefono, nombre, area_id, areas(nombre, meta_phone_number_id)"
    ).eq("id", conv_id).limit(1).execute()
    if not r.data:
        raise HTTPException(404, "Conversación no encontrada")
    conv = r.data[0]
    phone_id = (conv.get("areas") or {}).get("meta_phone_number_id")
    if not phone_id:
        raise HTTPException(400, "El área de esta conversación todavía no tiene número en Meta")
    conv["phone_id"] = phone_id
    return conv


def _error_meta(e: MetaError):
    if isinstance(e, MetaVentanaExpirada):
        raise HTTPException(409, {
            "codigo": "ventana_cerrada",
            "mensaje": "Pasaron más de 24 h desde el último mensaje del cliente. Envía una plantilla.",
        })
    raise HTTPException(502, {"codigo": "meta", "mensaje": str(e)})


def _registrar_saliente(db, conv_id: str, tipo: str, contenido: str, **campos) -> dict | None:
    fila = guardar_mensaje(db, conv_id, "saliente", tipo, contenido, estado="enviado", **campos)
    actualizar_conversacion(db, conv_id, preview(tipo, contenido, campos.get("media_nombre")), "saliente")
    return fila


# ─── Texto ────────────────────────────────────────────────────────────────────
class EnviarTexto(BaseModel):
    conversacion_id: str
    mensaje: str
    responde_a: Optional[str] = None


@router.post("/enviar")
async def enviar(datos: EnviarTexto):
    texto = (datos.mensaje or "").strip()
    if not texto:
        raise HTTPException(400, "El mensaje está vacío")
    db = get_db()
    conv = _contexto(db, datos.conversacion_id)
    try:
        wamid = await enviar_texto(conv["phone_id"], conv["telefono"], texto, datos.responde_a)
    except MetaError as e:
        _error_meta(e)
    return _registrar_saliente(
        db, conv["id"], "text", texto, wa_message_id=wamid, responde_a=datos.responde_a
    )


# ─── Archivos y notas de voz ──────────────────────────────────────────────────
@router.post("/enviar-media")
async def enviar_media(
    conversacion_id: str = Form(...),
    caption: str = Form(""),
    responde_a: str = Form(""),
    archivo: UploadFile = File(...),
):
    db = get_db()
    conv = _contexto(db, conversacion_id)

    data = await archivo.read()
    nombre = archivo.filename or "archivo"
    mime = mime_base(archivo.content_type)
    tipo = tipo_para_mime(mime)

    if tipo == "audio":
        try:
            data, mime = convertir_audio(data, mime)
        except MetaError as e:
            raise HTTPException(400, {"codigo": "audio", "mensaje": str(e)})
        nombre = nombre.rsplit(".", 1)[0] + (".ogg" if mime == "audio/ogg" else ".m4a")

    limite = LIMITES.get(tipo, LIMITES["document"])
    if len(data) > limite:
        raise HTTPException(413, {
            "codigo": "tamano",
            "mensaje": f"El archivo pesa {len(data) // (1024*1024)} MB y WhatsApp permite {limite // (1024*1024)} MB para este tipo.",
        })

    try:
        media_id = await subir_media(conv["phone_id"], data, mime, nombre)
        contenido_wa: dict = {"id": media_id}
        if caption and tipo in ("image", "video", "document"):
            contenido_wa["caption"] = caption
        if tipo == "document":
            contenido_wa["filename"] = nombre
        wamid = await enviar_mensaje(
            conv["phone_id"], conv["telefono"], tipo, contenido_wa, responde_a or None
        )
    except MetaError as e:
        _error_meta(e)

    ruta = subir_a_storage(db, conv["id"], data, mime, nombre)
    return _registrar_saliente(
        db, conv["id"], tipo, caption if tipo != "audio" else "",
        wa_message_id=wamid, media_url=ruta, media_mime=mime,
        media_nombre=nombre if tipo == "document" else None,
        media_tamano=len(data), responde_a=responde_a or None,
    )


# ─── Ubicación ────────────────────────────────────────────────────────────────
class EnviarUbicacion(BaseModel):
    conversacion_id: str
    lat: float
    lng: float
    nombre: Optional[str] = None
    direccion: Optional[str] = None


@router.post("/enviar-ubicacion")
async def enviar_ubic(datos: EnviarUbicacion):
    db = get_db()
    conv = _contexto(db, datos.conversacion_id)
    try:
        wamid = await enviar_ubicacion(
            conv["phone_id"], conv["telefono"], datos.lat, datos.lng, datos.nombre, datos.direccion
        )
    except MetaError as e:
        _error_meta(e)
    return _registrar_saliente(
        db, conv["id"], "location", datos.nombre or datos.direccion or "",
        wa_message_id=wamid,
        ubicacion={"lat": datos.lat, "lng": datos.lng, "nombre": datos.nombre, "direccion": datos.direccion},
    )


# ─── Plantillas ───────────────────────────────────────────────────────────────
@router.get("/plantillas")
async def plantillas(forzar: bool = False):
    try:
        tpls = await listar_plantillas(forzar=forzar)
    except MetaError as e:
        raise HTTPException(502, {"codigo": "meta", "mensaje": str(e)})
    salida = []
    for t in tpls:
        texto = texto_plantilla(t)
        salida.append({
            "nombre": t["name"],
            "idioma": t.get("language"),
            "categoria": t.get("category"),
            "texto": texto,
            "parametros": contar_parametros(texto),
        })
    return sorted(salida, key=lambda x: x["nombre"])


class EnviarPlantilla(BaseModel):
    conversacion_id: str
    plantilla: str
    parametros: list[str] = []


@router.post("/enviar-plantilla")
async def enviar_tpl(datos: EnviarPlantilla):
    db = get_db()
    conv = _contexto(db, datos.conversacion_id)
    try:
        wamid, texto, nombre_real = await enviar_plantilla(
            conv["phone_id"], conv["telefono"], datos.plantilla, datos.parametros
        )
    except MetaError as e:
        _error_meta(e)
    return _registrar_saliente(db, conv["id"], "template", texto, wa_message_id=wamid, plantilla=nombre_real)


# ─── Nueva conversación ───────────────────────────────────────────────────────
class NuevaConversacion(BaseModel):
    telefono: str
    nombre: Optional[str] = None
    area_id: Optional[str] = None


@router.post("/nueva-conversacion")
async def nueva_conversacion(datos: NuevaConversacion):
    db = get_db()
    telefono = normalizar_para_crm(datos.telefono)
    if len(telefono) != 13:
        raise HTTPException(400, "Escribe el número a 10 dígitos, por ejemplo 4611234567")

    area = None
    if datos.area_id:
        r = db.table("areas").select("id, nombre, meta_phone_number_id").eq("id", datos.area_id).limit(1).execute()
        if r.data and r.data[0].get("meta_phone_number_id"):
            area = r.data[0]
    if not area:
        r = db.table("areas").select("id, nombre, meta_phone_number_id").eq("nombre", "Recepción").limit(1).execute()
        area = r.data[0] if r.data else None
    if not area or not area.get("meta_phone_number_id"):
        raise HTTPException(400, "No hay un número de Meta configurado para iniciar la conversación")

    if area["nombre"] == "Recepción":
        clave, params = TPL_APERTURA_RECEPCION, []
    else:
        clave, params = TPL_APERTURA_AREA, [area["nombre"]]

    try:
        wamid, texto, nombre_real = await enviar_plantilla(area["meta_phone_number_id"], telefono, clave, params)
    except MetaError as e:
        _error_meta(e)

    conv = buscar_o_crear_conversacion(db, telefono, area["id"], (datos.nombre or "").strip() or None)
    if not conv:
        raise HTTPException(500, "No se pudo crear la conversación")
    _registrar_saliente(db, conv["id"], "template", texto, wa_message_id=wamid, plantilla=nombre_real)

    completa = db.table("conversaciones_wa").select("*, areas(nombre, color_hex)").eq(
        "id", conv["id"]
    ).single().execute()
    return completa.data


# ─── Marcar como leído (palomitas azules para el cliente) ────────────────────
class MarcarLeido(BaseModel):
    conversacion_id: str


@router.post("/marcar-leido")
async def marcar(datos: MarcarLeido):
    db = get_db()
    db.table("conversaciones_wa").update({"no_leidos": 0}).eq("id", datos.conversacion_id).execute()
    try:
        conv = _contexto(db, datos.conversacion_id)
    except HTTPException:
        return {"ok": True}
    ultimo = db.table("mensajes_wa").select("wa_message_id").eq(
        "conversacion_id", conv["id"]
    ).eq("direccion", "entrante").not_.is_("wa_message_id", "null").order(
        "created_at", desc=True
    ).limit(1).execute()
    if ultimo.data:
        try:
            await marcar_leido(conv["phone_id"], ultimo.data[0]["wa_message_id"])
        except MetaError as e:
            logger.warning(f"[META] No se pudo marcar leído: {e}")
    return {"ok": True}