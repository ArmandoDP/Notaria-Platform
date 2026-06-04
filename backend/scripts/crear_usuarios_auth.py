# backend/scripts/crear_usuarios_auth.py
import os
from supabase import create_client
from dotenv import load_dotenv

load_dotenv()

supabase = create_client(
    os.getenv("SUPABASE_URL"),
    os.getenv("SUPABASE_SERVICE_ROLE_KEY")
)

usuarios = [
    "asesoria@notaria3.com",
    "asesoria1@notaria3.com",
    "asesoria2@notaria3.com",
    "certificaciones@notaria3.com",
    "corporativo2@notaria3.com",
    "corporativo@notaria3.com",
    "juridico4@notaria3.com",
    "juridico13@notaria3.com",
    "juridico16@notaria3.com",
    "juridico9@notaria3.com",
    "juridico11@notaria3.com",
    "juridico1@notaria3.com",
    "juridico8@notaria3.com",
    "juridico15@notaria3.com",
    "juridico14@notaria3.com",
    "juridico17@notaria3.com",
    "juridico6@notaria3.com",
    "juridico7@notaria3.com",
    "juridico3@notaria3.com",
    "juridico2@notaria3.com",
    "fraccionamientos3@notaria3.com",
    "fraccionamientos2@notaria3.com",
    "fraccionamientos@notaria3.com",
    "fraccionamientos4@notaria3.com",
    "desarrollos1@notaria3.com",
    "desarrollos@notaria3.com",
    "notarioauxiliar@notaria3.com",
    "juridico12@notaria3.com",
    "juridico5@notaria3.com",
    "contralor@notaria3.com",
    "administrativo3@notaria3.com",
    "administrativo7@notaria3.com",
    "administrativo9@notaria3.com",
    "administrativo@notaria3.com",
    "administrativo6@notaria3.com",
    "administrativo4@notaria3.com",
    "caja@notaria3.com",
    "contabilidad2@asesoresaa.com",
    "auxiadmin@asesoresaa.com",
    "administrativo2@notaria3.com",
    "gestoria@notaria3.com",
    "gestoria2@notaria3.com",
    "folios@notaria3.com",
    "folios2@notaria3.com",
    "registro@notaria3.com",
    "registro2@notaria3.com",
    "eivy.aguilar@notaria3.com",
    "veronica.paramo@notaria3.com",
    "miguel.castanon@notaria3.com",
    "notario@notaria3.com",
    "arturo@mark-rev.net",
    "armandoshk1@gmail.com",
    "armando@mark-rev.net",
    "arturo@himkt.net",
]

for email in usuarios:
    try:
        res = supabase.auth.admin.create_user({
            "email":            email,
            "email_confirm":    True,
            "password":         "Notaria2026!",
        })
        print(f"✅ {email}")
    except Exception as e:
        print(f"❌ {email}: {e}")