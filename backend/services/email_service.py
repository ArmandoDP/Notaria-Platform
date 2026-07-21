import os
import resend

resend.api_key = os.getenv("RESEND_API_KEY")

async def send_nuevo_ticket(
    destinatario_email: str,
    destinatario_nombre: str,
    ticket_numero: str,
    tramite_nombre: str,
    area_nombre: str,
    cliente_nombre: str,
    canal: str,
    ticket_id: str,
):
    try:
        resend.Emails.send({
            "from":    "Notaría No. 3 <notificaciones@notaria3.com>",
            "to":      [destinatario_email],
            "subject": f"📋 Nueva solicitud — {ticket_numero}",
            "html":    f"""
<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8">
  <style>
    body {{ font-family: 'Helvetica Neue', sans-serif; background: #F7F7F5; margin: 0; padding: 20px; }}
    .container {{ max-width: 560px; margin: 0 auto; background: #fff; border-radius: 16px; overflow: hidden; box-shadow: 0 4px 20px rgba(0,0,0,0.08); }}
    .header {{ background: #0C0C10; padding: 24px 28px; }}
    .header h1 {{ color: #F0C040; font-size: 16px; margin: 0; font-weight: 700; letter-spacing: -0.3px; }}
    .header p {{ color: rgba(255,255,255,0.4); font-size: 11px; margin: 4px 0 0; }}
    .body {{ padding: 24px 28px; }}
    .badge {{ display: inline-block; padding: 4px 10px; border-radius: 6px; font-size: 11px; font-weight: 700; background: #E6F1FB; color: #185FA5; margin-bottom: 16px; }}
    .field {{ margin-bottom: 12px; }}
    .field label {{ font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px; color: #9C9890; display: block; margin-bottom: 3px; }}
    .field value {{ font-size: 13px; color: #111; font-weight: 500; }}
    .btn {{ display: inline-block; background: #111; color: #fff; text-decoration: none; padding: 12px 24px; border-radius: 10px; font-size: 13px; font-weight: 700; margin-top: 20px; }}
    .footer {{ padding: 16px 28px; border-top: 1px solid rgba(0,0,0,0.06); font-size: 11px; color: #9C9890; }}
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h1>Notaría Pública No. 3</h1>
      <p>Sistema de gestión · Celaya, Gto.</p>
    </div>
    <div class="body">
      <div class="badge">Nueva solicitud</div>
      <p style="font-size:14px;color:#111;font-weight:600;margin:0 0 20px">
        Hola {destinatario_nombre}, tienes una nueva solicitud asignada a <strong>{area_nombre}</strong>.
      </p>
      <div class="field">
        <label>Número de ticket</label>
        <value style="font-family:monospace;font-size:14px;font-weight:700;color:#1B5FA5">{ticket_numero}</value>
      </div>
      <div class="field">
        <label>Trámite</label>
        <value>{tramite_nombre}</value>
      </div>
      <div class="field">
        <label>Cliente</label>
        <value>{cliente_nombre}</value>
      </div>
      <div class="field">
        <label>Canal de entrada</label>
        <value>{canal}</value>
      </div>
      <a href="https://crm.notaria3.com/tickets/{ticket_id}" class="btn">
        Ver ticket →
      </a>
    </div>
    <div class="footer">
      Notaría Pública No. 3 · Celaya, Guanajuato · Este es un mensaje automático.
    </div>
  </div>
</body>
</html>
            """,
        })
        print(f">>> Email enviado a {destinatario_email}")
        return True
    except Exception as e:
        print(f">>> Error enviando email: {e}")
        return False


async def send_cambio_estado(
    destinatario_email: str,
    destinatario_nombre: str,
    ticket_numero: str,
    tramite_nombre: str,
    estado_nuevo: str,
    ticket_id: str,
):
    estados = {
        'nuevo':             'Nuevo',
        'pendiente_asignar': 'Pendiente de asignar',
        'asignado':          'Asignado',
        'folio_dba':         'Folio DBA',
        'escritura_dba':     'Escritura DBA',
    }
    estado_label = estados.get(estado_nuevo, estado_nuevo)

    try:
        resend.Emails.send({
            "from":    "Notaría No. 3 <notificaciones@notaria3.com>",
            "to":      [destinatario_email],
            "subject": f"🔄 Ticket {ticket_numero} — {estado_label}",
            "html":    f"""
<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8">
  <style>
    body {{ font-family: 'Helvetica Neue', sans-serif; background: #F7F7F5; margin: 0; padding: 20px; }}
    .container {{ max-width: 560px; margin: 0 auto; background: #fff; border-radius: 16px; overflow: hidden; box-shadow: 0 4px 20px rgba(0,0,0,0.08); }}
    .header {{ background: #0C0C10; padding: 24px 28px; }}
    .header h1 {{ color: #F0C040; font-size: 16px; margin: 0; font-weight: 700; }}
    .header p {{ color: rgba(255,255,255,0.4); font-size: 11px; margin: 4px 0 0; }}
    .body {{ padding: 24px 28px; }}
    .estado {{ display: inline-block; padding: 6px 14px; border-radius: 8px; font-size: 12px; font-weight: 700; background: #EAF3DE; color: #3B6D11; margin-bottom: 16px; }}
    .field {{ margin-bottom: 12px; }}
    .field label {{ font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px; color: #9C9890; display: block; margin-bottom: 3px; }}
    .btn {{ display: inline-block; background: #111; color: #fff; text-decoration: none; padding: 12px 24px; border-radius: 10px; font-size: 13px; font-weight: 700; margin-top: 20px; }}
    .footer {{ padding: 16px 28px; border-top: 1px solid rgba(0,0,0,0.06); font-size: 11px; color: #9C9890; }}
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h1>Notaría Pública No. 3</h1>
      <p>Sistema de gestión · Celaya, Gto.</p>
    </div>
    <div class="body">
      <div class="estado">Estado: {estado_label}</div>
      <p style="font-size:14px;color:#111;font-weight:600;margin:0 0 20px">
        Hola {destinatario_nombre}, el ticket <strong>{ticket_numero}</strong> cambió de estado.
      </p>
      <div class="field">
        <label>Trámite</label>
        <value style="font-size:13px;color:#111;font-weight:500">{tramite_nombre}</value>
      </div>
      <div class="field">
        <label>Nuevo estado</label>
        <value style="font-size:13px;color:#111;font-weight:700">{estado_label}</value>
      </div>
      <a href="https://crm.notaria3.com/tickets/{ticket_id}" class="btn">
        Ver ticket →
      </a>
    </div>
    <div class="footer">
      Notaría Pública No. 3 · Celaya, Guanajuato · Este es un mensaje automático.
    </div>
  </div>
</body>
</html>
            """,
        })
        return True
    except Exception as e:
        print(f">>> Error enviando email cambio estado: {e}")
        return False
    

async def send_parte_completa(
    destinatario_email:  str,
    destinatario_nombre: str,
    ticket_numero:       str,
    tramite_nombre:      str,
    parte_nombre:        str,
    documentos_str:      str,
    ticket_id:           str,
):
    # Convertir el texto de docs a HTML
    docs_html = ""
    for linea in documentos_str.split("\n"):
        if not linea.strip():
            continue
        if linea.startswith("✅"):
            color = "#EAF3DE"; texto_color = "#3B6D11"
        elif linea.startswith("⚠️"):
            color = "#FEE2E2"; texto_color = "#991B1B"
        else:
            color = "#E6F1FB"; texto_color = "#185FA5"
        docs_html += f"""
        <div style="display:flex;align-items:center;gap:10px;padding:10px 12px;border-radius:10px;background:{color};margin-bottom:6px;">
          <span style="font-size:13px;color:{texto_color};font-weight:500">{linea}</span>
        </div>"""

    try:
        resend.Emails.send({
            "from":    "Notaría No. 3 <notificaciones@notaria3.com>",
            "to":      [destinatario_email],
            "subject": f"✅ Parte completa — {ticket_numero} · {parte_nombre}",
            "html":    f"""
<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8">
  <style>
    body {{ font-family: 'Helvetica Neue', sans-serif; background: #F7F7F5; margin: 0; padding: 20px; }}
    .container {{ max-width: 560px; margin: 0 auto; background: #fff; border-radius: 16px; overflow: hidden; box-shadow: 0 4px 20px rgba(0,0,0,0.08); }}
    .header {{ background: #0C0C10; padding: 24px 28px; }}
    .header h1 {{ color: #F0C040; font-size: 16px; margin: 0; font-weight: 700; letter-spacing: -0.3px; }}
    .header p {{ color: rgba(255,255,255,0.4); font-size: 11px; margin: 4px 0 0; }}
    .body {{ padding: 24px 28px; }}
    .badge {{ display: inline-block; padding: 6px 14px; border-radius: 8px; font-size: 12px; font-weight: 700; background: #EAF3DE; color: #3B6D11; margin-bottom: 20px; }}
    .field {{ margin-bottom: 14px; }}
    .field label {{ font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px; color: #9C9890; display: block; margin-bottom: 4px; }}
    .field value {{ font-size: 13px; color: #111; font-weight: 500; }}
    .docs-section {{ margin-top: 20px; }}
    .docs-title {{ font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.5px; color: #9C9890; margin-bottom: 10px; }}
    .btn {{ display: inline-block; background: #111; color: #fff; text-decoration: none; padding: 12px 24px; border-radius: 10px; font-size: 13px; font-weight: 700; margin-top: 20px; }}
    .footer {{ padding: 16px 28px; border-top: 1px solid rgba(0,0,0,0.06); font-size: 11px; color: #9C9890; }}
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h1>Notaría Pública No. 3</h1>
      <p>Sistema de gestión · Celaya, Gto.</p>
    </div>
    <div class="body">
      <div class="badge">✅ Parte completa</div>
      <p style="font-size:14px;color:#111;font-weight:600;margin:0 0 20px">
        Hola {destinatario_nombre}, <strong>{parte_nombre}</strong> completó todos sus documentos obligatorios.
      </p>

      <div class="field">
        <label>Número de ticket</label>
        <value style="font-family:monospace;font-size:14px;font-weight:700;color:#1B5FA5">{ticket_numero}</value>
      </div>
      <div class="field">
        <label>Trámite</label>
        <value>{tramite_nombre}</value>
      </div>
      <div class="field">
        <label>Parte</label>
        <value>{parte_nombre}</value>
      </div>

      <div class="docs-section">
        <div class="docs-title">Documentos subidos</div>
        {docs_html}
      </div>

      <a href="https://crm.notaria3.com/tickets/{ticket_id}" class="btn">
        Ver expediente →
      </a>
    </div>
    <div class="footer">
      Notaría Pública No. 3 · Celaya, Guanajuato · Este es un mensaje automático.
    </div>
  </div>
</body>
</html>
            """,
        })
        print(f">>> Email parte completa enviado a {destinatario_email}")
        return True
    except Exception as e:
        print(f">>> Error enviando email parte completa: {e}")
        return False