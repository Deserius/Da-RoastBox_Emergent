"""Da RoastBox FastAPI backend.

Modular structure:
- routes/: API endpoints
- services/: External API integrations (OpenAI, ElevenLabs, Stripe)
- models.py: Pydantic models for MongoDB
- db.py: MongoDB connection
"""
from fastapi import FastAPI, APIRouter
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
import os
import logging
from pathlib import Path

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

from routes import auth, personas, roast, payments, voice_settings, download

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

app = FastAPI(title="Da RoastBox API")

api_router = APIRouter(prefix="/api")


@api_router.get("/")
async def root():
    return {"message": "Da RoastBox API live", "version": "1.0.0"}


@api_router.get("/health")
async def health():
    return {"status": "ok"}


AUDIO_DIR = ROOT_DIR / "audio_cache"
AUDIO_DIR.mkdir(exist_ok=True)


@api_router.get("/audio/{filename}")
async def serve_audio(filename: str):
    safe = Path(filename).name
    fp = AUDIO_DIR / safe
    if not fp.exists():
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(str(fp), media_type="audio/mpeg")


# Mount route modules
api_router.include_router(auth.router)
api_router.include_router(personas.router)
api_router.include_router(roast.router)
api_router.include_router(payments.router)
api_router.include_router(voice_settings.router)
api_router.include_router(download.router)

app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
