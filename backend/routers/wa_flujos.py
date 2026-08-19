"""
wa_flujos.py — Flujos del bot de WhatsApp
Recorrido A, B (con subflujo de cancelación) y C
"""
from services.supabase_client import get_db
from .wa_state import set_estado, fin_estado, inactivar_estado
from .wa_constants import (
    MENU_TEXTO, TEXTO_ASESOR, TEXTO_NO_ENTENDI,
    MENU_OPCIONES, CHECKLISTS
)
from .wa_helpers   import (
    es_si, es_no, es_valido_sino,
    validar_nombre, validar_telefono,
    validar_correo, es_sin_correo,
    _crear_ticket_desde_bot,
)


def _msg_confirmacion(tramite: str, nombre: str, telefono: str, correo: str, parte_label: str = "") -> str:
    correo_str = correo if correo else "Sin correo"
    nombre_str = f"{nombre} _{parte_label}_" if parte_label else nombre
    return (
        f"Tu solicitud fue recibida ✅\n\n"
        f"📋 Trámite: {tramite}\n"
        f"👤 Nombre: {nombre_str}\n"
        f"📞 Teléfono: {telefono}\n"
        f"📧 Correo: {correo_str}\n\n"
        f"Te compartimos el checklist de la documentación requerida, "
        f"un asesor te contactará para continuar.\n\n"
        f"*Notaría Pública No. 3 — Celaya, Gto.*"
    )


async def procesar_mensaje(telefono: str, msg: str, estado: dict) -> str:
    paso = estado.get("paso", "inicio")
    msg_strip = msg.strip()

    # Si está inactivo — la notaría atiende manualmente, sin respuesta del bot
    if paso == "inactivo":
        return ""

    if msg_strip.lower() in ("nuevo", "new"):
        set_estado(telefono, {"paso": "menu"})
        return MENU_TEXTO

    if msg_strip.lower() in ("asesor", "ayuda", "help"):
        inactivar_estado(telefono)
        return TEXTO_ASESOR

    # Si el cliente escribe palabras clave — resetear al menú
    if msg_strip.lower() in ("menu", "inicio", "hola", "hi", "buenas", "buenos dias", "buenas tardes"):
        set_estado(telefono, {"paso": "menu"})
        return MENU_TEXTO

    # Inicio o fin — mostrar menú
    if paso in ("inicio"):
        set_estado(telefono, {"paso": "menu"})
        return MENU_TEXTO

    if paso == "fin":
        # Buscar si tiene ticket vinculado
        db = get_db()
        conv = db.table("conversaciones_wa").select(
            "ticket_id, tickets(numero)"
        ).eq("telefono", telefono).eq("activa", True).limit(1).execute()
        
        numero_ticket = None
        if conv.data and conv.data[0].get("tickets"):
            numero_ticket = conv.data[0]["tickets"].get("numero")

        if numero_ticket:
            set_estado(telefono, {"paso": "fin"})
            return (
                f"Hola 👋\n\n"
                f"Tu solicitud *{numero_ticket}* está siendo atendida por nuestro equipo.\n\n"
                f"¿En qué más te podemos ayudar?\n\n"
                f"• Escribe *nuevo* para hacer otra solicitud\n"
                f"• Escribe *asesor* para hablar directamente con alguien 👤"
            )
        
        set_estado(telefono, {"paso": "menu"})
        return MENU_TEXTO

    # Menú — procesar opción
    if paso == "menu":
        opcion = msg_strip
        # ... resto del código del menú

        if opcion == "0":
            print(f">>> Cliente eligió opción 0 — iniciando notificación urgente")
            inactivar_estado(telefono)
            try:
                from services.supabase_client import get_db
                db = get_db()
                recepcion = db.table("areas").select("id").eq("nombre", "Recepción").single().execute()
                if recepcion.data:
                    usuarios = db.table("usuarios_sistema").select("id").eq(
                        "area_id", recepcion.data["id"]
                    ).eq("activo", True).execute().data or []
                    print(f">>> Usuarios a notificar: {len(usuarios)}")
                    notifs_urgentes = [{
                        "usuario_id":  u["id"],
                        "tipo":        "asesor_urgente",
                        "titulo":      "🚨 Cliente solicita asesor — URGENTE",
                        "descripcion": f"{telefono} solicita hablar con un asesor directamente",
                        "ticket_id":   None,
                    } for u in usuarios]
                    if notifs_urgentes:
                        db.table("notificaciones").insert(notifs_urgentes).execute()
                        print(f">>> Notificación urgente insertada para {len(notifs_urgentes)} usuarios")
            except Exception as e:
                print(f">>> Error notificando asesor urgente: {e}")
            return TEXTO_ASESOR

        if opcion == "6":
            set_estado(telefono, {"paso": "descripcion_otro"})
            return (
                "Con gusto te ayudamos con cualquier trámite notarial. 😊\n\n"
                "Para iniciar tu solicitud necesitamos algunos datos.\n"
                "¿Puedes describirnos brevemente qué necesitas?\n\n"
                "_No te preocupes si no sabes el nombre exacto, nuestro equipo te orientará._"
            )

        if opcion in ("1", "2", "3", "4", "5"):
            tramites_map = {
                "1": "Cancelación de hipoteca",
                "2": "Compraventa de inmueble",
                "3": "Testamento",
                "4": "Poder notarial",
                "5": "Copias certificadas o Testimonio",
            }
            tramite = tramites_map[opcion]

            if opcion == "1":
                # Cancelación — flujo especial con preguntas SI/NO
                set_estado(telefono, {"paso": "cancelacion_nombre", "tramite": tramite})
                return (
                    "Perfecto. Para iniciar tu solicitud de cancelación de hipoteca "
                    "necesitamos algunos datos.\n\n¿Cuál es tu nombre y apellido?"
                )
            else:
                set_estado(telefono, {"paso": "nombre", "tramite": tramite})
                return "Perfecto. Para iniciar tu solicitud necesitamos algunos datos.\n\n¿Cuál es tu nombre y apellido?"

        # Opción inválida
        return f"Por favor elige una opción válida del menú (0-6).\n\n{MENU_TEXTO}"

    # ── RECORRIDO B — FLUJO GENERAL (opciones 2,3,4,5) ───────────────────────

    if paso == "nombre":
        if not validar_nombre(msg):
            return (
                "Por favor escribe tu nombre completo (nombre y apellido) 😊\n"
                "Ejemplo: *Juan García López*"
            )
        nombre = msg.strip()
        set_estado(telefono, {**estado, "paso": "telefono", "nombre": nombre})
        return f"Gracias {nombre.split()[0]} 😊\n¿A qué número de teléfono podemos contactarte?\nEj: 461 123 4567"

    if paso == "telefono":
        if not validar_telefono(msg):
            return (
                "Por favor escribe un número de teléfono válido de 10 dígitos 📞\n"
                "Ejemplo: *461 123 4567*"
            )
        set_estado(telefono, {**estado, "paso": "correo", "telefono_contacto": msg.strip()})
        return "¿Cuál es tu correo electrónico?\n\n_Si no tienes correo escribe: *sin correo*_"

    if paso == "correo":
        msg_limpio   = msg.strip().lower()
        sin_correo   = es_sin_correo(msg_limpio)
        correo_valido = validar_correo(msg_limpio) if not sin_correo else True

        if not correo_valido:
            return (
                "Por favor escribe un correo válido 📧\n"
                "Ejemplo: *juan@gmail.com*\n\n"
                "_Si no tienes correo escribe: *sin correo*_"
            )

        correo_final = "" if sin_correo else msg_limpio
        tramite      = estado.get("tramite", "")

        # Compraventa — preguntar si es comprador o vendedor
        if tramite == "Compraventa de inmueble":
            set_estado(telefono, {**estado, "paso": "compraventa_parte", "correo": correo_final})
            return (
                "Una última pregunta 😊\n\n"
                "¿Eres el *COMPRADOR* o el *VENDEDOR* del inmueble?\n\n"
                "1️⃣ Comprador\n"
                "2️⃣ Vendedor"
            )

        # Resto de trámites — crear ticket directo
        nombre_completo = estado.get("nombre", "").strip()
        tel_contacto    = estado.get("telefono_contacto", "")

        inactivar_estado(telefono)
        try:
            await _crear_ticket_desde_bot(
                tramite_nombre=tramite,
                nombre=nombre_completo,
                telefono=tel_contacto,
                correo=correo_final,
                canal="whatsapp",
                wa_from=telefono,
            )
        except Exception as e:
            print(f">>> Error creando ticket: {e}")

        checklist    = CHECKLISTS.get(tramite, "")
        confirmacion = _msg_confirmacion(tramite, nombre_completo, tel_contacto, correo_final)
        return confirmacion + (f"\n\n{checklist}" if checklist else "")

    if paso == "compraventa_parte":
        opcion = msg.strip()
        if opcion == "1":
            rol_cliente = "comprador"
            parte_label = "Comprador"
        elif opcion == "2":
            rol_cliente = "Vendedor"
            parte_label = "Vendedor"
        else:
            return (
                "Por favor responde *1* para Comprador o *2* para Vendedor 😊\n\n"
                "1️⃣ Comprador\n"
                "2️⃣ Vendedor"
            )

        nombre_completo = estado.get("nombre", "").strip()
        correo_final    = estado.get("correo", "")
        tel_contacto    = estado.get("telefono_contacto", "")

        inactivar_estado(telefono)
        try:
            await _crear_ticket_desde_bot(
                tramite_nombre="Compraventa de inmueble",
                nombre=nombre_completo,
                telefono=tel_contacto,
                correo=correo_final,
                canal="whatsapp",
                wa_from=telefono,
                rol_override=rol_cliente,
            )
        except Exception as e:
            print(f">>> Error creando ticket compraventa: {e}")

        checklist    = CHECKLISTS.get("Compraventa de inmueble", "")
        confirmacion = _msg_confirmacion("Compraventa de inmueble", nombre_completo, tel_contacto, correo_final, parte_label)
        return confirmacion + (f"\n\n{checklist}" if checklist else "")

    # ── RECORRIDO A — CANCELACIÓN DE HIPOTECA ─────────────────────────────────

    if paso == "cancelacion_nombre":
        if not validar_nombre(msg):
            return (
                "Por favor escribe tu nombre completo (nombre y apellido) 😊\n"
                "Ejemplo: *Juan García López*"
            )
        nombre = msg.strip()
        set_estado(telefono, {**estado, "paso": "cancelacion_telefono", "nombre": nombre})
        return f"Gracias {nombre.split()[0]} 😊\n¿A qué teléfono podemos contactarte? Incluye LADA\nEj: 461 123 4567"

    if paso == "cancelacion_telefono":
        if not validar_telefono(msg):
            return (
                "Por favor escribe un número de teléfono válido de 10 dígitos 📞\n"
                "Ejemplo: *461 123 4567*"
            )
        set_estado(telefono, {**estado, "paso": "cancelacion_correo", "telefono_contacto": msg.strip()})
        return "¿Cuál es tu correo electrónico?\n\n_Si no tienes correo escribe: *sin correo*_"

    if paso == "cancelacion_correo":
        msg_limpio    = msg.strip().lower()
        sin_correo    = es_sin_correo(msg_limpio)
        correo_valido = validar_correo(msg_limpio) if not sin_correo else True

        if not correo_valido:
            return (
                "Por favor escribe un correo válido 📧\n"
                "Ejemplo: *juan@gmail.com*\n\n"
                "_Si no tienes correo escribe: *sin correo*_"
            )

        correo_final    = "" if sin_correo else msg_limpio
        nombre_completo = estado.get("nombre", "").strip()
        tel_contacto    = estado.get("telefono_contacto", "")

        # Crear ticket y comenzar preguntas
        ticket_data = None
        try:
            ticket_data = await _crear_ticket_desde_bot(
                tramite_nombre="Cancelación de hipoteca",
                nombre=nombre_completo,
                telefono=tel_contacto,
                correo=correo_final,
                canal="whatsapp",
                wa_from=telefono,
            )
        except Exception as e:
            print(f">>> Error creando ticket cancelación: {e}")

        numero_ticket = ticket_data.get("numero", "N3-2026-XXX") if ticket_data else "N3-2026-XXX"
        ticket_id     = ticket_data.get("id")     if ticket_data else None

        set_estado(telefono, {
            **estado,
            "paso":            "cancelacion_p1",
            "correo":          correo_final,
            "numero":          numero_ticket,
            "ticket_id":       ticket_id,
            "nombre_completo": nombre_completo,
        })

        return (
            f"✅ *¡Tu solicitud fue registrada!*\n\n"
            f"📋 Trámite: Cancelación de hipoteca\n"
            f"🎫 Expediente: {numero_ticket}\n"
            f"👤 Nombre: {nombre_completo}\n\n"
            f"Para asignarte al equipo correcto, necesitamos hacerte "
            f"*4 preguntas rápidas*. Responde solo *SÍ* o *NO* 👇\n\n"
            f"*Pregunta 1 de 4* 🏦\n\n"
            f"¿Ya tienes la *carta instrucción de cancelación* emitida por tu banco "
            f"o institución financiera (INFONAVIT, FOVISSSTE, etc.)?\n\n"
            f"Responde *SÍ* o *NO*"
        )

    if paso == "cancelacion_p1":
        if not es_valido_sino(msg):
            return TEXTO_NO_ENTENDI
        r1 = "sí" if es_si(msg) else "no"
        set_estado(telefono, {**estado, "paso": "cancelacion_p2", "r1": r1})
        return (
            "*Pregunta 2 de 4* 📄\n\n"
            "¿Ya tienes el *certificado de gravamen* vigente (no mayor a 6 meses) "
            "expedido por el Registro Público de la Propiedad?\n\n"
            "Responde *SÍ* o *NO*"
        )

    if paso == "cancelacion_p2":
        if not es_valido_sino(msg):
            return TEXTO_NO_ENTENDI
        r2 = "sí" if es_si(msg) else "no"
        set_estado(telefono, {**estado, "paso": "cancelacion_p3", "r2": r2})
        return (
            "*Pregunta 3 de 4* 🪪\n\n"
            "¿Tienes tu *identificación oficial vigente* "
            "(INE, pasaporte o licencia de conducir)?\n\n"
            "Responde *SÍ* o *NO*"
        )

    if paso == "cancelacion_p3":
        if not es_valido_sino(msg):
            return TEXTO_NO_ENTENDI
        r3 = "sí" if es_si(msg) else "no"
        set_estado(telefono, {**estado, "paso": "cancelacion_p4", "r3": r3})
        return (
            "*Pregunta 4 de 4* 📋\n\n"
            "¿Tienes tu *Constancia de Situación Fiscal* actualizada "
            "(no mayor a 3 meses)?\n\n"
            "Responde *SÍ* o *NO*"
        )

    if paso == "cancelacion_p4":
        if not es_valido_sino(msg):
            return TEXTO_NO_ENTENDI
        r4      = "sí" if es_si(msg) else "no"
        r1      = estado.get("r1", "no")
        r2      = estado.get("r2", "no")
        r3      = estado.get("r3", "no")
        nombre  = estado.get("nombre_completo", estado.get("nombre", ""))
        numero  = estado.get("numero", "")

        inactivar_estado(telefono)
        checklist = CHECKLISTS.get("Cancelación de hipoteca", "")

        if all(r == "sí" for r in [r1, r2, r3, r4]):
            return (
                f"✅ *¡Perfecto, tienes todo listo!*\n\n"
                f"Tus respuestas indican que tu trámite puede avanzar sin problema. 🎉\n\n"
                f"📋 Expediente: {numero}\n\n"
                f"Un asesor te contactará a la brevedad para confirmar tu cita.\n\n"
                f"📞 *461 613 1144* · Lun–Vie 9am–6pm\n\n"
                f"_Notaría Pública No. 3 · Celaya, Gto. 🏛️_\n\n"
                f"{checklist}"
            )
        else:
            faltantes = []
            if r1 == "no": faltantes.append("• Carta instrucción de cancelación de tu banco")
            if r2 == "no": faltantes.append("• Certificado de gravamen vigente")
            if r3 == "no": faltantes.append("• Identificación oficial vigente")
            if r4 == "no": faltantes.append("• Constancia de Situación Fiscal actualizada")

            return (
                f"📋 *Documentos pendientes — Expediente {numero}*\n\n"
                f"Aún te faltan algunos documentos para completar tu trámite:\n\n"
                + "\n".join(faltantes) +
                f"\n\nUn asesor de la notaría te contactará para orientarte sobre "
                f"cómo obtenerlos.\n\n"
                f"📞 *461 613 1144* · Lun–Vie 9am–6pm\n\n"
                f"_Notaría Pública No. 3 · Celaya, Gto. 🏛️_"
            )

    # ── RECORRIDO C — OTROS TRÁMITES ──────────────────────────────────────────

    if paso == "descripcion_otro":
        set_estado(telefono, {**estado, "paso": "nombre_otro", "descripcion": msg.strip()})
        return (
            f"Entendido, gracias por compartirlo. 😊\n\n"
            f"Un asesor especializado te contactará para orientarte.\n\n"
            f"Para registrar tu solicitud, ¿cuál es tu nombre y apellido?"
        )

    if paso == "nombre_otro":
        if not validar_nombre(msg):
            return (
                "Por favor escribe tu nombre completo 😊\n"
                "Ejemplo: *Juan García López*"
            )
        nombre = msg.strip()
        set_estado(telefono, {**estado, "paso": "telefono_otro", "nombre": nombre})
        return f"Gracias {nombre.split()[0]} 😊\n¿A qué teléfono podemos contactarte? Incluye LADA\nEj: 461 123 4567"

    if paso == "telefono_otro":
        if not validar_telefono(msg):
            return (
                "Por favor escribe un número de teléfono válido de 10 dígitos 📞\n"
                "Ejemplo: *461 123 4567*"
            )
        set_estado(telefono, {**estado, "paso": "correo_otro", "telefono_contacto": msg.strip()})
        return "¿Cuál es tu correo electrónico?\n\n_Si no tienes correo escribe: *sin correo*_"

    if paso == "correo_otro":
        msg_limpio    = msg.strip().lower()
        sin_correo    = es_sin_correo(msg_limpio)
        correo_valido = validar_correo(msg_limpio) if not sin_correo else True

        if not correo_valido:
            return (
                "Por favor escribe un correo válido 📧\n"
                "Ejemplo: *juan@gmail.com*\n\n"
                "_Si no tienes correo escribe: *sin correo*_"
            )

        correo_final    = "" if sin_correo else msg_limpio
        nombre_completo = estado.get("nombre", "").strip()
        tel_contacto    = estado.get("telefono_contacto", "")
        descripcion     = estado.get("descripcion", "")

        inactivar_estado(telefono)
        try:
            await _crear_ticket_desde_bot(
                tramite_nombre="asesoría",
                nombre=nombre_completo,
                telefono=tel_contacto,
                correo=correo_final,
                canal="whatsapp",
                descripcion=descripcion,
                wa_from=telefono,
            )
        except Exception as e:
            print(f">>> Error creando ticket asesoría: {e}")

        return (
            f"Tu solicitud fue registrada ✅\n\n"
            f"📋 Trámite: Por definir con asesor\n"
            f"📝 Descripción: {descripcion}\n"
            f"👤 Nombre: {nombre_completo}\n"
            f"📞 Teléfono: {tel_contacto}\n"
            f"📧 Correo: {correo_final if correo_final else 'Sin correo'}\n\n"
            f"Un asesor especializado te contactará a la brevedad.\n\n"
            f"*Notaría Pública No. 3 — Celaya, Gto.*"
        )

    # ── FALLBACK ──────────────────────────────────────────────────────────────
    set_estado(telefono, {"paso": "menu"})
    return MENU_TEXTO