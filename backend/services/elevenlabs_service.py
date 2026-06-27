"""ElevenLabs TTS service for distinct persona voices (BYOK)."""
import asyncio
import logging
from typing import Optional
from elevenlabs.client import ElevenLabs
from elevenlabs import VoiceSettings

log = logging.getLogger(__name__)

# Curated distinct voice IDs from ElevenLabs default library, mapped to persona traits.
# Each is chosen to feel distinct in pitch / vibe.
PERSONA_VOICE_MAP = {
    "persona_1":  ("nPczCjzI2devNBz1zQrb", 1.00, 0.55),  # Brian, smooth charismatic
    "persona_2":  ("XrExE9yKIg1WjnnlVkGX", 1.05, 0.65),  # Matilda, granny snap
    "persona_3":  ("yoZ06aMxZJJ28mfd3POQ", 1.15, 0.40),  # Sam, glitch chaos
    "persona_4":  ("CwhRBWXzGAHq8TQ4Fs17", 0.95, 0.55),  # Roger, corp baritone
    "persona_5":  ("VR6AewLTigWG4xSOukaG", 1.05, 0.55),  # Arnold, street poet
    "persona_6":  ("TX3LPaxmHKxFdv7VOQHJ", 1.15, 0.35),  # Liam, gamer
    "persona_7":  ("ErXwobaYiN019PkySvjV", 0.90, 0.70),  # Antoni, zen calm
    "persona_8":  ("FGY2WhTYpPnrIDTdsKH5", 1.20, 0.45),  # Laura, theatrical
    "persona_9":  ("XB0fDUnXU5powFXDhCwa", 1.05, 0.55),  # Charlotte, barista
    "persona_10": ("onwK4e9ZLuTAKqWW03F9", 0.95, 0.55),  # Daniel, announcer
    "persona_11": ("flq6f7yk4E4fJM5XTYuZ", 1.10, 0.40),  # Michael, mad scientist
    "persona_12": ("pNInz6obpgDQGcFmaJgB", 1.00, 0.60),  # Adam, chill dj
    "persona_13": ("oWAxZDx7w5VEj9dCyTzz", 1.15, 0.50),  # Grace, motivator
    "persona_14": ("ThT5KcBeYPX3keUQqHPh", 1.20, 0.65),  # Dorothy, royal
    "persona_15": ("AZnzlk1XvdvUeBnXmlld", 1.10, 0.65),  # Domi, therapist
    "persona_16": ("IKne3meq5aSn9XLyUdCD", 1.05, 0.40),  # Charlie, festival mc
    "persona_17": ("g5CIjZEefAph4nQFvHAz", 0.95, 0.60),  # Ethan, critic dry
    "persona_18": ("bIHbv24MWmeRgasZH58o", 0.95, 0.45),  # Will, gym goblin
    "persona_19": ("LcfcDJNUP1GQjkzn1xUU", 1.10, 0.55),  # Emily, cosmic bard
    "persona_20": ("SOYHLrjzK2X1ezoPC6cr", 1.00, 0.70),  # Harry, minimalist
    # Premium personas
    "persona_p1": ("nPczCjzI2devNBz1zQrb", 0.92, 0.55),  # Big Tony — Brian
    "persona_p2": ("yoZ06aMxZJJ28mfd3POQ", 1.10, 0.35),  # Gl1tchKing — Sam
    "persona_p3": ("FGY2WhTYpPnrIDTdsKH5", 1.12, 0.50),  # Mama Sazón — Laura diva
    "persona_p4": ("onwK4e9ZLuTAKqWW03F9", 0.85, 0.70),  # The Reverend — Daniel deep slow
    "persona_p5": ("IKne3meq5aSn9XLyUdCD", 1.05, 0.45),  # King Lavish — Charlie punchy
}


async def synthesize_tts_elevenlabs(
    api_key: str,
    text: str,
    persona_id: str,
) -> bytes:
    """Synthesize text via ElevenLabs using mapped persona voice."""
    voice_id, _pitch_hint, stability = PERSONA_VOICE_MAP.get(
        persona_id, (PERSONA_VOICE_MAP["persona_1"])
    )

    client = ElevenLabs(api_key=api_key)
    settings = VoiceSettings(
        stability=stability,
        similarity_boost=0.75,
        style=0.55,
        use_speaker_boost=True,
    )

    def _call():
        chunks = client.text_to_speech.convert(
            text=text,
            voice_id=voice_id,
            model_id="eleven_multilingual_v2",
            output_format="mp3_44100_128",
            voice_settings=settings,
        )
        return b"".join(chunks)

    return await asyncio.to_thread(_call)
