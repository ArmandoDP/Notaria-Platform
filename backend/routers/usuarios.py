from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional
from services.supabase_client import get_db
import os

router = APIRouter()

class UsuarioCreate(BaseModel):
    email:         str
    password:      str
    nombre:        str
    rol:           str
    area_id:       Optional[str] = None
    avatar_letras: Optional[str] = None
    avatar_color:  Optional[str] = '#1B5FA5'
    can_read_all:  bool = False

@router.post("/crear")
async def crear_usuario(payload: UsuarioCreate):
    print(f">>> POST /crear recibido: {payload.email}")
    db = get_db()

    # Crear usuario en Supabase Auth usando service role
    from supabase import create_client
    admin_client = create_client(
        os.getenv("SUPABASE_URL"),
        os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    )

    try:
        auth_result = admin_client.auth.admin.create_user({
            "email":         payload.email,
            "password":      payload.password,
            "email_confirm": True,
            "user_metadata": {
                "role":         payload.rol,
                "nombre":       payload.nombre,
                "can_read_all": payload.can_read_all,
            }
        })
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    auth_user_id = auth_result.user.id

    # Insertar en usuarios_sistema
    result = db.table("usuarios_sistema").insert({
        "auth_user_id":  auth_user_id,
        "nombre":        payload.nombre,
        "email":         payload.email,
        "rol":           payload.rol,
        "area_id":       payload.area_id,
        "avatar_letras": payload.avatar_letras or payload.nombre[:2].upper(),
        "avatar_color":  payload.avatar_color,
        "can_read_all":  payload.can_read_all,
    }).execute()

    if not result.data:
        raise HTTPException(status_code=500, detail="Error al guardar usuario")

    return result.data[0]

@router.delete("/{auth_user_id}")
async def eliminar_usuario(auth_user_id: str):
    from supabase import create_client
    admin_client = create_client(
        os.getenv("SUPABASE_URL"),
        os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    )

    try:
        admin_client.auth.admin.delete_user(auth_user_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    db = get_db()
    db.table("usuarios_sistema").delete().eq("auth_user_id", auth_user_id).execute()

    return { "ok": True }