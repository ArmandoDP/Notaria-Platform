"""
Endpoints que usa el CRM para enviar por Meta:
texto, archivos, notas de voz, ubicación, plantillas, nueva conversación, recordatorios y leídos.
"""
import os
import logging
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, HTTPException, UploadFile, File, Form
from pydantic import BaseModel
from typing import Optional
from services.supabase_client import get_db
from services.meta_service import (
    enviar_texto, enviar_mensaje, enviar_ubicacion, enviar_plantilla, marcar_leido,
    subir_media, convertir_audio, tipo_para_mime, mime_base, listar_plantillas,
    resolver_plantilla, texto_plantilla, contar_parametros, renderizar, botones_plantilla,
    normalizar_para_crm, MetaError, MetaVentanaExpirada, LIMITES,
)
from services.wa_store import (
    guardar_mensaje, actualizar_conversacion, subir_a_storage, preview,
    buscar_o_crear_conversacion, descargar_de_storage, extension,
)
import asyncio

logger = logging.getLogger("meta_chat")

router = APIRouter(prefix="/api/meta", tags=["meta-chat"])

# Las únicas plantillas que ven los asesores, en este orden
PLANTILLAS_VISIBLES = [
    p.strip() for p in os.getenv(
        "META_PLANTILLAS_VISIBLES", "apertura,recordatorio_2,reactivar_2,confirmacion_2,documentos"
    ).split(",") if p.strip()
]
PLANTILLA_APERTURA = os.getenv("META_PLANTILLA_APERTURA", "apertura")
FIRMA_GENERICA = "el equipo de la notaría"


# ─── Utilidades ───────────────────────────────────────────────────────────────
def _contexto(db, conv_id: str) -> dict:
    r = db.table("conversaciones_wa").select(
        "id, telefono, nombre, area_id, ultimo_entrante_at, areas(nombre, meta_phone_number_id)"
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


def _ventana_abierta(conv: dict | None) -> bool:
    """True si el cliente escribió en las últimas 24 h (se puede mandar texto libre, sin costo)."""
    if not conv or not conv.get("ultimo_entrante_at"):
        return False
    try:
        ultimo = datetime.fromisoformat(str(conv["ultimo_entrante_at"]).replace("Z", "+00:00"))
    except ValueError:
        return False
    return datetime.now(timezone.utc) - ultimo < timedelta(hours=23, minutes=55)


async def _enviar_apertura(phone_id: str, telefono: str, conv: dict | None, clave: str, params: list[str]):
    """
    Regla de Arturo: si el cliente escribió en las últimas 24 h, el texto va como mensaje normal (gratis);
    si no, va como plantilla. Regresa (wamid, texto, tipo, nombre_plantilla).
    """
    if _ventana_abierta(conv):
        tpl = await resolver_plantilla(clave)
        n = contar_parametros(texto_plantilla(tpl))
        valores = [str(p) for p in params][:n] + ["-"] * max(0, n - len(params))
        texto = renderizar(texto_plantilla(tpl), valores)
        wamid = await enviar_texto(phone_id, telefono, texto)
        return wamid, texto, "text", None
    wamid, texto, nombre_real = await enviar_plantilla(phone_id, telefono, clave, params)
    return wamid, texto, "template", nombre_real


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
    return _registrar_saliente(db, conv["id"], "text", texto, wa_message_id=wamid, responde_a=datos.responde_a)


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
        wamid = await enviar_mensaje(conv["phone_id"], conv["telefono"], tipo, contenido_wa, responde_a or None)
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
        wamid = await enviar_ubicacion(conv["phone_id"], conv["telefono"], datos.lat, datos.lng, datos.nombre, datos.direccion)
    except MetaError as e:
        _error_meta(e)
    return _registrar_saliente(
        db, conv["id"], "location", datos.nombre or datos.direccion or "",
        wa_message_id=wamid,
        ubicacion={"lat": datos.lat, "lng": datos.lng, "nombre": datos.nombre, "direccion": datos.direccion},
    )


# ─── Plantillas (solo las 5 nuevas) ───────────────────────────────────────────
@router.get("/plantillas")
async def plantillas(forzar: bool = False):
    try:
        tpls = await listar_plantillas(forzar=forzar)
    except MetaError as e:
        raise HTTPException(502, {"codigo": "meta", "mensaje": str(e)})
    por_nombre = {t["name"]: t for t in tpls}
    salida = []
    for nombre in PLANTILLAS_VISIBLES:
        t = por_nombre.get(nombre)
        if not t:
            continue   # todavía no aprobada
        texto = texto_plantilla(t)
        salida.append({
            "nombre": t["name"],
            "idioma": t.get("language"),
            "categoria": t.get("category"),
            "texto": texto,
            "parametros": contar_parametros(texto),
            "botones": botones_plantilla(t),
        })
    return salida


class EnviarPlantilla(BaseModel):
    conversacion_id: str
    plantilla: str
    parametros: list[str] = []


@router.post("/enviar-plantilla")
async def enviar_tpl(datos: EnviarPlantilla):
    if datos.plantilla not in PLANTILLAS_VISIBLES:
        raise HTTPException(400, "Esa plantilla ya no está disponible")
    db = get_db()
    conv = _contexto(db, datos.conversacion_id)
    try:
        wamid, texto, nombre_real = await enviar_plantilla(conv["phone_id"], conv["telefono"], datos.plantilla, datos.parametros)
    except MetaError as e:
        _error_meta(e)
    return _registrar_saliente(db, conv["id"], "template", texto, wa_message_id=wamid, plantilla=nombre_real)


# ─── Nueva conversación ───────────────────────────────────────────────────────
class NuevaConversacion(BaseModel):
    telefono: str
    nombre: Optional[str] = None
    area_id: Optional[str] = None
    plantilla: Optional[str] = None
    parametros: list[str] = []


@router.post("/nueva-conversacion")
async def nueva_conversacion(datos: NuevaConversacion):
    db = get_db()
    telefono = normalizar_para_crm(datos.telefono)
    if len(telefono) != 13:
        raise HTTPException(400, "Escribe el número a 10 dígitos, por ejemplo 4611234567")

    clave = datos.plantilla or PLANTILLA_APERTURA
    if clave not in PLANTILLAS_VISIBLES:
        raise HTTPException(400, "Esa plantilla ya no está disponible")

    # Número desde el que se envía: el del área elegida (o Recepción si no tiene)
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

    params = datos.parametros or [area["nombre"], FIRMA_GENERICA]

    existente = db.table("conversaciones_wa").select("id, ultimo_entrante_at").eq(
        "telefono", telefono).eq("area_id", area["id"]).eq("activa", True).limit(1).execute().data
    conv_previa = existente[0] if existente else None

    try:
        wamid, texto, tipo, nombre_real = await _enviar_apertura(area["meta_phone_number_id"], telefono, conv_previa, clave, params)
    except MetaError as e:
        _error_meta(e)

    conv = buscar_o_crear_conversacion(db, telefono, area["id"], (datos.nombre or "").strip() or None)
    if not conv:
        raise HTTPException(500, "No se pudo crear la conversación")
    if datos.nombre and datos.nombre.strip() and conv.get("nombre") in (None, "", telefono):
        db.table("conversaciones_wa").update({"nombre": datos.nombre.strip()}).eq("id", conv["id"]).execute()
    _registrar_saliente(db, conv["id"], tipo, texto, wa_message_id=wamid, plantilla=nombre_real)

    completa = db.table("conversaciones_wa").select("*, areas(nombre, color_hex)").eq("id", conv["id"]).single().execute()
    resultado = completa.data or {}
    resultado["enviado_como"] = "texto" if tipo == "text" else "plantilla"
    return resultado


# ─── Plantilla desde un ticket (recordatorio, documentos…) ────────────────────
class PlantillaTicket(BaseModel):
    ticket_id: str
    plantilla: str = "recordatorio_2"
    parametros: list[str] = []
    asesor: Optional[str] = None


@router.post("/plantilla-ticket")
async def plantilla_ticket(datos: PlantillaTicket):
    if datos.plantilla not in PLANTILLAS_VISIBLES:
        raise HTTPException(400, "Esa plantilla ya no está disponible")
    db = get_db()
    t = db.table("tickets").select(
        "id, numero, area_id, areas(nombre, meta_phone_number_id), partes(nombre_completo, telefono, orden)"
    ).eq("id", datos.ticket_id).limit(1).execute().data
    if not t:
        raise HTTPException(404, "Ticket no encontrado")
    ticket = t[0]

    partes = sorted(ticket.get("partes") or [], key=lambda p: p.get("orden") or 0)
    parte = next((p for p in partes if (p.get("telefono") or "").strip()), None)
    if not parte:
        raise HTTPException(400, "Ninguna parte del expediente tiene teléfono")
    telefono = normalizar_para_crm(parte["telefono"])
    if len(telefono) != 13:
        raise HTTPException(400, f"El teléfono de {parte.get('nombre_completo') or 'la parte'} no es válido")

    area = ticket.get("areas") or {}
    area_id = ticket.get("area_id")
    phone_id = area.get("meta_phone_number_id")
    if not phone_id:
        r = db.table("areas").select("id, nombre, meta_phone_number_id").eq("nombre", "Recepción").limit(1).execute()
        if not r.data or not r.data[0].get("meta_phone_number_id"):
            raise HTTPException(400, "No hay un número de Meta para enviar")
        area, area_id, phone_id = r.data[0], r.data[0]["id"], r.data[0]["meta_phone_number_id"]

    params = datos.parametros or [area.get("nombre") or "Recepción", (datos.asesor or "").strip() or FIRMA_GENERICA]

    existente = db.table("conversaciones_wa").select("id, ultimo_entrante_at").eq(
        "telefono", telefono).eq("area_id", area_id).eq("activa", True).limit(1).execute().data
    conv_previa = existente[0] if existente else None

    try:
        wamid, texto, tipo, nombre_real = await _enviar_apertura(phone_id, telefono, conv_previa, datos.plantilla, params)
    except MetaError as e:
        _error_meta(e)

    conv = buscar_o_crear_conversacion(db, telefono, area_id, parte.get("nombre_completo"))
    if conv:
        if not conv.get("ticket_id"):
            try:
                db.table("conversaciones_wa").update({"ticket_id": ticket["id"]}).eq("id", conv["id"]).execute()
            except Exception:
                pass
        _registrar_saliente(db, conv["id"], tipo, texto, wa_message_id=wamid, plantilla=nombre_real)

    db.table("ticket_eventos").insert({
        "ticket_id":   ticket["id"],
        "tipo":        "wa_enviado",
        "descripcion": f"WhatsApp enviado a {parte.get('nombre_completo') or telefono}: {datos.plantilla.replace('_2', '')}",
    }).execute()
    return {"ok": True, "telefono": telefono, "enviado_como": "texto" if tipo == "text" else "plantilla"}


# ─── Reenviar mensajes (como en WhatsApp) ─────────────────────────────────────
class Reenviar(BaseModel):
    mensajes: list[str]
    destinos: list[str]


TIPOS_ARCHIVO = ("image", "video", "audio", "document", "sticker")
MAX_DESTINOS = 5


async def _reenviar_uno(db, conv: dict, m: dict, cache: dict):
    """Envía una copia del mensaje m a la conversación conv. Los archivos se reutilizan del bucket."""
    tipo = m.get("tipo") or "text"

    if tipo in TIPOS_ARCHIVO:
        ruta = m.get("media_url")
        if not ruta:
            raise MetaError("Ese archivo ya no está disponible para reenviar")
        if ruta not in cache:
            cache[ruta] = await asyncio.to_thread(descargar_de_storage, db, ruta)
        data = cache[ruta]
        mime = m.get("media_mime") or "application/octet-stream"
        nombre = m.get("media_nombre") or f"archivo{extension(mime)}"
        media_id = await subir_media(conv["phone_id"], data, mime, nombre)
        contenido: dict = {"id": media_id}
        if m.get("contenido") and tipo in ("image", "video", "document"):
            contenido["caption"] = m["contenido"]
        if tipo == "document":
            contenido["filename"] = nombre
        wamid = await enviar_mensaje(conv["phone_id"], conv["telefono"], tipo, contenido)
        _registrar_saliente(
            db, conv["id"], tipo, m.get("contenido") or "",
            wa_message_id=wamid, media_url=ruta, media_mime=mime,
            media_nombre=m.get("media_nombre"), media_tamano=m.get("media_tamano"), reenviado=True,
        )
        return

    if tipo == "location" and m.get("ubicacion"):
        u = m["ubicacion"]
        wamid = await enviar_ubicacion(conv["phone_id"], conv["telefono"], u.get("lat"), u.get("lng"), u.get("nombre"), u.get("direccion"))
        _registrar_saliente(db, conv["id"], "location", m.get("contenido") or "", wa_message_id=wamid, ubicacion=u, reenviado=True)
        return

    # Texto, plantillas, botones y contactos se reenvían como texto
    texto = (m.get("contenido") or "").strip()
    if not texto:
        return
    wamid = await enviar_texto(conv["phone_id"], conv["telefono"], texto)
    _registrar_saliente(db, conv["id"], "text", texto, wa_message_id=wamid, reenviado=True)


@router.post("/reenviar")
async def reenviar(datos: Reenviar):
    if not datos.mensajes:
        raise HTTPException(400, "Selecciona al menos un mensaje")
    if not datos.destinos:
        raise HTTPException(400, "Elige al menos una conversación")
    if len(datos.destinos) > MAX_DESTINOS:
        raise HTTPException(400, f"Puedes reenviar a máximo {MAX_DESTINOS} conversaciones a la vez")

    db = get_db()
    mensajes = db.table("mensajes_wa").select("*").in_("id", datos.mensajes).execute().data or []
    mensajes.sort(key=lambda x: x.get("created_at") or "")
    if not mensajes:
        raise HTTPException(404, "No se encontraron los mensajes")

    cache: dict = {}
    resultados = []
    for destino in dict.fromkeys(datos.destinos):
        try:
            conv = _contexto(db, destino)
        except HTTPException as e:
            resultados.append({"conversacion_id": destino, "ok": False, "enviados": 0, "error": str(e.detail)})
            continue
        enviados, error = 0, None
        for m in mensajes:
            try:
                await _reenviar_uno(db, conv, m, cache)
                enviados += 1
            except MetaVentanaExpirada:
                error = "La ventana de 24 h está cerrada: primero envía una plantilla"
                break
            except MetaError as e:
                error = str(e)
                break
            except Exception as e:
                logger.exception(f"[META] Error reenviando {m.get('id')}: {e}")
                error = "No se pudo reenviar"
                break
        resultados.append({"conversacion_id": destino, "ok": error is None, "enviados": enviados, "error": error})
    return {"resultados": resultados}


# ─── Marcar como leído ────────────────────────────────────────────────────────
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