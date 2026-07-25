MENU_TEXTO = (
    "Bienvenido a la *Notaría Pública No. 3* de Celaya, Guanajuato 🏛️\n"
    "Soy *N3 AI*, el asistente de Inteligencia Artificial de la notaría.\n\n"
    "¿En qué podemos ayudarte? Escribe el número:\n\n"
    "1️⃣ Cancelación de hipoteca\n"
    "2️⃣ Compraventa de un inmueble\n"
    "3️⃣ Testamento\n"
    "4️⃣ Poder notarial\n"
    "5️⃣ Copias certificadas o Testimonio\n"
    "6️⃣ Otros: Donaciones, Actos de Sociedades, etc.\n\n"
    "0️⃣ Hablar con un asesor"
)

TEXTO_ASESOR = (
    "Por supuesto, con gusto te ayudamos. 😊\n\n"
    "En un momento un asesor te atenderá directamente.\n\n"
    "🕐 Horario: Lun–Vie 9:00–18:00 hrs.\n"
    "📞 461 613 1144"
)

TEXTO_NO_ENTENDI = "No entendí tu respuesta 😊\nPor favor responde *SÍ* o *NO*."

MENU_OPCIONES = {
    "1": "Cancelación de hipoteca",
    "2": "Compraventa de inmueble",
    "3": "Testamento",
    "4": "Poder notarial",
    "5": "Copias certificadas o Testimonio",
    "6": "otros",
    "0": "asesor",
}

TRAMITE_SLUGS = {
    "Cancelación de hipoteca":          "cancelacion-hipoteca-bancos",
    "Compraventa de inmueble":          "compraventa-inmueble-pf",
    "Testamento":                       "testamento-pf",
    "Poder notarial":                   "poder-notarial-pf",
    "Copias certificadas o Testimonio": "nuevo-tramite-1780679314221582127",
}

CHECKLISTS = {
    "Cancelación de hipoteca": (
        "📋 *Estimado cliente, te compartimos los requisitos para tu trámite:*\n\n"
        "• Carta de instrucción de cancelación dirigida al Notario\n"
        "  _(se solicita a la institución donde te otorgaron tu crédito)_\n"
        "• Certificado de gravamen con vigencia no mayor a 6 meses\n"
        "  _(Registro Público de la Propiedad del municipio del inmueble)_\n"
        "• Copia de identificación oficial vigente del titular\n"
        "• Constancia de Situación Fiscal ACTUALIZADA (no mayor a 3 meses)\n"
        "• Llenado de datos generales _(se entrega en notaría)_\n"
        "• Copia de la escritura _(solo si fue de otra notaría)_\n\n"
        "*EN CASO DE SOLICITAR POR DEFUNCIÓN:*\n"
        "• Acta de defunción del titular\n"
        "• Copia de identificación oficial vigente del solicitante\n\n"
        "_Notaría Pública No. 3 · Celaya, Gto. 🏛️_"
    ),
    "Compraventa de inmueble": (
        "📋 *Estimado cliente, te compartimos los requisitos:*\n\n"
        "*COMPRADOR:*\n"
        "• 2 identificaciones oficiales vigentes\n"
        "• Acta de nacimiento original con QR _(no mayor a 6 meses)_\n"
        "• Acta de matrimonio original\n"
        "• Comprobante de domicilio _(no mayor a 3 meses, no predial ni agua)_\n"
        "• CURP actualizada\n"
        "• Constancia de Situación Fiscal ACTUALIZADA\n\n"
        "*VENDEDOR:*\n"
        "• 2 identificaciones oficiales vigentes\n"
        "• Acta de nacimiento original con QR _(no mayor a 6 meses)_\n"
        "• Acta de matrimonio original\n"
        "• Comprobante de domicilio _(no mayor a 3 meses)_\n"
        "• CURP\n"
        "• Constancia de Situación Fiscal ACTUALIZADA\n\n"
        "*INMUEBLE:*\n"
        "• Escritura de propiedad con anexos\n"
        "• Pago de predial, agua y luz al corriente\n"
        "• Avalúo fiscal autorizado\n"
        "• Certificado de clave catastral _(solo Celaya)_\n\n"
        "⚠️ _Si tiene hipoteca, presentar escritura de cancelación._\n\n"
        "_Notaría Pública No. 3 · Celaya, Gto. 🏛️_"
    ),
    "Testamento": (
        "📋 *Estimado cliente, te compartimos los requisitos:*\n\n"
        "• Acta de nacimiento original actualizada _(no mayor a 6 meses)_\n"
        "• Identificación oficial vigente con fotografía y firma\n"
        "  _Es necesario presentar el original al momento de la firma_\n"
        "• CURP\n"
        "• Constancia de Situación Fiscal actualizada\n"
        "• Formulario proporcionado por la notaría\n"
        "• Copia del acta de nacimiento de los herederos y albacea\n\n"
        "_Notaría Pública No. 3 · Celaya, Gto. 🏛️_"
    ),
    "Poder notarial": (
        "📋 *Estimado cliente, te compartimos los requisitos:*\n\n"
        "*PODERDANTE _(quien otorga el poder)_:*\n"
        "• INE o Pasaporte vigente\n"
        "• Copia del acta de nacimiento actualizada\n"
        "• CURP\n"
        "• Constancia de Situación Fiscal _(reciente)_\n"
        "• Comprobante de domicilio _(mes en curso)_\n"
        "• Copia del acta de matrimonio _(en su caso)_\n\n"
        "*APODERADO _(a quien se le otorga el poder)_:*\n"
        "• INE o Pasaporte vigente\n"
        "• Constancia de Situación Fiscal _(reciente)_\n\n"
        "_Notaría Pública No. 3 · Celaya, Gto. 🏛️_"
    ),
    "Copias certificadas o Testimonio": (
        "📋 *Estimado cliente, te compartimos los requisitos:*\n\n"
        "• Identificación oficial vigente del titular\n\n"
        "_Notaría Pública No. 3 · Celaya, Gto. 🏛️_"
    ),
}