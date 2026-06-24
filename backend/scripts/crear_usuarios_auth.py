"""
Script para dar de alta los 49 usuarios oficiales de Notaría Pública No. 3
Crea cuentas de auth en Supabase + registros en usuarios_sistema
"""
import os
import sys
from supabase import create_client
from dotenv import load_dotenv

load_dotenv()

supabase = create_client(
    os.getenv("SUPABASE_URL"),
    os.getenv("SUPABASE_SERVICE_ROLE_KEY")
)

# ── Obtener IDs de áreas ──────────────────────────────────────────────────────
areas_result = supabase.table("areas").select("id, nombre").execute()
areas_map = { a["nombre"]: a["id"] for a in areas_result.data }

print("Áreas disponibles:", list(areas_map.keys()))

# ── Lista de usuarios ─────────────────────────────────────────────────────────
USUARIOS = [
    # Recepción
    { "nombre": "Juana Anahí Nuñez Patlan",           "email": "asesoria@notaria3.com",          "rol": "area_lead", "area": "Recepción"        },
    { "nombre": "Victor Hugo Gutierrez Borja",         "email": "asesoria1@notaria3.com",         "rol": "agente",    "area": "Recepción"        },
    { "nombre": "Diana Paloma Maldonado Sanchez",      "email": "asesoria2@notaria3.com",         "rol": "agente",    "area": "Recepción"        },
    { "nombre": "Ruth Mendoza Valencia",               "email": "certificaciones@notaria3.com",   "rol": "agente",    "area": "Recepción"        },
    # Corporativo
    { "nombre": "Maria Dolores Mata Vargas",           "email": "corporativo2@notaria3.com",      "rol": "area_lead", "area": "Corporativo"      },
    { "nombre": "Jessica Montiel Cardenas",            "email": "corporativo@notaria3.com",       "rol": "agente",    "area": "Corporativo"      },
    # Juridico 4
    { "nombre": "Ilene Arroyo Mancilla",               "email": "juridico4@notaria3.com",         "rol": "area_lead", "area": "Juridico 4"       },
    { "nombre": "Elena Gonzalez Rangel",               "email": "juridico13@notaria3.com",        "rol": "area_lead", "area": "Juridico 4"       },
    { "nombre": "Ivan Alberto Vazquez Garcia",         "email": "juridico16@notaria3.com",        "rol": "agente",    "area": "Juridico 4"       },
    { "nombre": "Asminda Fernandez Cortes",            "email": "juridico9@notaria3.com",         "rol": "agente",    "area": "Juridico 4"       },
    { "nombre": "Maria de la Paz Martinez Coronado",   "email": "juridico11@notaria3.com",        "rol": "agente",    "area": "Juridico 4"       },
    # Juridico 1
    { "nombre": "Jessica Piña Rodriguez",              "email": "juridico1@notaria3.com",         "rol": "area_lead", "area": "Juridico 1"       },
    { "nombre": "Alejandra Naranjillo Escobedo",       "email": "juridico8@notaria3.com",         "rol": "area_lead", "area": "Juridico 1"       },
    { "nombre": "Maria Nazareth Almanza Fuentes",      "email": "juridico15@notaria3.com",        "rol": "agente",    "area": "Juridico 1"       },
    { "nombre": "Elizabeth Salomon Ramirez",           "email": "juridico14@notaria3.com",        "rol": "agente",    "area": "Juridico 1"       },
    { "nombre": "Itzel Eliana Muñiz Najera",           "email": "juridico17@notaria3.com",        "rol": "agente",    "area": "Juridico 1"       },
    # Juridico 6
    { "nombre": "Claudia Francisca Cañada Perez",      "email": "juridico6@notaria3.com",         "rol": "area_lead", "area": "Juridico 6"       },
    { "nombre": "Carlos Eduardo Luna Zarate",          "email": "juridico7@notaria3.com",         "rol": "agente",    "area": "Juridico 6"       },
    { "nombre": "Carmen Garcia Ayala",                 "email": "juridico3@notaria3.com",         "rol": "agente",    "area": "Juridico 6"       },
    { "nombre": "Claudia Ines Valencia Soto",          "email": "juridico2@notaria3.com",         "rol": "agente",    "area": "Juridico 6"       },
    # Fraccionamientos
    { "nombre": "Francisco Perez Carmona",             "email": "fraccionamientos3@notaria3.com", "rol": "area_lead", "area": "Fraccionamientos" },
    { "nombre": "Martha Elena Ramirez Paz",            "email": "fraccionamientos2@notaria3.com", "rol": "agente",    "area": "Fraccionamientos" },
    { "nombre": "Maria Guadalupe Camacho Torres",      "email": "fraccionamientos@notaria3.com",  "rol": "agente",    "area": "Fraccionamientos" },
    { "nombre": "Luigui Rivas Campos",                 "email": "fraccionamientos4@notaria3.com", "rol": "agente",    "area": "Fraccionamientos" },
    # Sin correo — omitidos: Eivy Alexander Aguilar Flores, Veronica Paramo Ramirez, Miguel Angel Castañon Flores
    # Desarrollos
    { "nombre": "Maria Esmeralda Mendoza Sandoval",    "email": "desarrollos1@notaria3.com",      "rol": "area_lead", "area": "Desarrollos"      },
    { "nombre": "Martha Eugenia Rodriguez Mendoza",    "email": "desarrollos@notaria3.com",       "rol": "agente",    "area": "Desarrollos"      },
    # Notario Auxiliar
    { "nombre": "Eda Liliana Hernandez Perez",         "email": "notarioauxiliar@notaria3.com",   "rol": "area_lead", "area": "Notario Auxiliar" },
    { "nombre": "Sara Raquel Oyanguren Granados",      "email": "juridico12@notaria3.com",        "rol": "agente",    "area": "Notario Auxiliar" },
    { "nombre": "Braulio Sebastian Velazquez Chavez",  "email": "juridico5@notaria3.com",         "rol": "agente",    "area": "Notario Auxiliar" },
    { "nombre": "Ruben Nuñez Lara",                    "email": "contralor@notaria3.com",         "rol": "agente",    "area": "Notario Auxiliar" },
    # Administrativo
    { "nombre": "Marisol Martinez Juarez",             "email": "administrativo3@notaria3.com",   "rol": "area_lead", "area": "Administrativo"   },
    { "nombre": "Luis Miguel Perez Perez",             "email": "administrativo7@notaria3.com",   "rol": "agente",    "area": "Administrativo"   },
    { "nombre": "Jose Fernando Valdez Garcia",         "email": "administrativo9@notaria3.com",   "rol": "agente",    "area": "Administrativo"   },
    { "nombre": "Norma Guadalupe Mendoza Valencia",    "email": "administrativo@notaria3.com",    "rol": "agente",    "area": "Administrativo"   },
    { "nombre": "Diana Paola Melecio Figueroa",        "email": "administrativo6@notaria3.com",   "rol": "agente",    "area": "Administrativo"   },
    { "nombre": "Alan Omar Concha Martinez",           "email": "administrativo4@notaria3.com",   "rol": "agente",    "area": "Administrativo"   },
    { "nombre": "Alejandra Martinez Lopez",            "email": "caja@notaria3.com",              "rol": "agente",    "area": "Administrativo"   },
    { "nombre": "Jose Eduardo Vazquez Hernandez",      "email": "contabilidad2@asesoresaa.com",   "rol": "agente",    "area": "Administrativo"   },
    { "nombre": "Jonathan Alexis Cortazar Rodriguez",  "email": "auxiadmin@asesoresaa.com",       "rol": "agente",    "area": "Administrativo"   },
    { "nombre": "Ana Laura Calderon Alonso",           "email": "administrativo2@notaria3.com",   "rol": "agente",    "area": "Administrativo"   },
    # Archivo
    { "nombre": "Maria del Carmen Rosales Barrera",    "email": "gestoria@notaria3.com",          "rol": "area_lead", "area": "Archivo"          },
    { "nombre": "Salvador Zamora Bocanegra",           "email": "gestoria2@notaria3.com",         "rol": "agente",    "area": "Archivo"          },
    # Folios
    { "nombre": "Blanca Patricia Bocanegra Rico",      "email": "folios@notaria3.com",            "rol": "area_lead", "area": "Folios"           },
    { "nombre": "Ma. Lourdes Mancilla Uribe",          "email": "folios2@notaria3.com",           "rol": "agente",    "area": "Folios"           },
    # Registro
    { "nombre": "Marina Bocanegra Vega",               "email": "registro@notaria3.com",          "rol": "area_lead", "area": "Registro"         },
    { "nombre": "Luis Jesus Vizcaya Ramirez",          "email": "registro2@notaria3.com",         "rol": "agente",    "area": "Registro"         },
    # Roles especiales
    { "nombre": "Lic. Enrique Jiménez Lemus",          "email": "notario@notaria3.com",           "rol": "notario",   "area": None               },
]

# ── Colores para avatares ─────────────────────────────────────────────────────
COLORES = [
    "#1B5FA5","#1A6B3C","#991B1B","#92400E","#5B21B6",
    "#0F5C5C","#374151","#854F0B","#1B4F72","#7C3AED",
    "#117A65","#784212","#185FA5","#3B6D11","#A32D2D",
]

def get_letras(nombre: str) -> str:
    partes = nombre.split()
    if len(partes) >= 2:
        return (partes[0][0] + partes[1][0]).upper()
    return nombre[:2].upper()

def get_color(i: int) -> str:
    return COLORES[i % len(COLORES)]

# ── Crear usuarios ────────────────────────────────────────────────────────────
exitosos  = []
fallidos  = []
omitidos  = []

for i, u in enumerate(USUARIOS):
    email = u["email"]
    nombre = u["nombre"]
    rol    = u["rol"]
    area   = u["area"]

    area_id = areas_map.get(area) if area else None
    if area and not area_id:
        print(f"⚠️  Área no encontrada: {area} — omitiendo {nombre}")
        omitidos.append({ "nombre": nombre, "razon": f"Área '{area}' no encontrada" })
        continue

    # 1. Crear cuenta de auth
    try:
        res = supabase.auth.admin.create_user({
            "email":         email,
            "email_confirm": True,
        })
        auth_id = res.user.id
        print(f"✅ Auth creado: {email}")
    except Exception as e:
        # Si ya existe, obtener el ID
        msg = str(e)
        if "already" in msg.lower() or "exists" in msg.lower():
            try:
                users = supabase.auth.admin.list_users()
                auth_id = next((u2.id for u2 in users if u2.email == email), None)
                if auth_id:
                    print(f"⚠️  Auth ya existe: {email} — usando ID existente")
                else:
                    print(f"❌ No se pudo obtener auth_id para: {email}")
                    fallidos.append({ "nombre": nombre, "email": email, "error": "auth_id no encontrado" })
                    continue
            except Exception as e2:
                print(f"❌ Error obteniendo auth_id para {email}: {e2}")
                fallidos.append({ "nombre": nombre, "email": email, "error": str(e2) })
                continue
        else:
            print(f"❌ Error creando auth para {email}: {e}")
            fallidos.append({ "nombre": nombre, "email": email, "error": str(e) })
            continue

    # 2. Insertar en usuarios_sistema
    try:
        # Verificar si ya existe
        existe = supabase.table("usuarios_sistema").select("id").eq("email", email).execute()
        if existe.data:
            # Actualizar
            supabase.table("usuarios_sistema").update({
                "auth_user_id":  auth_id,
                "nombre":        nombre,
                "rol":           rol,
                "area_id":       area_id,
                "avatar_letras": get_letras(nombre),
                "avatar_color":  get_color(i),
                "activo":        True,
            }).eq("email", email).execute()
            print(f"🔄 Actualizado en usuarios_sistema: {email}")
        else:
            supabase.table("usuarios_sistema").insert({
                "auth_user_id":  auth_id,
                "nombre":        nombre,
                "email":         email,
                "rol":           rol,
                "area_id":       area_id,
                "avatar_letras": get_letras(nombre),
                "avatar_color":  get_color(i),
                "activo":        True,
            }).execute()
            print(f"✅ Insertado en usuarios_sistema: {email}")

        exitosos.append({ "nombre": nombre, "email": email, "rol": rol, "area": area })

    except Exception as e:
        print(f"❌ Error en usuarios_sistema para {email}: {e}")
        fallidos.append({ "nombre": nombre, "email": email, "error": str(e) })

# ── Resumen ───────────────────────────────────────────────────────────────────
print("\n" + "="*60)
print(f"✅ Exitosos:  {len(exitosos)}")
print(f"❌ Fallidos:  {len(fallidos)}")
print(f"⚠️  Omitidos: {len(omitidos)}")

if fallidos:
    print("\nFallidos:")
    for f in fallidos:
        print(f"  - {f['nombre']} ({f['email']}): {f['error']}")

if omitidos:
    print("\nOmitidos:")
    for o in omitidos:
        print(f"  - {o['nombre']}: {o['razon']}")

print("\n3 usuarios sin correo omitidos del Excel:")
print("  - Eivy Alexander Aguilar Flores")
print("  - Veronica Paramo Ramirez")
print("  - Miguel Angel Castañon Flores")
print("\nCuando tengan correo, agrégalos manualmente en Supabase.")