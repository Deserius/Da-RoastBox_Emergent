"""Voice orchestrator: ElevenLabs primary (BYOK or hosted premium key), OpenAI TTS fallback."""
import os
import uuid
import logging
from pathlib import Path
from typing import Optional, Tuple
from .openai_service import synthesize_tts_openai
from .elevenlabs_service import synthesize_tts_elevenlabs

log = logging.getLogger(__name__)

AUDIO_DIR = Path(__file__).resolve().parent.parent / "audio_cache"
AUDIO_DIR.mkdir(exist_ok=True)

# Hosted premium ElevenLabs key (used when user has unlocked Premium Voice Pack and no BYOK)
HOSTED_ELEVENLABS_KEY = os.environ.get("ELEVENLABS_API_KEY", "")

# Map 20 personas to OpenAI's 6 tts-1 voices: alloy, echo, fable, onyx, nova, shimmer
OPENAI_VOICE_FALLBACK = {
    "persona_1":  "onyx",    "persona_2":  "shimmer",
    "persona_3":  "echo",    "persona_4":  "onyx",
    "persona_5":  "fable",   "persona_6":  "echo",
    "persona_7":  "fable",   "persona_8":  "shimmer",
    "persona_9":  "nova",    "persona_10": "onyx",
    "persona_11": "echo",    "persona_12": "alloy",
    "persona_13": "nova",    "persona_14": "shimmer",
    "persona_15": "nova",    "persona_16": "echo",
    "persona_17": "fable",   "persona_18": "onyx",
    "persona_19": "shimmer", "persona_20": "alloy",
    # Premium personas — picked for maximum vibe difference vs. their inspiration
    "persona_p1": "onyx",    # Big Tony — deep
    "persona_p2": "echo",    # Gl1tchKing — bright tech
    "persona_p3": "shimmer", # Mama Sazón — diva
    "persona_p4": "onyx",    # The Reverend — deep, slow
    "persona_p5": "fable",   # King Lavish — sharp punch
}
_OPENAI_VALID = {"alloy", "echo", "fable", "onyx", "nova", "shimmer"}


async def synthesize_line(
    text: str,
    persona_id: str,
    persona_meta: Optional[dict],
    user_elevenlabs_key: Optional[str],
    user_openai_key: Optional[str],
    premium_voices_unlocked: bool = False,
) -> Tuple[str, str]:
    """Returns (relative_audio_url, provider_used)."""
    audio_bytes: Optional[bytes] = None
    provider = "none"

    # Use BYOK first; if user has Premium Voice Pack unlocked and we have a hosted key, use it.
    eleven_key = user_elevenlabs_key or (HOSTED_ELEVENLABS_KEY if premium_voices_unlocked else None)

    if eleven_key:
        try:
            audio_bytes = await synthesize_tts_elevenlabs(
                api_key=eleven_key, text=text, persona_id=persona_id
            )
            provider = "elevenlabs"
        except Exception as e:
            log.warning("ElevenLabs synth failed (%s); falling back to OpenAI TTS.", e)

    if audio_bytes is None:
        voice = OPENAI_VOICE_FALLBACK.get(persona_id, "onyx")
        if voice not in _OPENAI_VALID:
            voice = "onyx"
        # Vary speed by persona cadence to differentiate voices using the same TTS voice
        speed = 1.0
        if persona_meta:
            rate = float(((persona_meta.get("speech") or {}).get("rate")) or 1.0)
            # Clamp & nudge so voices feel distinct (0.85..1.25 typical)
            speed = max(0.85, min(1.25, rate))
        try:
            audio_bytes = await synthesize_tts_openai(
                text=text, voice=voice, speed=speed, byok_key=user_openai_key
            )
            provider = "openai"
        except Exception as e:
            log.exception("OpenAI TTS failed: %s", e)
            raise

    filename = f"{persona_id}_{uuid.uuid4().hex}.mp3"
    path = AUDIO_DIR / filename
    path.write_bytes(audio_bytes)
    return f"/api/audio/{filename}", provider
