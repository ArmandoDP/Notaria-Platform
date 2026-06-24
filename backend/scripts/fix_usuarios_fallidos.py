"""
Script para dar de alta los 12 usuarios fallidos
Usa create_user con upsert para evitar el problema de paginación
"""
import os
from supabase import create_client
from dotenv import load_dotenv

load_dotenv()

supabase = create_client(
    os.getenv("SUPABASE_URL"),
    os.getenv("SUPABASE_SERVICE_ROLE_KEY")
)

# Obtener IDs de áreas
areas_result = supabase.table("areas").select("id, nombre").execute()
areas_map = { a["nombre"]: a["id"] for a in areas_result.data }

FALLIDOS = [
    { "nombre": "Maria Dolores Mata Vargas",          "email": "corporativo2@notaria3.com",      "rol": "area_lead", "area": "Corporativo"      },
    { "nombre": "Jessica Montiel Cardenas",           "email": "corporativo@notaria3.com",       "rol": "agente",    "area": "Corporativo"      },
    { "nombre": "Elena Gonzalez Rangel",              "email": "juridico13@notaria3.com",        "rol": "area_lead", "area": "Juridico 4"       },
    { "nombre": "Jessica Piña Rodriguez",             "email": "juridico1@notaria3.com",         "rol": "area_lead", "area": "Juridico 1"       },
    { "nombre": "Elizabeth Salomon Ramirez",          "email": "juridico14@notaria3.com",        "rol": "agente",    "area": "Juridico 1"       },
    { "nombre": "Claudia Francisca Cañada Perez",     "email": "juridico6@notaria3.com",         "rol": "area_lead", "area": "Juridico 6"       },
    { "nombre": "Carlos Eduardo Luna Zarate",         "email": "juridico7@notaria3.com",         "rol": "agente",    "area": "Juridico 6"       },
    { "nombre": "Francisco Perez Carmona",            "email": "fraccionamientos3@notaria3.com", "rol": "area_lead", "area": "Fraccionamientos" },
    { "nombre": "Martha Eugenia Rodriguez Mendoza",   "email": "desarrollos@notaria3.com",       "rol": "agente",    "area": "Desarrollos"      },
    { "nombre": "Eda Liliana Hernandez Perez",        "email": "notarioauxiliar@notaria3.com",   "rol": "area_lead", "area": "Notario Auxiliar" },
    { "nombre": "Marisol Martinez Juarez",            "email": "administrativo3@notaria3.com",   "rol": "area_lead", "area": "Administrativo"   },
    { "nombre": "Lic. Enrique Jimenez Lemus",         "email": "notario@notaria3.com",           "rol": "notario",   "area": None               },
]

COLORES = [
    "#1B5FA5","#1A6B3C","#991B1B","#92400E","#5B21B6",
    "#0F5C5C","#374151","#854F0B","#1B4F72","#7C3AED",
    "#117A65","#784212",
]

def get_letras(nombre):
    partes = nombre.split()
    if len(partes) >= 2:
        return (partes[0][0] + partes[1][0]).upper()
    return nombre[:2].upper()

exitosos = []
fallidos = []

for i, u in enumerate(FALLIDOS):
    email   = u["email"]
    nombre  = u["nombre"]
    rol     = u["rol"]
    area    = u["area"]
    area_id = areas_map.get(area) if area else None

    # Intentar crear — si ya existe Supabase lo ignora con email_confirm=True
    auth_id = None
    try:
        res = supabase.auth.admin.create_user({
            "email":         email,
            "email_confirm": True,
        })
        auth_id = res.user.id
        print(f"✅ Auth creado: {email} — {auth_id}")
    except Exception as e:
        # Ya existe — buscar por página 2 y 3
        print(f"⚠️  Auth ya existe para {email} — buscando ID...")
        try:
            # Paginar hasta encontrarlo
            found = False
            page  = 1
            while not found:
                users_page = supabase.auth.admin.list_users(page=page, per_page=50)
                if not users_page:
                    break
                for usr in users_page:
                    if usr.email == email:
                        auth_id = usr.id
                        found   = True
                        print(f"   Encontrado en página {page}: {auth_id}")
                        break
                if not found:
                    page += 1
                    if page > 10:  # máximo 500 usuarios
                        break
            if not found:
                print(f"❌ No encontrado: {email}")
                fallidos.append(u)
                continue
        except Exception as e2:
            print(f"❌ Error buscando {email}: {e2}")
            fallidos.append(u)
            continue

    if not auth_id:
        fallidos.append(u)
        continue

    # Insertar o actualizar en usuarios_sistema
    try:
        existe = supabase.table("usuarios_sistema").select("id").eq("email", email).execute()
        datos  = {
            "auth_user_id":  auth_id,
            "nombre":        nombre,
            "rol":           rol,
            "area_id":       area_id,
            "avatar_letras": get_letras(nombre),
            "avatar_color":  COLORES[i % len(COLORES)],
            "activo":        True,
        }
        if existe.data:
            supabase.table("usuarios_sistema").update(datos).eq("email", email).execute()
            print(f"🔄 Actualizado: {email}")
        else:
            datos["email"] = email
            supabase.table("usuarios_sistema").insert(datos).execute()
            print(f"✅ Insertado: {email}")
        exitosos.append(u)
    except Exception as e:
        print(f"❌ Error en usuarios_sistema para {email}: {e}")
        fallidos.append(u)

print(f"\n{'='*50}")
print(f"✅ Exitosos: {len(exitosos)}")
print(f"❌ Fallidos: {len(fallidos)}")
if fallidos:
    print("\nAún fallidos:")
    for f in fallidos:
        print(f"  - {f['nombre']} ({f['email']})")