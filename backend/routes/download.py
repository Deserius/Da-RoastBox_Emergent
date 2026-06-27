"""Project source download (zip of /app)."""
import io
import os
import zipfile
from pathlib import Path
from fastapi import APIRouter
from fastapi.responses import StreamingResponse

router = APIRouter(prefix="/download", tags=["download"])

APP_ROOT = Path("/app")

# Folders/files to skip when zipping (heavy or sensitive)
EXCLUDE_DIR_NAMES = {
    "node_modules", ".git", "__pycache__", "venv", ".venv", "audio_cache",
    ".cache", ".yarn", ".next", "dist", "build", ".pytest_cache",
}
EXCLUDE_FILE_NAMES = {".DS_Store"}


@router.get("/source.zip")
async def download_source():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(APP_ROOT):
            # mutate dirs in-place to prune
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIR_NAMES]
            rel_root = Path(root).relative_to(APP_ROOT)
            for fname in files:
                if fname in EXCLUDE_FILE_NAMES:
                    continue
                full = Path(root) / fname
                # Skip env files (sensitive)
                if fname == ".env":
                    continue
                # Skip huge files (>5MB) except known important assets
                try:
                    if full.stat().st_size > 5 * 1024 * 1024:
                        continue
                except OSError:
                    continue
                arc = Path("da_roastbox") / rel_root / fname
                try:
                    zf.write(full, arcname=str(arc))
                except Exception:
                    continue

        # Include a sanitized example .env templates
        zf.writestr(
            "da_roastbox/backend/.env.example",
            "MONGO_URL=mongodb://localhost:27017\n"
            "DB_NAME=da_roastbox\n"
            "CORS_ORIGINS=*\n"
            "EMERGENT_LLM_KEY=your-emergent-llm-key\n"
            "STRIPE_API_KEY=sk_test_...\n"
            "JWT_SECRET=change-me\n"
            "APP_BASE_URL=http://localhost:3000\n",
        )
        zf.writestr(
            "da_roastbox/frontend/.env.example",
            "REACT_APP_BACKEND_URL=http://localhost:8001\n",
        )

    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="da_roastbox_source.zip"'},
    )
