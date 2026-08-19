"""
wa_state.py — Manejo de estado del bot de WhatsApp
Estado en memoria (dict) — simple y confiable
"""

conversaciones: dict = {}

def get_estado(telefono: str) -> dict:
    return conversaciones.get(telefono, {"paso": "inicio"})

def set_estado(telefono: str, estado: dict) -> None:
    conversaciones[telefono] = estado

def fin_estado(telefono: str) -> None:
    conversaciones[telefono] = {"paso": "fin"}

def inactivar_estado(telefono: str) -> None:
    conversaciones[telefono] = {"paso": "inactivo"}