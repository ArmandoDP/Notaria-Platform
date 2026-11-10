from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from routers import docs, twilio_wa, tickets, usuarios, chat, tramites, meta_webhook
import os
import logging
from dotenv import load_dotenv

load_dotenv()

# Para que se impriman los logger.info() de nuestros routers en Railway
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("🏛️  Notaría N3 API — iniciando...")
    yield


app = FastAPI(
    title="Notaría Pública No. 3 — API",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://localhost:3001",
        "https://notaria-frontend-three.vercel.app",
        "https://crm.notaria3.com",
        os.getenv("FRONTEND_URL", ""),
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(docs.router,      prefix="/api/docs",     tags=["Documentos"])
app.include_router(twilio_wa.router, prefix="/api/twilio",   tags=["Twilio WA"])
app.include_router(tickets.router,   prefix="/api/tickets",  tags=["Tickets"])
app.include_router(tramites.router,  prefix="/api/tramites", tags=["Trámites"])
app.include_router(usuarios.router,  prefix="/api/usuarios", tags=["Usuarios"])
# Sin prefix aquí: meta_webhook.py ya trae prefix="/api/meta" en su APIRouter
app.include_router(meta_webhook.router, tags=["Meta Webhook"])
app.include_router(chat.router,      prefix="/api/chat",     tags=["Chat IA"])


@app.get("/health")
async def health():
    return {"status": "ok", "sistema": "Notaría N3"}