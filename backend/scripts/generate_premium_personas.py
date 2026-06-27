"""One-shot script to generate 5 premium persona portraits via Gemini Nano Banana."""
import asyncio
import os
import base64
import sys
from pathlib import Path
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")

from emergentintegrations.llm.chat import LlmChat, UserMessage

OUT_DIR = Path("/app/frontend/public/assets/personas")
OUT_DIR.mkdir(parents=True, exist_ok=True)

STYLE_PREFIX = (
    "Comic-book bust portrait of a stand-up roast battle comedian character, "
    "square 1:1 frame, expressive face, exaggerated cartoon features, vibrant color palette, "
    "graffiti / urban backdrop, bold ink outlines, cinematic spotlight. Centered head & shoulders. "
    "No text. No logos. No watermarks. Single character per image."
)

PREMIUM_PERSONAS = [
    {
        "id": "persona_p1",
        "filename": "persona_p1.png",
        "prompt": "Diamond-mouthed mob boss roaster wearing a velvet smoking jacket and chunky gold chains, smirking with a lit cigar, jewel-tone purple background. Vibe: rich, dangerous, smug.",
    },
    {
        "id": "persona_p2",
        "filename": "persona_p2.png",
        "prompt": "Cyberpunk hacker comedian with neon-pink hair, holographic visor over one eye, leather jacket with circuit patterns, glitch effects swirling behind. Vibe: chaotic, anarchic, terminally online.",
    },
    {
        "id": "persona_p3",
        "filename": "persona_p3.png",
        "prompt": "Telenovela diva roaster in a glittering red gown and feather boa, dramatic eyeshadow, holding a martini glass, theatrical curtain backdrop with stage lights. Vibe: melodramatic, savage, queen energy.",
    },
    {
        "id": "persona_p4",
        "filename": "persona_p4.png",
        "prompt": "Voodoo bayou shaman roaster wearing a top hat with feathers, skull face paint, smoke and candles around, swamp moss backdrop. Vibe: ominous, mystical, ice-cold delivery.",
    },
    {
        "id": "persona_p5",
        "filename": "persona_p5.png",
        "prompt": "Rolls-Royce drill rapper roaster in designer fur coat, diamond grill, gold chains stacked with luxury logos, money-rain backdrop. Vibe: flex king, opulent, ruthless punchlines.",
    },
]


async def gen_one(api_key: str, p: dict) -> bool:
    out_path = OUT_DIR / p["filename"]
    if out_path.exists() and out_path.stat().st_size > 10_000:
        print(f"SKIP exists: {p['id']}")
        return True
    try:
        chat = LlmChat(
            api_key=api_key,
            session_id=f"roastbox-persona-{p['id']}",
            system_message="You generate single-character comic book bust portraits of roast battle comedians.",
        )
        chat.with_model("gemini", "gemini-3.1-flash-image-preview").with_params(
            modalities=["image", "text"]
        )
        msg = UserMessage(text=f"{STYLE_PREFIX}\n\nCharacter: {p['prompt']}")
        text, images = await chat.send_message_multimodal_response(msg)
        if not images:
            print(f"FAIL no image: {p['id']} text={text[:80] if text else ''}")
            return False
        img = images[0]
        out_path.write_bytes(base64.b64decode(img["data"]))
        print(f"OK saved {out_path} ({out_path.stat().st_size} bytes)")
        return True
    except Exception as e:
        print(f"ERR {p['id']}: {e}")
        return False


async def main():
    api_key = os.getenv("EMERGENT_LLM_KEY")
    if not api_key:
        print("Missing EMERGENT_LLM_KEY"); sys.exit(1)
    results = []
    for p in PREMIUM_PERSONAS:
        ok = await gen_one(api_key, p)
        results.append(ok)
    print(f"DONE: {sum(results)}/{len(results)} generated")


if __name__ == "__main__":
    asyncio.run(main())
