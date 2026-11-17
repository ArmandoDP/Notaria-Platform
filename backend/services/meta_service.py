"""
WhatsApp Cloud API (Meta directo): texto, multimedia, ubicación, plantillas y leídos.

Variables en Railway:
  META_ACCESS_TOKEN  -> token permanente del system user n3api
  META_WABA_ID       -> 1561931995296425 (cuenta de WhatsApp "Notaria 3 de Celaya", para leer plantillas)
  META_API_VERSION   -> opcional, default v25.0
"""
import os
import re
import time
import asyncio
import logging
import subprocess
import tempfile
import requests

logger = logging.getLogger("meta_service")

META_API_VERSION = os.getenv("META_API_VERSION", "v25.0")
GRAPH_URL = f"https://graph.facebook.com/{META_API_VERSION}"


# ─── Errores ──────────────────────────────────────────────────────────────────
class MetaError(Exception):
    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


class MetaVentanaExpirada(MetaError):
    """El cliente no ha escrito en 24 h: solo se puede mandar plantilla."""


def _token() -> str:
    token = os.getenv("META_ACCESS_TOKEN")
    if not token:
        raise MetaError("META_ACCESS_TOKEN no está configurado en Railway")
    return token


def _auth() -> dict:
    return {"Authorization": f"Bearer {_token()}"}


def _check(resp: requests.Response, contexto: str) -> dict:
    try:
        data = resp.json()
    except ValueError:
        data = {}
    if resp.status_code >= 400 or (isinstance(data, dict) and "error" in data):
        err = data.get("error", {}) if isinstance(data, dict) else {}
        code = err.get("code")
        msg = err.get("error_user_msg") or err.get("message") or resp.text[:300]
        logger.error(f"[META] Error en {contexto} | code={code} | {msg}")
        if code == 131047:
            raise MetaVentanaExpirada(msg, code)
        raise MetaError(msg, code)
    return data


# ─── Teléfonos ────────────────────────────────────────────────────────────────
def normalizar_para_meta(telefono: str) -> str:
    """Meta usa solo dígitos: 52 + 10 dígitos (sin + y sin el 1 extra)."""
    digitos = "".join(c for c in (telefono or "") if c.isdigit())
    if len(digitos) == 10:
        digitos = "52" + digitos
    if digitos.startswith("521") and len(digitos) == 13:
        digitos = "52" + digitos[3:]
    return digitos


def normalizar_para_crm(telefono: str) -> str:
    """Formato que guarda el CRM: +52XXXXXXXXXX (13 caracteres)."""
    return "+" + normalizar_para_meta(telefono)


# ─── Envío genérico ───────────────────────────────────────────────────────────
def _post_mensaje(phone_number_id: str, payload: dict) -> str | None:
    resp = requests.post(
        f"{GRAPH_URL}/{phone_number_id}/messages",
        headers={**_auth(), "Content-Type": "application/json"},
        json=payload,
        timeout=30,
    )
    data = _check(resp, f"envío {payload.get('type')}")
    return (data.get("messages") or [{}])[0].get("id")


async def enviar_mensaje(
    phone_number_id: str,
    telefono: str,
    tipo: str,
    contenido: dict,
    responde_a: str | None = None,
) -> str | None:
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": normalizar_para_meta(telefono),
        "type": tipo,
        tipo: contenido,
    }
    if responde_a:
        payload["context"] = {"message_id": responde_a}
    wamid = await asyncio.to_thread(_post_mensaje, phone_number_id, payload)
    logger.info(f"[META] Enviado {tipo} | from_id={phone_number_id} to={payload['to']} wamid={wamid}")
    return wamid


async def enviar_texto(phone_number_id: str, telefono: str, texto: str, responde_a: str | None = None):
    return await enviar_mensaje(
        phone_number_id, telefono, "text", {"preview_url": True, "body": texto}, responde_a
    )


async def enviar_ubicacion(
    phone_number_id: str,
    telefono: str,
    lat: float,
    lng: float,
    nombre: str | None = None,
    direccion: str | None = None,
):
    contenido = {"latitude": lat, "longitude": lng}
    if nombre:
        contenido["name"] = nombre
    if direccion:
        contenido["address"] = direccion
    return await enviar_mensaje(phone_number_id, telefono, "location", contenido)


def _marcar_leido(phone_number_id: str, wamid: str):
    resp = requests.post(
        f"{GRAPH_URL}/{phone_number_id}/messages",
        headers={**_auth(), "Content-Type": "application/json"},
        json={"messaging_product": "whatsapp", "status": "read", "message_id": wamid},
        timeout=15,
    )
    _check(resp, "marcar leído")


async def marcar_leido(phone_number_id: str, wamid: str):
    await asyncio.to_thread(_marcar_leido, phone_number_id, wamid)


# ─── Multimedia ───────────────────────────────────────────────────────────────
LIMITES = {
    "image": 5 * 1024 * 1024,
    "audio": 16 * 1024 * 1024,
    "video": 16 * 1024 * 1024,
    "document": 100 * 1024 * 1024,
}
IMAGEN_OK = {"image/jpeg", "image/png"}
VIDEO_OK = {"video/mp4", "video/3gpp"}
AUDIO_OK = {"audio/aac", "audio/amr", "audio/mpeg", "audio/mp4", "audio/ogg"}
_ALIAS = {
    "audio/x-m4a": "audio/mp4",
    "audio/m4a": "audio/mp4",
    "audio/mp3": "audio/mpeg",
    "audio/x-aac": "audio/aac",
    "image/jpg": "image/jpeg",
}


def mime_base(mime: str | None) -> str:
    base = (mime or "application/octet-stream").split(";")[0].strip().lower()
    return _ALIAS.get(base, base)


def tipo_para_mime(mime: str) -> str:
    """Tipo de mensaje de WhatsApp según el archivo. Lo que WhatsApp no acepta se manda como documento."""
    base = mime_base(mime)
    if base in IMAGEN_OK:
        return "image"
    if base in VIDEO_OK:
        return "video"
    if base.startswith("audio/"):
        return "audio"
    return "document"


def convertir_audio(data: bytes, mime: str) -> tuple[bytes, str]:
    """
    WhatsApp acepta ogg/opus, mp4, mpeg, aac y amr. Chrome graba en webm/opus,
    así que lo pasamos a ogg (primero sin recodificar, si falla recodifica a opus).
    """
    base = mime_base(mime)
    if base in AUDIO_OK:
        return data, base

    import imageio_ffmpeg

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "entrada")
        dst = os.path.join(d, "salida.ogg")
        with open(src, "wb") as f:
            f.write(data)
        ultimo_error = ""
        for codec in (["-c:a", "copy"], ["-c:a", "libopus", "-b:a", "32k"]):
            r = subprocess.run(
                [ffmpeg, "-y", "-loglevel", "error", "-i", src, "-vn", *codec, dst],
                capture_output=True,
                timeout=60,
            )
            if r.returncode == 0 and os.path.exists(dst) and os.path.getsize(dst) > 0:
                with open(dst, "rb") as f:
                    return f.read(), "audio/ogg"
            ultimo_error = r.stderr.decode(errors="ignore")[:200]
    raise MetaError(f"No se pudo convertir el audio: {ultimo_error}")


def _subir_media(phone_number_id: str, data: bytes, mime: str, nombre: str) -> str:
    resp = requests.post(
        f"{GRAPH_URL}/{phone_number_id}/media",
        headers=_auth(),
        data={"messaging_product": "whatsapp", "type": mime},
        files={"file": (nombre, data, mime)},
        timeout=120,
    )
    return _check(resp, "subir media")["id"]


async def subir_media(phone_number_id: str, data: bytes, mime: str, nombre: str) -> str:
    return await asyncio.to_thread(_subir_media, phone_number_id, data, mime, nombre)


def _descargar_media(media_id: str) -> tuple[bytes, str, int]:
    info = _check(requests.get(f"{GRAPH_URL}/{media_id}", headers=_auth(), timeout=20), "info media")
    r = requests.get(info["url"], headers=_auth(), timeout=120)
    r.raise_for_status()
    return r.content, mime_base(info.get("mime_type")), int(info.get("file_size") or len(r.content))


async def descargar_media(media_id: str) -> tuple[bytes, str, int]:
    return await asyncio.to_thread(_descargar_media, media_id)


# ─── Plantillas ───────────────────────────────────────────────────────────────
_cache_plantillas = {"t": 0.0, "data": []}
_TTL_PLANTILLAS = 600


def _listar_plantillas() -> list[dict]:
    waba = os.getenv("META_WABA_ID")
    if not waba:
        raise MetaError("META_WABA_ID no está configurado en Railway")
    url = f"{GRAPH_URL}/{waba}/message_templates"
    params = {"fields": "name,status,language,category,components", "limit": 200}
    todas = []
    while url:
        data = _check(requests.get(url, headers=_auth(), params=params, timeout=20), "listar plantillas")
        todas.extend(data.get("data", []))
        url = (data.get("paging") or {}).get("next")
        params = None
    return [t for t in todas if t.get("status") == "APPROVED"]


async def listar_plantillas(forzar: bool = False) -> list[dict]:
    if forzar or time.time() - _cache_plantillas["t"] > _TTL_PLANTILLAS:
        _cache_plantillas["data"] = await asyncio.to_thread(_listar_plantillas)
        _cache_plantillas["t"] = time.time()
    return _cache_plantillas["data"]


def texto_plantilla(tpl: dict) -> str:
    for comp in tpl.get("components", []):
        if comp.get("type") == "BODY":
            return comp.get("text", "")
    return ""


def botones_plantilla(tpl: dict) -> list[str]:
    for comp in tpl.get("components", []):
        if comp.get("type") == "BUTTONS":
            return [b.get("text", "") for b in comp.get("buttons", []) if b.get("text")]
    return []


def contar_parametros(texto: str) -> int:
    nums = [int(n) for n in re.findall(r"\{\{(\d+)\}\}", texto or "")]
    return max(nums) if nums else 0


def renderizar(texto: str, params: list[str]) -> str:
    for i, valor in enumerate(params, start=1):
        texto = texto.replace(f"{{{{{i}}}}}", valor)
    return texto


def _limpiar_param(valor) -> str:
    # Meta rechaza parámetros vacíos, con saltos de línea, tabs o muchos espacios seguidos
    v = re.sub(r"[\n\t\r]+", " ", str(valor if valor is not None else "")).strip()
    v = re.sub(r" {4,}", "   ", v)
    return v or "-"


async def resolver_plantilla(clave: str) -> dict:
    """Encuentra la plantilla por nombre exacto o por prefijo (las de Twilio traen sufijo _hx...)."""
    for intento in (False, True):
        tpls = await listar_plantillas(forzar=intento)
        exacta = next((t for t in tpls if t["name"] == clave), None)
        if exacta:
            return exacta
        por_prefijo = sorted(
            (t for t in tpls if t["name"].startswith(clave + "_") or t["name"].startswith(clave)),
            key=lambda t: t["name"],
        )
        if por_prefijo:
            return por_prefijo[0]
    raise MetaError(f"No hay una plantilla aprobada que empiece con '{clave}'")


async def enviar_plantilla(
    phone_number_id: str,
    telefono: str,
    clave: str,
    params: list | None = None,
) -> tuple[str | None, str, str]:
    """Devuelve (wamid, texto que vio el cliente, nombre real de la plantilla)."""
    tpl = await resolver_plantilla(clave)
    texto = texto_plantilla(tpl)
    n = contar_parametros(texto)
    valores = [_limpiar_param(p) for p in (params or [])][:n]
    valores += ["-"] * (n - len(valores))

    template = {"name": tpl["name"], "language": {"code": tpl.get("language", "es_MX")}}
    if n:
        template["components"] = [{
            "type": "body",
            "parameters": [{"type": "text", "text": v} for v in valores],
        }]
    wamid = await enviar_mensaje(phone_number_id, telefono, "template", template)
    return wamid, renderizar(texto, valores), tpl["name"]