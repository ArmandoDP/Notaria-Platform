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

def _get_etiqueta(clave: str) -> str:
    if clave in ETIQUETAS:
        return ETIQUETAS[clave]
    partes = clave.split(".")
    return partes[-1].replace("_", " ").title() if len(partes) > 1 else clave.replace("_", " ").title()


def _format_valor(valor: str, clave: str) -> str:
    if not valor:
        return "—"
    if "fecha" in clave and len(valor) == 10 and "-" in valor:
        try:
            meses = ["enero","febrero","marzo","abril","mayo","junio",
                     "julio","agosto","septiembre","octubre","noviembre","diciembre"]
            d = datetime.strptime(valor, "%Y-%m-%d")
            return f"{d.day} de {meses[d.month-1]} de {d.year}"
        except:
            pass
    if "sexo" in clave:
        return "HOMBRE" if valor.upper() == "H" else "MUJER" if valor.upper() == "M" else valor
    return valor


async def generar_solicitud_parte(
    ticket_id: str,
    parte_id:  Optional[str] = None,
    doc_id:    Optional[str] = None,
    formato:   str = "docx",
) -> bytes:
    from docx import Document
    from docx.shared import Pt, RGBColor, Inches, Cm
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    import io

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

    # Crear documento
    doc = Document()

    # Márgenes
    for section in doc.sections:
        section.top_margin    = Cm(2.5)
        section.bottom_margin = Cm(2.5)
        section.left_margin   = Cm(2.5)
        section.right_margin  = Cm(2.5)

    # Estilos base
    style = doc.styles['Normal']
    style.font.name = 'Arial'
    style.font.size = Pt(10)

    def add_heading(text, level=1, color=(26,26,46)):
        p = doc.add_heading(text, level=level)
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        for run in p.runs:
            run.font.color.rgb = RGBColor(*color)
            run.font.name = 'Arial'
        return p

    def add_campo(etiqueta, valor, critico=False, confianza=1.0):
        baja = confianza < 0.8
        p = doc.add_paragraph()
        # Etiqueta
        run_label = p.add_run(f"{etiqueta}:  ")
        run_label.font.color.rgb = RGBColor(153,153,153)
        run_label.font.size = Pt(9)
        run_label.font.name = 'Arial'
        # Valor
        if not valor:
            valor_display = "—"
            color_valor = RGBColor(153,153,153)
        elif baja:
            valor_display = f"[ REVISAR — confianza {int(confianza*100)}% ]"
            color_valor = RGBColor(184,130,10)
        else:
            valor_display = valor
            color_valor = RGBColor(26,26,46) if critico else RGBColor(51,51,51)
        run_valor = p.add_run(valor_display)
        run_valor.font.color.rgb = color_valor
        run_valor.font.bold = critico and not baja
        run_valor.font.size = Pt(10)
        run_valor.font.name = 'Arial'
        p.paragraph_format.space_before = Pt(2)
        p.paragraph_format.space_after  = Pt(2)
        return p

    def add_separator():
        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(4)
        p.paragraph_format.space_after  = Pt(4)
        return p

    # ── PORTADA ───────────────────────────────────────────────────────────────
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("NOTARÍA PÚBLICA No. 3")
    run.font.size = Pt(18)
    run.font.bold = True
    run.font.name = 'Arial'
    run.font.color.rgb = RGBColor(26,26,46)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("CELAYA, GUANAJUATO")
    run.font.size = Pt(11)
    run.font.name = 'Arial'
    run.font.color.rgb = RGBColor(153,153,153)

    doc.add_paragraph()

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run("SOLICITUD DE TRÁMITE")
    run.font.size = Pt(16)
    run.font.bold = True
    run.font.name = 'Arial'
    run.font.color.rgb = RGBColor(184,130,10)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(tramite.upper())
    run.font.size = Pt(12)
    run.font.name = 'Arial'
    run.font.color.rgb = RGBColor(100,100,100)

    doc.add_paragraph()

    # Datos del expediente
    p = doc.add_paragraph()
    run = p.add_run(f"Folio interno:     {numero}")
    run.font.name = 'Courier New'
    run.font.size = Pt(10)

    p = doc.add_paragraph()
    run = p.add_run(f"Fecha de emisión:  {fecha}")
    run.font.name = 'Courier New'
    run.font.size = Pt(10)

    doc.add_paragraph()

    p = doc.add_paragraph()
    run = p.add_run("Este documento contiene la transcripción estructurada de los datos extraídos por Inteligencia Artificial de los documentos de identidad y legales de las partes que intervienen en el trámite.")
    run.font.size = Pt(9)
    run.font.italic = True
    run.font.color.rgb = RGBColor(153,153,153)
    run.font.name = 'Arial'

    # ── PARTES ────────────────────────────────────────────────────────────────
    for parte in partes:
        doc.add_page_break()

        # Título de la parte
        rol_display    = (parte.get("rol") or "PARTE").upper().replace("_", " ")
        nombre_display = (parte.get("nombre_completo") or "Sin nombre").upper()

        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(rol_display)
        run.font.size = Pt(14)
        run.font.bold = True
        run.font.name = 'Arial'
        run.font.color.rgb = RGBColor(184,130,10)

        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(nombre_display)
        run.font.size = Pt(16)
        run.font.bold = True
        run.font.name = 'Arial'
        run.font.color.rgb = RGBColor(26,26,46)

        doc.add_paragraph()

        # Obtener documentos
        q = db.table("documentos").select(
            "id, estado, datos_ocr, doc_tipos_config(nombre)"
        ).eq("parte_id", parte["id"])
        if doc_id:
            q = q.eq("id", doc_id)
        docs = q.execute().data or []

        if not docs:
            p = doc.add_paragraph()
            run = p.add_run("[ SIN DOCUMENTOS CARGADOS ]")
            run.font.italic = True
            run.font.color.rgb = RGBColor(153,153,153)
            run.font.name = 'Arial'

        for d in docs:
            ocr       = d.get("datos_ocr") or {}
            campos    = ocr.get("campos") or {}
            tipo_doc  = ocr.get("tipo_doc", "default")
            vigente   = ocr.get("vigente", True)
            mensaje_ia = ocr.get("mensaje_ia", "")
            nombre_doc = (d.get("doc_tipos_config") or {}).get("nombre") or TIPO_DOC_DISPLAY.get(tipo_doc, "DOCUMENTO")

            # Header documento
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(12)
            run = p.add_run(nombre_doc.upper())
            run.font.size  = Pt(11)
            run.font.bold  = True
            run.font.name  = 'Arial'
            run.font.color.rgb = RGBColor(24,95,165)

            # Línea separadora
            p.paragraph_format.border_bottom = True

            # Alerta vencido
            if not vigente:
                p = doc.add_paragraph()
                run = p.add_run(f"⚠ DOCUMENTO VENCIDO — {mensaje_ia}")
                run.font.bold  = True
                run.font.color.rgb = RGBColor(226,75,74)
                run.font.name  = 'Arial'
                run.font.size  = Pt(9)

            # Campos
            campos_validos = {k: v for k, v in campos.items() if k != "texto_completo" and isinstance(v, dict) and v.get("valor")}

            if not campos_validos:
                p = doc.add_paragraph()
                run = p.add_run("[ PENDIENTE DE CARGA O SIN DATOS EXTRAÍDOS ]")
                run.font.italic = True
                run.font.color.rgb = RGBColor(153,153,153)
                run.font.name = 'Arial'
                run.font.size = Pt(9)
            else:
                for clave, campo in campos_validos.items():
                    etiqueta  = _get_etiqueta(clave)
                    valor     = _format_valor(campo.get("valor", ""), clave)
                    critico   = campo.get("critico", False)
                    confianza = campo.get("confianza", 1.0)
                    add_campo(etiqueta, valor, critico, confianza)

            # Campos críticos faltantes
            faltantes = [k for k, v in campos.items() if isinstance(v, dict) and not v.get("valor") and v.get("critico")]
            if faltantes:
                doc.add_paragraph()
                p = doc.add_paragraph()
                run = p.add_run("Campos críticos no encontrados:")
                run.font.bold = True
                run.font.color.rgb = RGBColor(226,75,74)
                run.font.size = Pt(9)
                run.font.name = 'Arial'
                for f in faltantes:
                    p = doc.add_paragraph(f"  • {_get_etiqueta(f)}", style='List Bullet')
                    for run in p.runs:
                        run.font.color.rgb = RGBColor(226,75,74)
                        run.font.size = Pt(9)
                        run.font.name = 'Arial'

            add_separator()

        # Control de integridad
        validados  = len([d for d in docs if (d.get("datos_ocr") or {}).get("estado_ia") == "validado"])
        revision   = len([d for d in docs if (d.get("datos_ocr") or {}).get("estado_ia") == "revision_requerida"])
        rechazados = len([d for d in docs if (d.get("datos_ocr") or {}).get("estado_ia") == "rechazado"])
        total_campos = sum(len([k for k,v in (d.get("datos_ocr") or {}).get("campos", {}).items() if k != "texto_completo"]) for d in docs)
        baja_camps   = sum(len([v for v in (d.get("datos_ocr") or {}).get("campos", {}).values() if isinstance(v, dict) and v.get("confianza", 1) < 0.8 and v.get("valor")]) for d in docs)

        if rechazados > 0:
            estatus_parte = "INCOMPLETA"
            color_estatus = RGBColor(226,75,74)
        elif revision > 0:
            estatus_parte = "EN REVISIÓN"
            color_estatus = RGBColor(184,130,10)
        elif validados == len(docs) and len(docs) > 0:
            estatus_parte = "COMPLETA"
            color_estatus = RGBColor(6,95,70)
        else:
            estatus_parte = "EN PROCESO"
            color_estatus = RGBColor(24,95,165)

        doc.add_paragraph()
        lineas_integridad = [
            f"── CONTROL DE INTEGRIDAD ──────────────────────────────",
            f"Documentos cargados:        {len(docs)}",
            f"Documentos validados:       {validados}",
            f"En revisión:                {revision}",
            f"Rechazados:                 {rechazados}",
            f"Campos extraídos:           {total_campos}",
            f"Campos confianza baja:      {baja_camps}",
        ]
        for linea in lineas_integridad:
            p = doc.add_paragraph()
            run = p.add_run(linea)
            run.font.name = 'Courier New'
            run.font.size = Pt(9)
            run.font.color.rgb = RGBColor(100,100,100)
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after  = Pt(1)

        p = doc.add_paragraph()
        run = p.add_run(f"Estatus de la parte:        {estatus_parte}")
        run.font.name  = 'Courier New'
        run.font.size  = Pt(9)
        run.font.bold  = True
        run.font.color.rgb = color_estatus

    # Guardar
    buffer = io.BytesIO()
    doc.save(buffer)
    buffer.seek(0)
    docx_bytes = buffer.read()

    if formato == "pdf":
        # Convertir con LibreOffice si está disponible
        try:
            import tempfile, subprocess
            with tempfile.TemporaryDirectory() as tmpdir:
                docx_path = os.path.join(tmpdir, "solicitud.docx")
                pdf_path  = os.path.join(tmpdir, "solicitud.pdf")
                with open(docx_path, "wb") as f:
                    f.write(docx_bytes)
                subprocess.run(
                    ["libreoffice", "--headless", "--convert-to", "pdf", "--outdir", tmpdir, docx_path],
                    capture_output=True, timeout=60
                )
                if os.path.exists(pdf_path):
                    with open(pdf_path, "rb") as f:
                        return f.read()
        except:
            pass
        return docx_bytes  # fallback

    return docx_bytes