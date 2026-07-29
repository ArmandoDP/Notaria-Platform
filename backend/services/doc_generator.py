"""
doc_generator.py — Generador de Solicitud de Trámite
"""
import os
import json
import tempfile
import subprocess
from datetime import datetime
from typing import Optional
from services.supabase_client import get_db

ETIQUETAS = {
    "ine.nombre":              "Nombre(s)",
    "ine.apellido_paterno":    "Apellido paterno",
    "ine.apellido_materno":    "Apellido materno",
    "ine.curp":                "CURP",
    "ine.clave_elector":       "Clave de elector",
    "ine.fecha_nacimiento":    "Fecha de nacimiento",
    "ine.sexo":                "Sexo",
    "ine.domicilio":           "Domicilio",
    "ine.seccion":             "Sección",
    "ine.vigencia":            "Vigencia",
    "curp.clave":              "CURP",
    "curp.nombre":             "Nombre(s)",
    "curp.apellido_paterno":   "Apellido paterno",
    "curp.apellido_materno":   "Apellido materno",
    "curp.fecha_nacimiento":   "Fecha de nacimiento",
    "curp.entidad_nacimiento": "Entidad de nacimiento",
    "fiscal.rfc":              "RFC",
    "fiscal.nombre_razon_social": "Nombre / Razón social",
    "fiscal.regimen":          "Régimen fiscal",
    "fiscal.estatus_padron":   "Estatus en el padrón",
    "fiscal.domicilio":        "Domicilio fiscal",
    "fiscal.cp":               "Código postal",
    "fiscal.fecha_emision":    "Fecha de emisión",
    "domicilio.tipo":          "Tipo de comprobante",
    "domicilio.titular":       "Titular",
    "domicilio.calle":         "Calle",
    "domicilio.num_ext":       "Número exterior",
    "domicilio.colonia":       "Colonia",
    "domicilio.cp":            "Código postal",
    "domicilio.municipio":     "Municipio",
    "domicilio.estado":        "Estado",
    "domicilio.fecha_emision": "Fecha de emisión",
    "acta_nac.curp":           "CURP",
    "acta_nac.nombre_completo":"Nombre completo",
    "acta_nac.fecha_nacimiento":"Fecha de nacimiento",
    "acta_nac.lugar_nacimiento":"Lugar de nacimiento",
    "acta_nac.padre":          "Nombre del padre",
    "acta_nac.madre":          "Nombre de la madre",
    "acta_nac.numero_acta":    "Número de acta",
    "matrimonio.conyuge_1":    "Cónyuge 1",
    "matrimonio.curp_1":       "CURP cónyuge 1",
    "matrimonio.conyuge_2":    "Cónyuge 2",
    "matrimonio.curp_2":       "CURP cónyuge 2",
    "matrimonio.regimen":      "Régimen patrimonial",
    "matrimonio.fecha":        "Fecha de matrimonio",
    "matrimonio.anotaciones":  "Anotaciones marginales",
    "id_oficial.tipo":         "Tipo de documento",
    "id_oficial.nombre_completo": "Nombre completo",
    "id_oficial.curp":         "CURP",
    "id_oficial.fecha_nacimiento": "Fecha de nacimiento",
    "id_oficial.vigencia":     "Vigencia",
}

TIPO_DOC_DISPLAY = {
    "ine":                   "CREDENCIAL PARA VOTAR (INE)",
    "curp":                  "CONSTANCIA DE CURP",
    "constancia_fiscal":     "CONSTANCIA DE SITUACIÓN FISCAL",
    "comprobante_domicilio": "COMPROBANTE DE DOMICILIO",
    "acta_nacimiento":       "ACTA DE NACIMIENTO",
    "acta_matrimonio":       "ACTA DE MATRIMONIO",
    "identificacion_oficial":"IDENTIFICACIÓN OFICIAL",
    "pasaporte":             "PASAPORTE",
    "poder_notarial":        "INSTRUMENTO DE PODER",
    "acta_constitutiva":     "ACTA CONSTITUTIVA",
    "default":               "DOCUMENTO",
}


async def generar_solicitud_parte(
    ticket_id: str,
    parte_id:  Optional[str] = None,
    doc_id:    Optional[str] = None,
    formato:   str = "docx",
) -> bytes:
    db = get_db()

    # Obtener ticket
    ticket = db.table("tickets").select(
        "numero, tramites_config(nombre)"
    ).eq("id", ticket_id).single().execute()
    if not ticket.data:
        raise Exception("Ticket no encontrado")

    numero  = ticket.data["numero"]
    tramite = ticket.data.get("tramites_config", {}).get("nombre", "") if ticket.data.get("tramites_config") else ""
    meses   = ["enero","febrero","marzo","abril","mayo","junio","julio","agosto","septiembre","octubre","noviembre","diciembre"]
    hoy     = datetime.now()
    fecha   = f"{hoy.day} de {meses[hoy.month-1]} de {hoy.year}"

    # Obtener partes
    query = db.table("partes").select("id, rol, nombre_completo, orden")
    if parte_id:
        query = query.eq("id", parte_id)
    else:
        query = query.eq("ticket_id", ticket_id)
    partes = query.order("orden").execute().data or []

    if not partes:
        raise Exception("No hay partes en este ticket")

    # Construir datos para el script
    partes_data = []
    for parte in partes:
        q = db.table("documentos").select(
            "id, estado, datos_ocr, doc_tipos_config(nombre)"
        ).eq("parte_id", parte["id"])
        if doc_id:
            q = q.eq("id", doc_id)
        docs = q.execute().data or []

        partes_data.append({
            "rol":            parte.get("rol", ""),
            "nombre_completo": parte.get("nombre_completo", ""),
            "docs": [{
                "nombre_config": d.get("doc_tipos_config", {}).get("nombre", "") if d.get("doc_tipos_config") else "",
                "estado":        d.get("estado", ""),
                "tipo_doc":      d.get("datos_ocr", {}).get("tipo_doc", "default") if d.get("datos_ocr") else "default",
                "estado_ia":     d.get("datos_ocr", {}).get("estado_ia", "") if d.get("datos_ocr") else "",
                "mensaje_ia":    d.get("datos_ocr", {}).get("mensaje_ia", "") if d.get("datos_ocr") else "",
                "vigente":       d.get("datos_ocr", {}).get("vigente", True) if d.get("datos_ocr") else True,
                "campos": {
                    k: {
                        "valor":      v.get("valor", "") if isinstance(v, dict) else str(v),
                        "confianza":  v.get("confianza", 0) if isinstance(v, dict) else 0,
                        "critico":    v.get("critico", False) if isinstance(v, dict) else False,
                    }
                    for k, v in (d.get("datos_ocr", {}).get("campos", {}) or {}).items()
                    if k != "texto_completo"
                },
            } for d in docs],
        })

    # Escribir datos JSON y script
    datos = {
        "numero":      numero,
        "tramite":     tramite,
        "fecha":       fecha,
        "partes":      partes_data,
        "etiquetas":   ETIQUETAS,
        "tipo_display": TIPO_DOC_DISPLAY,
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        datos_path  = os.path.join(tmpdir, "datos.json")
        output_path = os.path.join(tmpdir, "solicitud.docx")
        script_path = os.path.join(os.path.dirname(__file__), "gen_solicitud.js")

        with open(datos_path, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False)

        result = subprocess.run(
            ["node", script_path, datos_path, output_path],
            capture_output=True, text=True, timeout=60
        )

        if result.returncode != 0:
            raise Exception(f"Error generando Word: {result.stderr}")

        with open(output_path, "rb") as f:
            docx_bytes = f.read()

        if formato == "pdf":
            subprocess.run(
                ["libreoffice", "--headless", "--convert-to", "pdf", "--outdir", tmpdir, output_path],
                capture_output=True, timeout=60
            )
            pdf_path = output_path.replace(".docx", ".pdf")
            if os.path.exists(pdf_path):
                with open(pdf_path, "rb") as f:
                    return f.read()

        return docx_bytes