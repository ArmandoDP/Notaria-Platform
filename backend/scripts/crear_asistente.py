"""
Script para crear usuario asistente@notaria3.com
"""
import os
from supabase import create_client
from dotenv import load_dotenv

load_dotenv()

supabase = create_client(
    os.getenv("SUPABASE_URL"),
    os.getenv("SUPABASE_SERVICE_ROLE_KEY")
)

email  = "asistente@notaria3.com"
nombre = "Asistente Notaría 3"

# Crear auth
try:
    res = supabase.auth.admin.create_user({
        "email":         email,
        "email_confirm": True,
    })
    auth_id = res.user.id
    print(f"✅ Auth creado: {email} — {auth_id}")
except Exception as e:
    print(f"⚠️  Ya existe, buscando ID...")
    page = 1
    auth_id = None
    while not auth_id:
        users = supabase.auth.admin.list_users(page=page, per_page=50)
        if not users: break
        for u in users:
            if u.email == email:
                auth_id = u.id
                break
        page += 1
        if page > 10: break
    if auth_id:
        print(f"   Encontrado: {auth_id}")
    else:
        print(f"❌ No se pudo obtener auth_id")
        exit(1)

# Insertar en usuarios_sistema
existe = supabase.table("usuarios_sistema").select("id").eq("email", email).execute()
datos = {
    "auth_user_id":  auth_id,
    "nombre":        nombre,
    "email":         email,
    "rol":           "asistente",
    "area_id":       None,
    "avatar_letras": "AS",
    "avatar_color":  "#0F6E56",
    "activo":        True,
}
if existe.data:
    supabase.table("usuarios_sistema").update(datos).eq("email", email).execute()
    print(f"🔄 Actualizado en usuarios_sistema")
else:
    supabase.table("usuarios_sistema").insert(datos).execute()
    print(f"✅ Insertado en usuarios_sistema")

print("\n✅ Listo — asistente@notaria3.com creado con rol 'asistente'")