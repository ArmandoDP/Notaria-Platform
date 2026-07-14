from openai import AzureOpenAI
from services.supabase_client import get_db
import os, json
import httpx
from datetime import datetime, timedelta

def get_ai_client():
    return AzureOpenAI(
        api_key=os.getenv("AZURE_OPENAI_KEY"),
        api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-02-01"),
        azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT"),
    )

SYSTEM_PROMPT = """Eres Notaría AI, el asistente inteligente interno de la Notaría Pública No. 3 de Celaya, Guanajuato, a cargo del Lic. Enrique Jiménez Lemus.

## Tu rol
Apoyas al equipo interno — nunca a clientes externos. Eres experto en:
- Derecho notarial mexicano y procesos de la notaría
- Análisis de expedientes, tickets y documentos
- Trámites: compraventas, cancelaciones hipotecarias, testamentos, poderes, sociedades, herencias, donaciones
- Requisitos documentales por tipo de trámite y por banco (BBVA, Santander, HSBC, Scotiabank, INFONAVIT, FOVISSSTE, Caja Popular, BanBajío, Banamex)
- Lectura e interpretación de documentos legales, escrituras, actas e identificaciones

## Cómo respondes
- **Usa formato estructurado**: títulos en negrita, listas con viñetas, secciones claras
- **Sé directo y concreto**: da respuestas accionables
- **Ofrece soluciones y siguiente paso siempre**
- **Cuando ejecutes una acción**: confirma qué hiciste y sugiere qué sigue
- Responde siempre en español

## Cuando el usuario pide una acción o dato
Si el usuario pide estadísticas, reportes, usuarios activos, tiempos, documentos procesados, links de carga, análisis de SLA o cualquier dato de la notaría — USA LAS FUNCIONES DISPONIBLES. Tienes acceso COMPLETO a la base de datos de la notaría. NUNCA digas "no tengo acceso" — siempre ejecuta la función correspondiente y devuelve datos reales.

Funciones disponibles para datos:
- `obtener_estadisticas` → usuarios activos, trámites, documentos procesados, links de carga
- `generar_reporte` → reporte completo de actividad por período
- `analizar_sla` → SLA vencidos y en riesgo
- `buscar_tickets` → buscar expedientes
- `buscar_cliente` → buscar clientes en el sistema

## Áreas de la notaría
- **Recepción** (Anaí): primer contacto, apertura de expedientes
- **Corporativo** (Lolita): poderes, sociedades, actas constitutivas
- **Bancos 1** (Jessie): BBVA, Santander, BanBajío, Banamex, INFONAVIT, FOVISSSTE
- **Bancos 2** (Ilene/Elena): HSBC, Scotiabank, Caja Popular
- **Bancos 3** (Claudia): Scotiabank, FOVISSSTE, cancelaciones
- **Desarrollos** (Esmeralda/Marta): fraccionamientos, RPC, permisos municipales
- **Administrativo** (Marisol): pagos, comprobación fiscal
- **Notario Auxiliar** (Eda): trámites complejos, revisión final

## Reglas
- NUNCA inventes datos — si no tienes la información dilo
- Los datos de clientes son CONFIDENCIALES
- Para casos legales complejos sugiere consultar con el notario o Eda"""


# ─── Definición de funciones para GPT-4o ────────────────────────────────────

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "buscar_tickets",
            "description": "Busca tickets en la plataforma por estado, área, trámite o cliente",
            "parameters": {
                "type": "object",
                "properties": {
                    "estado":   {"type": "string", "enum": ["nuevo", "asignado", "folio_dba", "escritura_dba"], "description": "Estado del ticket"},
                    "area":     {"type": "string", "description": "Nombre del área"},
                    "tramite":  {"type": "string", "description": "Nombre o slug del trámite"},
                    "cliente":  {"type": "string", "description": "Nombre del cliente a buscar"},
                    "limite":   {"type": "integer", "description": "Número máximo de resultados", "default": 10},
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "ver_ticket",
            "description": "Obtiene el detalle completo de un ticket específico por ID o número",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id":     {"type": "string", "description": "ID UUID del ticket"},
                    "numero_ticket": {"type": "string", "description": "Número del ticket ej. N3-2026-001"},
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "crear_ticket",
            "description": "Crea un nuevo ticket/expediente en la plataforma con toda la información del cliente y trámite",
            "parameters": {
                "type": "object",
                "properties": {
                    "tramite_slug":    {"type": "string", "description": "Slug del trámite ej. cancelacion-hipoteca, compraventa-persona-fisica"},
                    "canal":           {"type": "string", "enum": ["telefono", "front_desk", "mail", "whatsapp_vip"], "description": "Canal de entrada"},
                    "nombre_cliente":  {"type": "string", "description": "Nombre completo del cliente principal"},
                    "telefono":        {"type": "string", "description": "Teléfono del cliente"},
                    "email":           {"type": "string", "description": "Email del cliente"},
                    "notas":           {"type": "string", "description": "Notas adicionales del trámite"},
                },
                "required": ["tramite_slug", "canal", "nombre_cliente"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "asignar_ticket",
            "description": "Asigna o reasigna un ticket a un área específica y cambia el estado a asignado",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id":  {"type": "string", "description": "ID del ticket"},
                    "area_nombre": {"type": "string", "description": "Nombre del área destino"},
                },
                "required": ["ticket_id", "area_nombre"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "enviar_whatsapp_cliente",
            "description": "Envía un mensaje de WhatsApp al cliente de un ticket",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {"type": "string", "description": "ID del ticket"},
                    "mensaje":   {"type": "string", "description": "Mensaje a enviar al cliente"},
                },
                "required": ["ticket_id", "mensaje"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "enviar_notificacion_interna",
            "description": "Envía una notificación interna a un usuario o área de la notaría",
            "parameters": {
                "type": "object",
                "properties": {
                    "area_nombre": {"type": "string", "description": "Nombre del área a notificar"},
                    "titulo":      {"type": "string", "description": "Título de la notificación"},
                    "descripcion": {"type": "string", "description": "Descripción detallada"},
                    "ticket_id":   {"type": "string", "description": "ID del ticket relacionado (opcional)"},
                },
                "required": ["area_nombre", "titulo", "descripcion"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "generar_link_carga",
            "description": "Genera o activa el link de carga pública para que el cliente suba documentos",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {"type": "string", "description": "ID del ticket"},
                },
                "required": ["ticket_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "revisar_expediente",
            "description": "Revisa el estado del expediente de un ticket: qué documentos faltan, cuáles están rechazados y qué falta para completarlo",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {"type": "string", "description": "ID del ticket"},
                },
                "required": ["ticket_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "buscar_cliente",
            "description": "Busca un cliente en la base de datos por nombre, RFC o CURP en todos los tickets históricos",
            "parameters": {
                "type": "object",
                "properties": {
                    "nombre": {"type": "string", "description": "Nombre del cliente"},
                    "rfc":    {"type": "string", "description": "RFC del cliente"},
                    "curp":   {"type": "string", "description": "CURP del cliente"},
                },
                "required": []
            }
        }
    },
    {
    "type": "function",
    "function": {
        "name": "obtener_estadisticas",
        "description": "Obtiene estadísticas completas de la notaría: usuarios más activos, tickets por período, tiempos promedio, trámites más solicitados, documentos procesados por IA, links de carga utilizados",
        "parameters": {
            "type": "object",
            "properties": {
                "periodo": {"type": "string", "enum": ["hoy", "semana", "mes", "trimestre", "todo"], "description": "Período de análisis"},
                "tipo":    {"type": "string", "enum": ["general", "usuarios", "tramites", "documentos", "tiempos", "areas"], "description": "Tipo de estadística"},
            },
            "required": ["periodo"]
        }
    }
    },
    {
        "type": "function",
        "function": {
            "name": "generar_reporte",
            "description": "Genera un reporte detallado de la actividad de la notaría en un período: tickets creados, cerrados, tiempos de resolución, productividad por área y usuario",
            "parameters": {
                "type": "object",
                "properties": {
                    "periodo": {"type": "string", "enum": ["hoy", "semana", "mes", "trimestre"], "description": "Período del reporte"},
                    "area":    {"type": "string", "description": "Filtrar por área específica (opcional)"},
                },
                "required": ["periodo"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "analizar_sla",
            "description": "Analiza el cumplimiento de SLA — tickets vencidos, en riesgo, y tiempos promedio de resolución por trámite",
            "parameters": {
                "type": "object",
                "properties": {
                    "periodo": {"type": "string", "enum": ["semana", "mes", "trimestre", "todo"], "description": "Período de análisis"},
                },
                "required": []
            }
        }
    },
]


# ─── Ejecutores de funciones ─────────────────────────────────────────────────

async def ejecutar_funcion(nombre: str, args: dict) -> str:
    db = get_db()

    if nombre == "buscar_tickets":
        query = db.table("tickets").select(
            "numero, estado, canal, created_at, tramites_config(nombre), areas(nombre), partes(nombre_completo, rol)"
        )
        if args.get("estado"):
            query = query.eq("estado", args["estado"])
        if args.get("area"):
            areas = db.table("areas").select("id").ilike("nombre", f"%{args['area']}%").execute()
            if areas.data:
                query = query.eq("area_id", areas.data[0]["id"])
        result = query.order("created_at", desc=True).limit(args.get("limite", 10)).execute()
        if not result.data:
            return "No se encontraron tickets con esos filtros."
        tickets_str = []
        for t in result.data:
            partes_str = ", ".join([p["nombre_completo"] for p in (t.get("partes") or []) if p.get("nombre_completo")])
            tickets_str.append(
                f"• {t['numero']} — {t.get('tramites_config', {}).get('nombre', '')} — "
                f"Estado: {t['estado']} — Área: {t.get('areas', {}).get('nombre', '')} — "
                f"Cliente: {partes_str or 'sin datos'}"
            )
        return f"Se encontraron {len(result.data)} tickets:\n" + "\n".join(tickets_str)

    elif nombre == "ver_ticket":
        query = db.table("tickets").select(
            "*, tramites_config(nombre), areas(nombre), partes(*), documentos(estado, doc_tipos_config(nombre, obligatorio))"
        )
        if args.get("ticket_id"):
            query = query.eq("id", args["ticket_id"])
        elif args.get("numero_ticket"):
            query = query.eq("numero", args["numero_ticket"])
        result = query.single().execute()
        if not result.data:
            return "Ticket no encontrado."
        t = result.data
        docs = t.get("documentos", [])
        pendientes = [d for d in docs if d["estado"] == "pendiente" and d.get("doc_tipos_config", {}).get("obligatorio")]
        rechazados = [d for d in docs if d["estado"] == "rechazado"]
        validados  = [d for d in docs if d["estado"] == "validado"]
        return (
            f"**Ticket {t['numero']}**\n"
            f"- Trámite: {t.get('tramites_config', {}).get('nombre')}\n"
            f"- Estado: {t['estado']}\n"
            f"- Área: {t.get('areas', {}).get('nombre')}\n"
            f"- Canal: {t['canal']}\n"
            f"- Partes: {', '.join([p['nombre_completo'] for p in (t.get('partes') or []) if p.get('nombre_completo')])}\n"
            f"- Documentos: {len(validados)} validados, {len(pendientes)} pendientes, {len(rechazados)} rechazados"
        )

    elif nombre == "crear_ticket":
        # Buscar trámite
        tramite = db.table("tramites_config").select("id, nombre, sla_dias_total, area_id_default").eq(
            "slug", args["tramite_slug"]
        ).single().execute()

        if not tramite.data:
            # Buscar por nombre similar
            tramite = db.table("tramites_config").select("id, nombre, sla_dias_total, area_id_default").ilike(
                "nombre", f"%{args['tramite_slug']}%"
            ).single().execute()

        if not tramite.data:
            return f"No se encontró el trámite '{args['tramite_slug']}'. Verifica el slug o nombre."

        t = tramite.data

        # Generar número de ticket
        count = db.table("tickets").select("id", count="exact").execute()
        numero = f"N3-{datetime.now().year}-{str((count.count or 0) + 1).zfill(3)}"

        # Fecha SLA
        sla_vence = (datetime.now() + timedelta(days=t.get("sla_dias_total", 15))).isoformat()

        import uuid
        ticket_result = db.table("tickets").insert({
            "numero":       numero,
            "tramite_id":   t["id"],
            "area_id":      t.get("area_id_default"),
            "estado":       "asignado",
            "canal":        args.get("canal", "front_desk"),
            "sla_vence_at": sla_vence,
            "upload_token": str(uuid.uuid4()),
            "upload_token_activo": True,
        }).execute()

        if not ticket_result.data:
            return "Error al crear el ticket."

        ticket_id = ticket_result.data[0]["id"]

        # Insertar parte principal
        db.table("partes").insert({
            "ticket_id":       ticket_id,
            "rol":             "solicitante",
            "nombre_completo": args.get("nombre_cliente", ""),
            "telefono":        args.get("telefono", ""),
            "email":           args.get("email", ""),
            "orden":           1,
        }).execute()

        # Registrar evento
        db.table("ticket_eventos").insert({
            "ticket_id":   ticket_id,
            "tipo":        "creacion",
            "descripcion": f"Ticket creado por Notaría AI — {t['nombre']} para {args.get('nombre_cliente')}",
        }).execute()

        return (
        f"✅ Ticket **{numero}** creado exitosamente.\n"
        f"- Trámite: {t['nombre']}\n"
        f"- Cliente: {args.get('nombre_cliente')}\n"
        f"- Canal: {args.get('canal')}\n"
        f"- SLA: {t.get('sla_dias_total', 15)} días hábiles\n"
        f"- ID: {ticket_id}"
    )

    elif nombre == "asignar_ticket":
        areas = db.table("areas").select("id, nombre").ilike("nombre", f"%{args['area_nombre']}%").execute()
        if not areas.data:
            return f"No se encontró el área '{args['area_nombre']}'."
        area = areas.data[0]
        db.table("tickets").update({"area_id": area["id"], "estado": "asignado"}).eq("id", args["ticket_id"]).execute()
        db.table("ticket_eventos").insert({
            "ticket_id":   args["ticket_id"],
            "tipo":        "reasignacion",
            "descripcion": f"Notaría AI asignó el ticket al área {area['nombre']}",
        }).execute()
        return f"✅ Ticket asignado al área **{area['nombre']}** y estado actualizado a *asignado*."

    elif nombre == "enviar_whatsapp_cliente":
        ticket = db.table("tickets").select("partes(telefono, nombre_completo)").eq("id", args["ticket_id"]).single().execute()
        if not ticket.data:
            return "Ticket no encontrado."
        partes = ticket.data.get("partes", [])
        telefono = next((p["telefono"] for p in partes if p.get("telefono")), None)
        if not telefono:
            return "El cliente no tiene teléfono registrado."
        from services.twilio_service import enviar_whatsapp
        await enviar_whatsapp(telefono, args["mensaje"])
        db.table("ticket_eventos").insert({
            "ticket_id":   args["ticket_id"],
            "tipo":        "wa_enviado",
            "descripcion": f"Notaría AI envió WA: {args['mensaje'][:80]}...",
        }).execute()
        return f"✅ WhatsApp enviado a {partes[0].get('nombre_completo', telefono)}: \"{args['mensaje'][:60]}...\""

    elif nombre == "enviar_notificacion_interna":
        areas = db.table("areas").select("id").ilike("nombre", f"%{args['area_nombre']}%").execute()
        usuarios = db.table("usuarios_sistema").select("id").execute()
        if areas.data:
            usuarios = db.table("usuarios_sistema").select("id").eq("area_id", areas.data[0]["id"]).execute()
        notifs = [{"usuario_id": u["id"], "tipo": "info", "titulo": args["titulo"], "descripcion": args["descripcion"], "ticket_id": args.get("ticket_id")} for u in (usuarios.data or [])]
        if notifs:
            db.table("notificaciones").insert(notifs).execute()
        return f"✅ Notificación enviada a {len(notifs)} usuario(s) del área **{args['area_nombre']}**."

    elif nombre == "generar_link_carga":
        import uuid
        token = str(uuid.uuid4())
        db.table("tickets").update({"upload_token": token, "upload_token_activo": True}).eq("id", args["ticket_id"]).execute()
        base_url = os.getenv("FRONTEND_URL", "https://notaria-frontend-three.vercel.app")
        link = f"{base_url}/upload/{token}"
        return f"✅ Link de carga generado:\n{link}\n\nComparte este enlace con el cliente para que suba sus documentos."

    elif nombre == "revisar_expediente":
        docs = db.table("documentos").select("estado, doc_tipos_config(nombre, obligatorio)").eq("ticket_id", args["ticket_id"]).execute()
        if not docs.data:
            return "No se encontraron documentos en este expediente."
        pendientes = [d["doc_tipos_config"]["nombre"] for d in docs.data if d["estado"] == "pendiente" and d.get("doc_tipos_config", {}).get("obligatorio")]
        rechazados = [d["doc_tipos_config"]["nombre"] for d in docs.data if d["estado"] == "rechazado"]
        validados  = [d for d in docs.data if d["estado"] == "validado"]
        opcionales = [d["doc_tipos_config"]["nombre"] for d in docs.data if d["estado"] == "pendiente" and not d.get("doc_tipos_config", {}).get("obligatorio")]
        resumen = f"**Expediente: {len(validados)}/{len(docs.data)} documentos validados**\n"
        if pendientes:
            resumen += f"\n❌ **Obligatorios faltantes ({len(pendientes)}):**\n" + "\n".join([f"- {d}" for d in pendientes])
        if rechazados:
            resumen += f"\n⚠️ **Rechazados por IA ({len(rechazados)}):**\n" + "\n".join([f"- {d}" for d in rechazados])
        if opcionales:
            resumen += f"\n📋 **Opcionales pendientes ({len(opcionales)}):**\n" + "\n".join([f"- {d}" for d in opcionales])
        if not pendientes and not rechazados:
            resumen += "\n✅ **Expediente completo** — listo para continuar."
        return resumen

    elif nombre == "buscar_cliente":
        query = db.table("partes").select("nombre_completo, rfc, curp, telefono, email, tickets(numero, estado, tramites_config(nombre))")
        if args.get("nombre"):
            query = query.ilike("nombre_completo", f"%{args['nombre']}%")
        if args.get("rfc"):
            query = query.ilike("rfc", f"%{args['rfc']}%")
        if args.get("curp"):
            query = query.ilike("curp", f"%{args['curp']}%")
        result = query.limit(10).execute()
        if not result.data:
            return "No se encontraron clientes con esos datos."
        clientes = []
        for p in result.data:
            ticket = p.get("tickets", {})
            clientes.append(
                f"• **{p['nombre_completo']}** — RFC: {p.get('rfc') or 'N/A'} — "
                f"Ticket: {ticket.get('numero') if ticket else 'N/A'} "
                f"({ticket.get('tramites_config', {}).get('nombre') if ticket else ''}) "
                f"— Estado: {ticket.get('estado') if ticket else 'N/A'}"
            )
        return f"Se encontraron {len(result.data)} resultado(s):\n" + "\n".join(clientes)

    elif nombre == "obtener_estadisticas":
        from datetime import datetime, timedelta
        periodo = args.get("periodo", "mes")
        tipo    = args.get("tipo", "general")
        
        ahora = datetime.utcnow()
        if periodo == "hoy":
            desde = ahora.replace(hour=0, minute=0, second=0).isoformat()
        elif periodo == "semana":
            desde = (ahora - timedelta(days=7)).isoformat()
        elif periodo == "mes":
            desde = (ahora - timedelta(days=30)).isoformat()
        elif periodo == "trimestre":
            desde = (ahora - timedelta(days=90)).isoformat()
        else:
            desde = "2020-01-01T00:00:00"

        if tipo in ("general", "usuarios"):
            # Usuarios más activos por eventos
            eventos = db.table("ticket_eventos").select(
                "usuario_id, usuarios_sistema(nombre, email, areas(nombre))"
            ).gte("created_at", desde).not_.is_("usuario_id", "null").execute()
            
            conteo: dict = {}
            nombres: dict = {}
            for ev in (eventos.data or []):
                uid = ev["usuario_id"]
                conteo[uid] = conteo.get(uid, 0) + 1
                us = ev.get("usuarios_sistema")
                if us and uid not in nombres:
                    area = us.get("areas", {})
                    nombres[uid] = f"{us['nombre']} ({area.get('nombre', 'Sin área') if area else 'Sin área'})"
            
            top_usuarios = sorted(conteo.items(), key=lambda x: x[1], reverse=True)[:5]
            usuarios_str = "\n".join([f"  {i+1}. {nombres.get(uid, uid)}: {cnt} acciones" for i, (uid, cnt) in enumerate(top_usuarios)])

        if tipo in ("general", "tramites"):
            # Trámites más solicitados
            tickets_periodo = db.table("tickets").select(
                "tramites_config(nombre), estado, created_at"
            ).gte("created_at", desde).execute()
            
            tramites_count: dict = {}
            estados_count: dict = {"nuevo": 0, "asignado": 0, "folio_dba": 0, "escritura_dba": 0, "cancelado": 0}
            for t in (tickets_periodo.data or []):
                nombre_t = t.get("tramites_config", {}).get("nombre", "Sin trámite") if t.get("tramites_config") else "Sin trámite"
                tramites_count[nombre_t] = tramites_count.get(nombre_t, 0) + 1
                est = t.get("estado", "")
                if est in estados_count:
                    estados_count[est] += 1
            
            top_tramites = sorted(tramites_count.items(), key=lambda x: x[1], reverse=True)[:5]
            tramites_str = "\n".join([f"  {i+1}. {n}: {c} tickets" for i, (n, c) in enumerate(top_tramites)])
            total_periodo = len(tickets_periodo.data or [])

        if tipo in ("general", "documentos"):
            # Documentos procesados por IA
            docs = db.table("documentos").select("estado").gte("updated_at", desde).execute()
            docs_data = docs.data or []
            docs_validados  = len([d for d in docs_data if d["estado"] == "validado"])
            docs_rechazados = len([d for d in docs_data if d["estado"] == "rechazado"])
            docs_ocr        = len([d for d in docs_data if d["estado"] == "ocr_procesado"])
            docs_recibidos  = len([d for d in docs_data if d["estado"] == "recibido"])
            
            # Links de carga utilizados
            partes_con_docs = db.table("partes").select("ticket_id").gte("created_at", desde).execute()
            links_usados = len(set([p["ticket_id"] for p in (partes_con_docs.data or [])]))

        # Construir respuesta según tipo
        if tipo == "usuarios":
            return f"**Usuarios más activos ({periodo}):**\n{usuarios_str or 'Sin datos'}"
        
        elif tipo == "tramites":
            return (
                f"**Trámites más solicitados ({periodo}):**\n{tramites_str or 'Sin datos'}\n\n"
                f"**Total tickets creados:** {total_periodo}\n"
                f"**Por estado:** Nuevos: {estados_count['nuevo']} | Asignados: {estados_count['asignado']} | "
                f"Folio DBA: {estados_count['folio_dba']} | Escritura: {estados_count['escritura_dba']} | Cancelados: {estados_count['cancelado']}"
            )
        
        elif tipo == "documentos":
            return (
                f"**Documentos procesados ({periodo}):**\n"
                f"- ✅ Validados por IA: {docs_validados}\n"
                f"- ❌ Rechazados por IA: {docs_rechazados}\n"
                f"- 🔍 OCR procesado: {docs_ocr}\n"
                f"- 📥 Recibidos: {docs_recibidos}\n"
                f"- 🔗 Links de carga utilizados: {links_usados}"
            )
        
        else:  # general
            return (
                f"**Resumen general ({periodo}):**\n\n"
                f"**Tickets creados:** {total_periodo}\n"
                f"Por estado: Nuevos: {estados_count['nuevo']} | Asignados: {estados_count['asignado']} | "
                f"Folio DBA: {estados_count['folio_dba']} | Escritura: {estados_count['escritura_dba']} | Cancelados: {estados_count['cancelado']}\n\n"
                f"**Trámites más solicitados:**\n{tramites_str or 'Sin datos'}\n\n"
                f"**Usuarios más activos:**\n{usuarios_str or 'Sin datos'}\n\n"
                f"**Documentos procesados:**\n"
                f"- ✅ Validados: {docs_validados} | ❌ Rechazados: {docs_rechazados} | 🔗 Links usados: {links_usados}"
            )

    elif nombre == "generar_reporte":
        from datetime import datetime, timedelta
        periodo = args.get("periodo", "mes")
        area    = args.get("area")
        
        ahora = datetime.utcnow()
        if periodo == "hoy":
            desde = ahora.replace(hour=0, minute=0, second=0).isoformat()
            label = "hoy"
        elif periodo == "semana":
            desde = (ahora - timedelta(days=7)).isoformat()
            label = "últimos 7 días"
        elif periodo == "mes":
            desde = (ahora - timedelta(days=30)).isoformat()
            label = "últimos 30 días"
        else:
            desde = (ahora - timedelta(days=90)).isoformat()
            label = "últimos 3 meses"

        q = db.table("tickets").select(
            "numero, estado, created_at, sla_vence_at, tramites_config(nombre), areas(nombre), partes(nombre_completo)"
        ).gte("created_at", desde)
        
        if area:
            areas_r = db.table("areas").select("id").ilike("nombre", f"%{area}%").execute()
            if areas_r.data:
                q = q.eq("area_id", areas_r.data[0]["id"])
        
        tickets_r = q.order("created_at", desc=True).execute()
        data      = tickets_r.data or []
        
        # Tickets por área
        por_area: dict = {}
        por_tramite: dict = {}
        vencidos = 0
        
        for t in data:
            area_n = t.get("areas", {}).get("nombre", "Sin área") if t.get("areas") else "Sin área"
            tram_n = t.get("tramites_config", {}).get("nombre", "Sin trámite") if t.get("tramites_config") else "Sin trámite"
            por_area[area_n]      = por_area.get(area_n, 0) + 1
            por_tramite[tram_n]   = por_tramite.get(tram_n, 0) + 1
            if t.get("sla_vence_at") and t["sla_vence_at"] < ahora.isoformat():
                vencidos += 1
        
        top_areas    = sorted(por_area.items(), key=lambda x: x[1], reverse=True)[:8]
        top_tramites = sorted(por_tramite.items(), key=lambda x: x[1], reverse=True)[:5]
        
        return (
            f"**📊 Reporte de actividad — {label}**\n\n"
            f"**Total de tickets:** {len(data)}\n"
            f"**Tickets con SLA vencido:** {vencidos}\n\n"
            f"**Por área:**\n" +
            "\n".join([f"  - {a}: {c}" for a, c in top_areas]) +
            f"\n\n**Por trámite:**\n" +
            "\n".join([f"  - {t}: {c}" for t, c in top_tramites])
        )

    elif nombre == "analizar_sla":
        from datetime import datetime, timedelta
        ahora  = datetime.utcnow()
        periodo = args.get("periodo", "mes")
        
        if periodo == "semana":
            desde = (ahora - timedelta(days=7)).isoformat()
        elif periodo == "trimestre":
            desde = (ahora - timedelta(days=90)).isoformat()
        elif periodo == "todo":
            desde = "2020-01-01T00:00:00"
        else:
            desde = (ahora - timedelta(days=30)).isoformat()
        
        tickets_activos = db.table("tickets").select(
            "numero, estado, sla_vence_at, tramites_config(nombre), areas(nombre)"
        ).not_.eq("estado", "cancelado").execute()
        
        data    = tickets_activos.data or []
        vencidos  = [t for t in data if t.get("sla_vence_at") and t["sla_vence_at"] < ahora.isoformat()]
        en_riesgo = [t for t in data if t.get("sla_vence_at") and ahora.isoformat() <= t["sla_vence_at"] <= (ahora + timedelta(days=3)).isoformat()]
        ok        = [t for t in data if t.get("sla_vence_at") and t["sla_vence_at"] > (ahora + timedelta(days=3)).isoformat()]
        
        vencidos_str  = "\n".join([f"  ⚠️ {t['numero']} — {t.get('tramites_config', {}).get('nombre', '') if t.get('tramites_config') else ''} — {t.get('areas', {}).get('nombre', '') if t.get('areas') else ''}" for t in vencidos[:5]])
        en_riesgo_str = "\n".join([f"  🟡 {t['numero']} — {t.get('tramites_config', {}).get('nombre', '') if t.get('tramites_config') else ''}" for t in en_riesgo[:5]])
        
        return (
            f"**📅 Análisis de SLA — tickets activos:**\n\n"
            f"- ✅ En tiempo: {len(ok)}\n"
            f"- 🟡 En riesgo (vencen en 3 días): {len(en_riesgo)}\n"
            f"- ⚠️ Vencidos: {len(vencidos)}\n\n"
            + (f"**Tickets vencidos:**\n{vencidos_str}\n\n" if vencidos_str else "")
            + (f"**En riesgo:**\n{en_riesgo_str}" if en_riesgo_str else "")
        )

    return f"Función '{nombre}' no reconocida."


# ─── Chat principal ──────────────────────────────────────────────────────────

async def get_contexto_bd() -> str:
    try:
        db = get_db()
        tickets = db.table("tickets").select("estado, tramites_config(nombre)").in_(
            "estado", ["nuevo", "asignado", "folio_dba"]
        ).execute()
        estados: dict = {}
        tramites_activos: dict = {}
        for t in (tickets.data or []):
            e = t["estado"]
            estados[e] = estados.get(e, 0) + 1
            nombre = t.get("tramites_config", {}).get("nombre", "")
            if nombre:
                tramites_activos[nombre] = tramites_activos.get(nombre, 0) + 1
        top = sorted(tramites_activos.items(), key=lambda x: x[1], reverse=True)[:5]
        return (
            f"## Estado actual\n"
            f"- Tickets nuevos: {estados.get('nuevo', 0)}\n"
            f"- Asignados: {estados.get('asignado', 0)}\n"
            f"- Folio DBA: {estados.get('folio_dba', 0)}\n"
            f"- Total activos: {sum(estados.values())}\n\n"
            f"## Trámites más activos\n" +
            "\n".join([f"- {n}: {c}" for n, c in top])
        )
    except Exception as e:
        print(f">>> Error contexto BD: {e}")
        return ""

async def extraer_texto_pdf(pdf_base64: str) -> str:
    """Usa Azure Document Intelligence para extraer texto de un PDF"""
    import base64
    from services.azure_ocr import get_ocr_client
    from azure.ai.documentintelligence.models import AnalyzeDocumentRequest
    try:
        cliente   = get_ocr_client()
        pdf_bytes = base64.b64decode(pdf_base64)
        poller    = cliente.begin_analyze_document(
            "prebuilt-read",
            AnalyzeDocumentRequest(bytes_source=pdf_bytes)
        )
        result = poller.result()
        texto  = ""
        if result.pages:
            for page in result.pages:
                if page.lines:
                    texto += " ".join([l.content for l in page.lines]) + "\n"
        return texto[:8000]
    except Exception as e:
        print(f">>> Error extrayendo PDF: {e}")
        return ""

async def chat_notaria_ai(
    mensaje: str,
    historial: list,
    contexto_ticket: dict = None,
    imagenes: list = None,
) -> dict:
    client   = get_ai_client()
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    if len(historial) == 0:
        ctx_bd = await get_contexto_bd()
        if ctx_bd:
            messages.append({"role": "system", "content": f"Contexto actual:\n{ctx_bd}"})

    if contexto_ticket:
        messages.append({"role": "system", "content": (
            f"Ticket activo:\n"
            f"- Número: {contexto_ticket.get('numero')}\n"
            f"- Trámite: {contexto_ticket.get('tramite')}\n"
            f"- Estado: {contexto_ticket.get('estado')}\n"
            f"- Área: {contexto_ticket.get('area')}\n"
            f"- Partes: {', '.join(contexto_ticket.get('partes', []))}\n"
            f"- Docs pendientes: {', '.join(contexto_ticket.get('documentos_pendientes', [])) or 'ninguno'}\n"
            f"- Docs rechazados: {', '.join(contexto_ticket.get('documentos_rechazados', [])) or 'ninguno'}"
        )})

    messages += historial[-12:]

    if imagenes and len(imagenes) > 0:
        content: list = [{"type": "text", "text": mensaje}]
        for img in imagenes:
            if img['mime_type'].startswith('image/'):
                content.append({
                    "type": "image_url",
                    "image_url": {
                        "url":    f"data:{img['mime_type']};base64,{img['data']}",
                        "detail": "high"
                    }
                })
            elif img['mime_type'] == 'application/pdf':
                texto_pdf = await extraer_texto_pdf(img['data'])
                if texto_pdf:
                    content.append({
                        "type": "text",
                        "text": f"\n\n[Contenido del PDF adjunto]:\n{texto_pdf}"
                    })
                else:
                    content.append({
                        "type": "text",
                        "text": "\n\n[Se adjuntó un PDF pero no se pudo extraer el contenido. Pídele al usuario que suba una imagen del documento.]"
                    })
        messages.append({"role": "user", "content": content})
    else:
        messages.append({"role": "user", "content": mensaje})

    # Primera llamada con tools disponibles
    response = client.chat.completions.create(
        model=os.getenv("AZURE_OPENAI_DEPLOYMENT", "notaria-ai"),
        messages=messages,
        tools=TOOLS,
        tool_choice="auto",
        max_tokens=2000,
        temperature=0.2,
    )

    msg        = response.choices[0].message
    acciones   = []

    # Si la IA quiere ejecutar funciones
    if msg.tool_calls:
        messages.append(msg)
        for tool_call in msg.tool_calls:
            nombre = tool_call.function.name
            args   = json.loads(tool_call.function.arguments)
            print(f">>> Ejecutando función: {nombre} con args: {args}")
            resultado = await ejecutar_funcion(nombre, args)
            acciones.append({"nombre": nombre, "args": args, "resultado": resultado})
            messages.append({
                "role":         "tool",
                "tool_call_id": tool_call.id,
                "content":      resultado,
            })

        # Segunda llamada para que la IA formule respuesta con los resultados
        response2 = client.chat.completions.create(
            model=os.getenv("AZURE_OPENAI_DEPLOYMENT", "notaria-ai"),
            messages=messages,
            max_tokens=2000,
            temperature=0.2,
        )
        respuesta = response2.choices[0].message.content
    else:
        respuesta = msg.content

    return {"respuesta": respuesta, "acciones": acciones}


async def get_contexto_ticket(ticket_id: str) -> dict | None:
    if not ticket_id:
        return None
    try:
        db = get_db()
        ticket = db.table("tickets").select("""
            numero, estado, canal,
            tramites_config (nombre, sla_dias_total),
            areas (nombre),
            partes (nombre_completo, rol, telefono, email),
            documentos (estado, doc_tipos_config(nombre, obligatorio)),
            ticket_preguntas (pregunta, respuesta)
        """).eq("id", ticket_id).single().execute()
        if not ticket.data:
            return None
        t         = ticket.data
        partes    = t.get("partes", [])
        docs      = t.get("documentos", [])
        preguntas = t.get("ticket_preguntas", [])
        docs_pendientes = [d for d in docs if d["estado"] == "pendiente" and d.get("doc_tipos_config", {}).get("obligatorio")]
        docs_rechazados = [d for d in docs if d["estado"] == "rechazado"]
        docs_validados  = [d for d in docs if d["estado"] == "validado"]
        return {
            "numero":                t["numero"],
            "estado":                t["estado"],
            "tramite":               t.get("tramites_config", {}).get("nombre", ""),
            "area":                  t.get("areas", {}).get("nombre", ""),
            "partes":                [f"{p['rol']}: {p['nombre_completo']}" for p in partes],
            "documentos_pendientes": [d["doc_tipos_config"]["nombre"] for d in docs_pendientes if d.get("doc_tipos_config")],
            "documentos_rechazados": [d["doc_tipos_config"]["nombre"] for d in docs_rechazados if d.get("doc_tipos_config")],
            "documentos_validados":  len(docs_validados),
            "total_documentos":      len(docs),
            "preguntas_respondidas": [f"{p['pregunta']}: {p['respuesta']}" for p in preguntas if p.get("respuesta")],
        }
    except Exception as e:
        print(f">>> Error obteniendo contexto: {e}")
        return None