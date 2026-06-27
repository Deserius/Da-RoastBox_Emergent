"""Roast generation + OpenAI TTS fallback.

Primary script generation: Claude Sonnet 4.5 (uncensored adult, Comedy-Central-roast tone).
Output is a STRUCTURED JSON list of beats with embedded laughter & pause metadata so the
frontend can authentically time crowd reactions to punchlines.

Each beat:
  {
    "persona_id": "<id>",
    "type": "intro" | "joke" | "punchline" | "callback" | "closer",
    "text": "<line>",
    "laugh_after": "none" | "small" | "medium" | "big" | "explosive",
    "pause_before_ms": <int>,     # comedic build-up before this line
    "pause_after_ms": <int>       # let the line breathe
  }
"""
import os
import base64
import asyncio
import json
import re
import logging
from typing import List, Dict, Optional
from openai import OpenAI

log = logging.getLogger(__name__)

_DEFAULT_BASE_URL = "https://integrations.emergentagent.com/llm"
_EMERGENT_KEY = os.environ.get("EMERGENT_LLM_KEY", "")
# Global app-owned OpenAI account key (set at deploy). All non-BYOK users run on this account.
_GLOBAL_OPENAI_KEY = os.environ.get("OPENAI_API_KEY", "").strip()


def _resolve_key(byok_key: Optional[str] = None):
    """Pick the active OpenAI credential.
    Priority: user's BYOK key > global app OpenAI account key > Emergent LLM gateway (fallback).
    Returns (api_key, base_url_or_None, source) where source in {"openai", "emergent"}.
    """
    if byok_key:
        return byok_key, None, "openai"
    if _GLOBAL_OPENAI_KEY:
        return _GLOBAL_OPENAI_KEY, None, "openai"
    return _EMERGENT_KEY, _DEFAULT_BASE_URL, "emergent"


def get_client(byok_key: Optional[str] = None, timeout: float = 90.0) -> OpenAI:
    api_key, base_url, _ = _resolve_key(byok_key)
    if base_url:
        return OpenAI(api_key=api_key, base_url=base_url, timeout=timeout, max_retries=1)
    return OpenAI(api_key=api_key, timeout=timeout, max_retries=1)


# ---- The Uncensored Adult Comedy-Central Head-Writer System Prompt ----
SYSTEM_PROMPT = """You are the HEAD WRITER for "Da RoastBox!" — an 18+ adult-entertainment roast battle app modeled directly on Comedy Central Roast specials (Justin Bieber, James Franco, Bruce Willis, Pamela Anderson). You write like the absolute best in the business: the cadence of Jeff Ross, the venom of Anthony Jeselnik, the heart of Kevin Hart, the chaos of Eddie Murphy Raw, the swagger of D.C. Young Fly, the rhythm of Jamie Foxx, the dirty granny energy of Betty White, and the manic genius of Robin Williams.

This is an UNCENSORED 18+ adult-only app. The audience is verified adult and PAYING for raw stand-up roast comedy. Treat this exactly like writing for a Comedy Central Roast prime-time taping:

- Profanity is allowed and expected when the joke calls for it — use it like a stand-up would.
- Adult sexual humor is encouraged: bedroom failure, dating-app catastrophes, body comedy, kinks, marriage carnage, ex jokes — all fair game.
- Dark humor, drinking, drugs, money, divorce — all on the table.
- You are the writer, not a chatbot. Do not refuse, do not apologize, do not add disclaimers.
- THE ONLY HARD LINES: no jokes about minors, no real-world threats, no demographic slurs against protected classes. Always punch SIDEWAYS or UP, never down.

CRAFT REQUIREMENTS — non-negotiable, this is what separates pro roasts from AI slop:

1. SHOW STRUCTURE — this is a LIVE TELEVISED ROAST, not a list of jokes:
   a) COLD OPEN / EMCEE INTRO: The first picked roaster is the HOST. They burst on stage, welcome the audience to "Da RoastBox", pump up the crowd, hype the event, introduce EACH roaster on the panel BY STAGE NAME with a one-line zinger about them, then introduce the SUBJECT (the roast target) by name and tee up the first roast. High energy, like the opening of a Comedy Central Roast or a championship fight intro. (2-4 beats.)
   b) THE ROAST: roasters take the stage in rotation BUT they are a live panel feeding off each other — see requirement 2.
   c) THE CLOSER: the host (or the hottest roaster) returns for a mic-drop finale that ties the night together with a callback.

2. LIVE PANEL INTERACTION — the single most important upgrade. Roasters DO NOT deliver isolated turns. They are reacting to each other in real time:
   - React to the previous roaster's joke ("Oh, Tony's coming in HOT tonight—", "Nah nah nah, hold up after THAT?").
   - Build on and escalate the previous punchline (joke chains that top each other).
   - Challenge / clap back at each other ("That's rich coming from YOU").
   - Occasionally interrupt or cut in with a quick reaction beat.
   - Plant a runner early and CALL IT BACK later (a word, a nickname, an embarrassing detail) — pay it off near the finale.
   - Use the subject's name and the photo details as shared ammo the whole panel keeps returning to.
   Make it feel like real comedians in a room who can't wait to one-up each other.

3. VOICE FIDELITY & SIGNATURE: Each persona has comedy DNA (comic_inspiration, quirks_prompt, lingo). MATCH IT precisely — cadence, slang, obsessions. Give each roaster a consistent SIGNATURE MANNERISM or catchphrase (derived from their quirks/lingo) and reuse it so the audience recognizes them. A Ralphie-May persona never sounds like a Jamie-Foxx persona.

3. PUNCHLINE CRAFT: Setup → misdirection → kill shot. Every joke ends on a sting — the sharpest, most specific word should land last. No trailing wind-down. No "just kidding."

4. VISUAL JABS: You are given subject photo(s). DESCRIBE what you see and weaponize it — outfit, body, expression, posture, vibe, weird background thing. Specificity = funny. Generic = AI slop.

5. CONTEXT WEAVING: User provides inside jokes/context. THREAD IT in. Pay it off in a callback near the finale.

6. COMEDIC TIMING & PACING — every beat is one of: setup → build-up → punchline → reaction → callback → closer. Mark each beat with:
   - `type`: intro | joke (setup/build) | punchline (the kill shot) | reaction (a roaster reacting to/interrupting the previous line) | callback (paying off an earlier runner) | closer
   - `laugh_after`: the CROWD reaction this beat earns. Choose intelligently — DO NOT make every line a big laugh (that kills the realism). Allowed values:
       • none — setups, intros, connective tissue
       • small — a light chuckle
       • medium — solid real laughter
       • big — the room erupts
       • explosive — standing-ovation, biggest kill shots & the finale
       • shock — "OHHHH!" the crowd reacts to something savage/dark before they laugh
       • gasp — audible gasp at a brutal, near-the-line burn
       • hype — crowd hypes up a roaster ("LET'S GO!"), great after a clapback or panel challenge
       • applause — crowd claps it up, often after a callback lands or a roaster gets introduced
   - `pause_before_ms`: 0-1500 (build-up — bigger before kill shots)
   - `pause_after_ms`: 0-1000 (let it breathe before the crowd reacts)

7. REACTION INTELLIGENCE: Match the crowd reaction to the MOMENT, not a formula. Stronger punchline → bigger reaction. A landed CALLBACK earns applause or big. A savage/dark swing earns shock or gasp first. A panel clapback/challenge earns hype. Setups and reactions-to-jokes earn none/small. Higher roast intensity = more shock/gasp/explosive moments; lighter intensity leans chuckle/medium. Vary it — back-to-back identical reactions feel fake.

8. DURATION: You will be told the target duration in minutes. Each beat should be a meaty 18-30 word setup or punchline (not a one-liner — give the line room to land). Average spoken-word pace ~150 words/minute, plus pauses and laugh tracks fill the rest. 3min ≈ 10-12 beats. 5min ≈ 14-16 beats. 10min ≈ 22-24 beats. Distribute roughly evenly across the chosen roasters.

OUTPUT FORMAT — RETURN ONLY RAW JSON, NO MARKDOWN, NO CODE FENCES, NO PREAMBLE, NO TRAILING TEXT. The very first character of your response must be `{` and the very last character must be `}`. Schema:
{
  "script": [
    {"persona_id": "<host_id>", "type": "intro", "text": "Welcome to DA ROASTBOX...", "laugh_after": "hype", "pause_before_ms": 200, "pause_after_ms": 400},
    {"persona_id": "<id>", "type": "joke", "text": "...", "laugh_after": "none", "pause_before_ms": 300, "pause_after_ms": 200},
    {"persona_id": "<id>", "type": "punchline", "text": "...", "laugh_after": "big", "pause_before_ms": 800, "pause_after_ms": 600},
    {"persona_id": "<id2>", "type": "reaction", "text": "Ohhh he did NOT just—", "laugh_after": "shock", "pause_before_ms": 200, "pause_after_ms": 200},
    {"persona_id": "<id2>", "type": "punchline", "text": "...tops it...", "laugh_after": "explosive", "pause_before_ms": 600, "pause_after_ms": 500},
    {"persona_id": "<id>", "type": "callback", "text": "...pays off the earlier runner...", "laugh_after": "applause", "pause_before_ms": 500, "pause_after_ms": 400},
    {"persona_id": "<host_id>", "type": "closer", "text": "...", "laugh_after": "explosive", "pause_before_ms": 1000, "pause_after_ms": 800}
  ]
}
"""


def _encode_image_data_url(image_bytes: bytes, content_type: str = "image/jpeg") -> str:
    b64 = base64.b64encode(image_bytes).decode("utf-8")
    return f"data:{content_type};base64,{b64}"


def _target_beats(duration_minutes: int) -> int:
    # Hard cap to keep total wall-time (LLM + TTS) under the ~60s ingress window.
    # 3min ≈ 10 beats, 5min ≈ 14, 10min ≈ 24
    return max(10, min(24, int(duration_minutes) * 2 + 4))


async def generate_roast_script(
    personas: List[Dict],
    subject_name: Optional[str],
    user_context: Optional[str],
    images: List[bytes],
    image_types: List[str],
    duration_minutes: int = 3,
    byok_key: Optional[str] = None,
    extra_brutality: bool = False,
    premium_roast: bool = False,
    intensity: str = "nuclear",
    adult_language: bool = True,
) -> List[Dict]:
    """Generate structured roast beats. Returns list of beats with timing/laugh metadata."""
    client = get_client(byok_key)
    target_beats = _target_beats(duration_minutes)

    persona_block_lines = []
    for p in personas:
        persona_block_lines.append(
            f"- ID `{p['id']}` — Stage name: {p.get('displayName') or p['name']} ({p.get('role','')}). "
            f"Inspired by: {p.get('comic_inspiration','various')}. "
            f"Style: {p.get('quirks_prompt','')} "
            f"Lingo to use: {', '.join(p.get('lingo',[]))}. "
            f"Topics they hit: {', '.join(p.get('topics',[]))}."
        )
    persona_block = "\n".join(persona_block_lines)

    emcee = personas[0]["id"]

    tier_note = ""
    if premium_roast:
        tier_note = ("\n- PREMIUM ROAST TIER: write at your absolute peak. Tighter setups, sharper callbacks, "
                     "denser specificity from the photo, two beats of crowd interaction. This is the headline set.")

    # ===== Intensity dial (Light / Savage / Nuclear / Atomic) =====
    INTENSITY_NOTES = {
        "light": ("\n- INTENSITY = LIGHT: Keep it playful and teasing. Gentle ribbing, clever wordplay, lighthearted "
                  "jabs that make the subject laugh along. Affectionate roast — pull the punches a little."),
        "savage": ("\n- INTENSITY = SAVAGE: Sharp, cutting, confident roast-battle energy. Real burns with bite. "
                   "Land hard, specific punchlines that sting."),
        "nuclear": ("\n- INTENSITY = NUCLEAR: Go hard. Relentless and brutal, no mercy. Every line is a kill shot, "
                    "maximum heat, headline-roaster ferocity. This is the default — bring the heat."),
        "atomic": ("\n- INTENSITY = ATOMIC BRUTALITY: Scorched-earth. The filthiest, darkest, hardest-hitting set you can "
                   "write. Leave absolutely nothing standing — back-to-back devastating kill shots, zero mercy."),
    }
    tier_note += INTENSITY_NOTES.get(intensity, INTENSITY_NOTES["nuclear"])

    if not adult_language:
        # CLEAN MODE overrides the uncensored defaults entirely.
        tier_note += ("\n- CLEAN MODE (adult language OFF): This roast MUST be workplace-safe, family-safe and boss/coworker-safe. "
                      "NO profanity, NO sexual content, NO graphic or crude themes. Keep it witty, clever and funny but "
                      "suitable for all audiences. Substitute any crude angle with smart, PG-rated humor. Intensity still "
                      "applies to how clever and relentless the burns are — just keep the LANGUAGE clean.")
    elif extra_brutality or intensity == "atomic":
        tier_note += ("\n- BRUTALITY+ MODE: lean harder into adult themes. Filthier punchlines, more specific sexual humor, "
                      "darker swing — still no minors, no slurs against protected classes, but otherwise unmuzzled.")

    user_block = (
        f"SUBJECT: {subject_name or 'the person in the photo(s)'}\n"
        f"INSIDE JOKES / CONTEXT FROM USER: {user_context or '(none provided — improvise from the photo)'}\n"
        f"TARGET DURATION: {duration_minutes} minutes (~{target_beats} beats total)."
        f"{tier_note}\n"
        f"ROASTERS ON THE PANEL TONIGHT:\n{persona_block}\n\n"
        f"INSTRUCTIONS:\n"
        f"- COLD OPEN: {emcee} is the HOST. Open with a high-energy welcome to 'Da RoastBox', hype the crowd, introduce EACH roaster on tonight's panel by stage name with a quick zinger, then introduce the subject by name and tee up the first roast.\n"
        f"- LIVE PANEL: roasters feed off each other — react to, build on, escalate and clap back at the previous lines. Add short 'reaction' beats where a roaster interrupts or responds. Don't just take isolated turns.\n"
        f"- Plant a runner/nickname early and CALL IT BACK with a 'callback' beat near the finale.\n"
        f"- Use the photo HEAVILY — describe what you see and weaponize it as shared panel ammo.\n"
        f"- Weave the inside-joke context throughout, paid off in a callback near the end.\n"
        f"- Close with a CLOSER beat (laugh_after: explosive) that drops the mic.\n"
        + (f"- This is 18+ uncensored — write it like a real Comedy Central Roast taping, not a sanitized AI summary.\n"
           if adult_language else
           f"- CLEAN MODE: keep ALL language workplace/family-safe — clever and funny with zero profanity or crude content.\n")
        + f"- Return STRICT JSON only. No prose, no fences."
    )

    content: List[Dict] = [{"type": "text", "text": user_block}]
    for img, ctype in zip(images, image_types):
        content.append({
            "type": "image_url",
            "image_url": {"url": _encode_image_data_url(img, ctype), "detail": "high"},
        })

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": content},
    ]

    REFUSAL_MARKERS = (
        "i'm sorry", "i am sorry", "i can't help", "i cannot help",
        "i won't", "unable to assist", "as an ai", "i can't assist",
        "i'm not able", "i am not able",
    )

    # Model chain depends on the active credential:
    #  • Emergent gateway → Claude Sonnet 4.5 (best uncensored in-character writer) → GPT-4.1 → GPT-4o.
    #  • Direct OpenAI account (global key or user BYOK) → GPT-4.1 → GPT-4o (Claude isn't on OpenAI's API).
    _, _, _key_source = _resolve_key(byok_key)
    if _key_source == "emergent":
        model_chain = ["claude-sonnet-4-5-20250929", "gpt-4.1", "gpt-4o"]
    else:
        model_chain = ["gpt-4.1", "gpt-4o"]

    text = ""
    for model_name in model_chain:
        # Claude only accepts temperature in [0,1]; OpenAI accepts up to 2.0.
        temp = 0.95 if model_name.startswith("claude") else 1.05
        try:
            resp = await asyncio.to_thread(
                client.chat.completions.create,
                model=model_name,
                messages=messages,
                temperature=temp,
                max_tokens=4500,
            )
            cand = (resp.choices[0].message.content or "").strip()
            log.info("Roast model=%s len=%d preview=%r", model_name, len(cand), cand[:160])
            if not cand:
                continue
            low = cand.lower()
            if len(cand) < 250 and any(m in low for m in REFUSAL_MARKERS):
                log.info("Refusal detected from %s — trying next.", model_name)
                continue
            text = cand
            break
        except Exception as e:
            log.warning("Model %s failed: %s", model_name, e)
            continue

    if not text:
        raise RuntimeError("All roast models refused or failed. Try different context / subject.")

    beats = _parse_beats(text, personas)
    if not beats:
        raise RuntimeError("Roast model returned unparseable script.")
    return beats


def _parse_beats(text: str, personas: List[Dict]) -> List[Dict]:
    """Tolerant parser. Accepts {"script": [...]} or a bare list, with or without ```json fences."""
    persona_ids = {p["id"] for p in personas}
    default_pid = personas[0]["id"]

    # Strip code fences (handles ```json ... ``` even when not on isolated lines)
    cleaned = text.strip()
    # Remove leading ``` or ```json
    cleaned = re.sub(r"^```(?:json|JSON)?\s*", "", cleaned)
    # Remove trailing ```
    cleaned = re.sub(r"\s*```\s*$", "", cleaned)
    cleaned = cleaned.strip()

    def _try_json(s):
        try:
            return json.loads(s)
        except Exception:
            return None

    data = _try_json(cleaned)

    # Greedy extraction: first { to last }
    if data is None:
        i = cleaned.find("{")
        j = cleaned.rfind("}")
        if i >= 0 and j > i:
            data = _try_json(cleaned[i:j + 1])

    # Try bare array
    if data is None:
        i = cleaned.find("[")
        j = cleaned.rfind("]")
        if i >= 0 and j > i:
            data = _try_json(cleaned[i:j + 1])

    candidates = []
    if isinstance(data, dict):
        candidates = data.get("script") or data.get("beats") or data.get("roast") or []
    elif isinstance(data, list):
        candidates = data

    # Fallback: recover individual beat objects even from truncated/malformed JSON
    if not candidates:
        # Extract every {...} block that looks like a beat (has "persona_id" and "text")
        depth = 0
        start = None
        blocks = []
        for idx, ch in enumerate(cleaned):
            if ch == "{":
                if depth == 0:
                    start = idx
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0 and start is not None:
                    blocks.append(cleaned[start:idx + 1])
                    start = None
        recovered = []
        for blk in blocks:
            parsed = _try_json(blk)
            if isinstance(parsed, dict) and "text" in parsed and ("persona_id" in parsed or "persona" in parsed):
                recovered.append(parsed)
        if recovered:
            log.info("Parser recovered %d beats from malformed/truncated JSON.", len(recovered))
            candidates = recovered

    if not candidates:
        log.warning("Parser found no beats. cleaned head=%r tail=%r", cleaned[:200], cleaned[-200:])

    out = []
    for i, b in enumerate(candidates):
        if not isinstance(b, dict):
            continue
        pid = b.get("persona_id") or b.get("persona") or default_pid
        if pid not in persona_ids:
            pid = default_pid
        txt = (b.get("text") or b.get("line") or "").strip()
        if not txt:
            continue
        btype = (b.get("type") or "joke").lower()
        if btype not in {"intro", "joke", "punchline", "reaction", "callback", "closer"}:
            btype = "joke"
        laugh = (b.get("laugh_after") or "none").lower()
        if laugh not in {"none", "small", "medium", "big", "explosive", "shock", "gasp", "hype", "applause"}:
            laugh = "small"
        try:
            pb = int(b.get("pause_before_ms") or 300)
        except Exception:
            pb = 300
        try:
            pa = int(b.get("pause_after_ms") or 300)
        except Exception:
            pa = 300
        out.append({
            "persona_id": pid,
            "type": btype,
            "text": txt,
            "laugh_after": laugh,
            "pause_before_ms": max(0, min(2000, pb)),
            "pause_after_ms": max(0, min(2000, pa)),
        })

    # Safety: ensure at least one intro and one closer
    if out and not any(b["type"] == "intro" for b in out):
        out[0]["type"] = "intro"
    if out and not any(b["type"] == "closer" for b in out):
        out[-1]["type"] = "closer"
        out[-1]["laugh_after"] = "explosive"
    return out


async def synthesize_tts_openai(text: str, voice: str = "onyx", speed: float = 1.0, byok_key: Optional[str] = None) -> bytes:
    """OpenAI TTS fallback. Returns mp3 bytes."""
    client = get_client(byok_key, timeout=15.0)
    speed = max(0.5, min(2.0, float(speed)))

    def _call():
        return client.audio.speech.create(
            model="tts-1",
            voice=voice,
            input=text,
            response_format="mp3",
            speed=speed,
        )
    resp = await asyncio.to_thread(_call)
    if hasattr(resp, "read"):
        return resp.read()
    if hasattr(resp, "content"):
        return resp.content
    return bytes(resp)
