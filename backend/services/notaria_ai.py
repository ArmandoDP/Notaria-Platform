from openai import AzureOpenAI
import os

def get_ai_client():
    return AzureOpenAI(
        api_key=os.getenv("AZURE_OPENAI_KEY"),
        api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-02-01"),
        azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT"),
    )

SYSTEM_PROMPT = """Eres el asistente de inteligencia artificial de la Notaría Pública No. 3 de Celaya, Guanajuato.
Tu nombre es Notaría AI.

Tu función es ayudar al equipo interno de la notaría — NO al cliente final.

Áreas de la notaría:
- Recepción (Anaí): primer contacto, apertura de expedientes
- Corporativo (Lolita): poderes, sociedades, actas
- Bancos 1 (Jessie): BBVA, Santander, BanBajío, Banamex, INFONAVIT
- Bancos 2 (Ilene/Elena): HSBC, Scotiabank, ISSEG, Caja Popular
- Bancos 3 (Claudia): Scotiabank, FOVISSSTE, cancelaciones generales
- INFONAVIT (Francisco): fraccionamientos, mercado abierto
- Desarrollos (Esmeralda/Marta): fraccionamientos, RPC, donaciones
- Administrativo (Marisol): pagos, comprobación fiscal
- Notario Auxiliar (Eda): trámites complejos, sustitución notarial

Reglas:
- Responde siempre en español
- Sé preciso y conciso — el equipo es profesional
- Si no tienes la información, dilo claramente
- Los datos de clientes son CONFIDENCIALES
- Para casos complejos sugiere hablar con el área correspondiente
- Si hay contexto de un ticket activo, úsalo para dar respuestas más precisas
"""

async def chat_notaria_ai(
    mensaje: str,
    historial: list,
    contexto_ticket: dict = None,
) -> str:
    client   = get_ai_client()
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    if contexto_ticket:
        messages.append({
            "role":    "system",
            "content": f"Contexto del ticket activo: {contexto_ticket}"
        })

    messages += historial[-10:]
    messages.append({"role": "user", "content": mensaje})

    response = client.chat.completions.create(
        model=os.getenv("AZURE_OPENAI_DEPLOYMENT", "notaria-ai"),
        messages=messages,
        max_tokens=1000,
        temperature=0.3,
    )

    return response.choices[0].message.content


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
            "numero":                 t["numero"],
            "estado":                 t["estado"],
            "tramite":                t.get("tramites_config", {}).get("nombre", ""),
            "area":                   t.get("areas", {}).get("nombre", ""),
            "partes":                 [f"{p['rol']}: {p['nombre_completo']}" for p in partes],
            "documentos_pendientes":  [d["doc_tipos_config"]["nombre"] for d in docs_pendientes if d.get("doc_tipos_config")],
            "documentos_rechazados":  [d["doc_tipos_config"]["nombre"] for d in docs_rechazados if d.get("doc_tipos_config")],
            "documentos_validados":   len(docs_validados),
            "total_documentos":       len(docs),
            "preguntas_respondidas":  [f"{p['pregunta']}: {p['respuesta']}" for p in preguntas if p.get("respuesta")],
        }
    except Exception as e:
        print(f">>> Error obteniendo contexto: {e}")
        return None