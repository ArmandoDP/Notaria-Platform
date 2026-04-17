import os
from supabase import create_client, Client
from functools import lru_cache

@lru_cache(maxsize=1)
def get_db() -> Client:
    url = os.getenv("SUPABASE_URL")
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key:
        raise RuntimeError("SUPABASE_URL y SUPABASE_SERVICE_ROLE_KEY requeridas")
    return create_client(url, key)