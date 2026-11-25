import asyncio
import random
import re
import subprocess
import wave
from pathlib import Path

import numpy as np
from google.genai import types

from modules.cloud_queue import load_cloud_queue
from modules.gemini_client import generate_json_resilient, get_client

BASE_DIR = Path(__file__).resolve().parent.parent
TEMP_DIR = BASE_DIR / "temp"
TEMP_DIR.mkdir(parents=True, exist_ok=True)

CATEGORIES = [
    "jaun_elia",
    "osho",
    "legendary_shayars",
    "real_life_facts",
    "late_night",
    "mindset",
]

CATEGORY_PROMPTS = {
    "jaun_elia": (
        "Pick an authentic, iconic, deeply emotional real shayari/couplet by legendary poet Jaun Elia "
        "(credit '— Jaun Elia' naturally in the final line or POV) and expand its deep late-night feeling "
        "into a soulful 30-second poetic monologue in Hindi."
    ),
    "osho": (
        "Pick a real, mind-opening, iconic truth/dialogue by Osho about silence, attachment, loneliness, "
        "society, or inner freedom (credit '— Osho' naturally) and narrate it slowly like a deep late-night realization."
    ),
    "legendary_shayars": (
        "Pick an authentic, timeless real shayari by one of the greatest legendary shayars — Mirza Ghalib, "
        "Gulzar, Rahat Indori, Ahmad Faraz, or Faiz Ahmad Faiz (clearly mention the shayar's name) — "
        "and weave its goosebump-inducing meaning into a 30-second late-night Hindi narration."
    ),
    "real_life_facts": (
        "Share 2-3 brutal, eye-opening, real human psychology & life reality facts in poetic Hindi "
        "that hit hard at 2 AM (e.g., how silence reveals people, why overthinkers feel deeper, harsh truth of growth)."
    ),
    "late_night": "Relatable 2 AM late-night overthinking, silence, and emotional peace thoughts in poetic Hindi.",
    "mindset": "Powerful calm stoic Hindi monologue on silent hard work, self-respect, and discipline.",
}

GEMINI_TTS_MODELS = [
    "gemini-2.5-flash-preview-tts",
    "gemini-3.1-flash-tts-preview",
    "gemini-3.8-flash-tts",
]


def synthesize_original_lofi_beat(out_wav: Path, duration: float):
    """100% original copyright-free warm late-night Lo-Fi Rhodes + rain + soft beat."""
    sr = 44100
    n = int(sr * duration)

    chords = [
        [220.00, 261.63, 329.63, 392.00],  # Am7
        [174.61, 220.00, 261.63, 329.63],  # Fmaj7
        [130.81, 196.00, 246.94, 329.63],  # Cmaj7
        [196.00, 246.94, 293.66, 329.63],  # G6
    ]
    chord_len = 4.0
    pad = np.zeros(n, dtype=np.float64)
    bass = np.zeros(n, dtype=np.float64)

    for idx in range(int(np.ceil(duration / chord_len))):
        s_i = int(idx * chord_len * sr)
        e_i = min(n, int((idx + 1) * chord_len * sr))
        if s_i >= n:
            break
        lt = np.linspace(0, (e_i - s_i) / sr, e_i - s_i, endpoint=False)
        env = np.minimum(1.0, lt / 0.18) * np.exp(-lt * 0.45)
        notes = chords[idx % len(chords)]
        layer = np.zeros_like(lt)
        for f in notes:
            layer += 0.22 * np.sin(2 * np.pi * f * lt) + 0.06 * np.sin(4 * np.pi * f * lt)
        pad[s_i:e_i] += layer * env
        bass[s_i:e_i] += 0.28 * np.sin(2 * np.pi * (notes[0] / 2.0) * lt) * np.exp(-lt * 0.6)

    beat_sec = 60.0 / 75.0
    drums = np.zeros(n, dtype=np.float64)
    rng = np.random.default_rng(random.randint(1, 9999))
    for b in range(int(duration / beat_sec)):
        pos = int(b * beat_sec * sr)
        if b % 2 == 0:
            klen = min(int(0.18 * sr), n - pos)
            kt = np.linspace(0, klen / sr, klen, endpoint=False)
            freq = 115 * np.exp(-kt * 22) + 42
            phase = 2 * np.pi * np.cumsum(freq) / sr
            drums[pos : pos + klen] += 0.34 * np.sin(phase) * np.exp(-kt * 14)
        else:
            slen = min(int(0.12 * sr), n - pos)
            st = np.linspace(0, slen / sr, slen, endpoint=False)
            drums[pos : pos + slen] += 0.11 * rng.normal(0, 1, slen) * np.exp(-st * 26)

    rain = rng.normal(0, 0.018, n)
    rain = np.convolve(rain, np.ones(12) / 12.0, mode="same")

    mix = (pad * 0.55) + (bass * 0.45) + (drums * 0.44) + rain
    fade_in = min(int(1.2 * sr), n)
    fade_out = min(int(2.0 * sr), n)
    mix[:fade_in] *= np.linspace(0, 1, fade_in)
    mix[-fade_out:] *= np.linspace(1, 0, fade_out)

    peak = np.max(np.abs(mix)) or 1.0
    mix = np.clip((mix / peak) * 0.72, -0.98, 0.98)
    pcm = (mix * 32767).astype("<i2")

    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def _generate_charon_voice_wav(spoken_hindi: str, out_wav: Path) -> bool:
    client = get_client()
    tts_prompt = (
        "Speak this Hindi poetry/monologue in a deep, warm, slow, emotional late-night "
        "male narrator voice with natural pauses between lines. Do not add any intro or extra words:\n\n"
        f"{spoken_hindi}"
    )
    for model_name in GEMINI_TTS_MODELS:
        try:
            print(f"🎙️ Generating Charon voice via {model_name}...")
            resp = client.models.generate_content(
                model=model_name,
                contents=tts_prompt,
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Charon")
                        )
                    ),
                ),
            )
            parts = resp.candidates[0].content.parts
            audio_bytes = None
            for part in parts:
                if getattr(part, "inline_data", None) and part.inline_data.data:
                    audio_bytes = part.inline_data.data
                    break
            if audio_bytes and len(audio_bytes) > 4000:
                with wave.open(str(out_wav), "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(24000)
                    wf.writeframes(audio_bytes)
                print(f"✅ Charon voice ready via {model_name}!")
                return True
        except Exception as e:
            print(f"⚠️ {model_name} TTS failed ({e}), trying next...")
    return False


async def _gen_tts_with_timing(text_hindi: str, voice: str, out_mp3: Path) -> list[dict]:
    import edge_tts

    comm = edge_tts.Communicate(text_hindi, voice=voice, rate="-12%", pitch="-6Hz")
    await comm.save(str(out_mp3))
    return []


def _get_wav_duration_and_active_window(wav_path: Path) -> tuple[float, float, float]:
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        n = wf.getnframes()
        raw = wf.readframes(n)
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    total_dur = len(samples) / float(sr)
    if total_dur < 1.0:
        return 30.0, 0.3, 29.0

    win = max(1, int(sr * 0.05))
    rms = np.sqrt(np.convolve(samples ** 2, np.ones(win) / win, mode="same"))
    thresh = max(0.015, float(np.percentile(rms, 90)) * 0.12)
    active_idx = np.where(rms > thresh)[0]
    if len(active_idx) > 0:
        speech_start = max(0.15, active_idx[0] / float(sr))
        speech_end = min(total_dur - 0.15, active_idx[-1] / float(sr))
    else:
        speech_start, speech_end = 0.4, max(2.0, total_dur - 0.4)
    return total_dur, speech_start, max(speech_start + 2.0, speech_end)


def _align_hinglish_words_to_audio(lines: list[dict], speech_start: float, speech_end: float) -> list[dict]:
    all_line_tokens = []
    for ln in lines:
        hinglish = re.sub(r"[^\x00-\x7F]+", "", str(ln.get("display_hinglish", ""))).strip()
        if not hinglish:
            continue
        high_set = {w.lower().strip(".,!?") for w in (ln.get("high_words") or [])}
        tokens = [tok for tok in hinglish.split() if tok.strip()]
        if tokens:
            all_line_tokens.append((tokens, high_set))

    if not all_line_tokens:
        all_line_tokens = [
            (["Khamoshi", "mein", "jo", "baat", "hoti", "hai"], {"khamoshi", "baat"}),
            (["Wo", "lafzon", "mein", "kabhi", "bayaan", "nahi", "hoti"], {"lafzon", "bayaan"}),
        ]

    line_pause = 0.38
    total_pauses = line_pause * max(0, len(all_line_tokens) - 1)
    speak_span = max(4.0, (speech_end - speech_start) - total_pauses)

    char_weights = [[max(2, len(re.sub(r"[^a-zA-Z0-9]", "", tok))) for tok in tokens] for tokens, _ in all_line_tokens]
    total_chars = sum(sum(cw) for cw in char_weights) or 1

    words_out = []
    cursor = speech_start
    for (tokens, high_set), cws in zip(all_line_tokens, char_weights):
        for tok, cw in zip(tokens, cws):
            dur = max(0.18, (cw / total_chars) * speak_span)
            clean_tok = tok.lower().strip(".,!?")
            wt = "high" if clean_tok in high_set else ("low" if len(clean_tok) <= 3 else "med")
            words_out.append({
                "word": tok, "text": tok,
                "start": round(cursor, 3), "end": round(cursor + dur, 3),
                "weight": wt, "emphasis": wt,
            })
            cursor += dur
        cursor += line_pause

    return words_out


def _get_recent_titles() -> list[str]:
    try:
        items, _ = load_cloud_queue()
        return [str(x.get("title") or x.get("song_title") or "") for x in (items or [])[:20] if x]
    except Exception:
        return []


def generate_monetizable_audio_pack(category: str = None) -> dict:
    chosen_cat = category if category in CATEGORIES else random.choice(CATEGORIES)
    theme_desc = CATEGORY_PROMPTS[chosen_cat]
    recent_titles = _get_recent_titles()
    avoid_block = f"\nNEVER repeat or reuse any of these previous topics/titles: {recent_titles}" if recent_titles else ""

    client = get_client()
    prompt = f"""
You are the creative director for 'RaatKiDhun', a viral Indian Late-Night Aesthetic Shorts/Reels channel.
Create a deeply emotional, goosebump-inducing 30-to-35 second Hindi narration for category: {chosen_cat}.
Direction: {theme_desc}
{avoid_block}

STRICT RULES:
1. Write 7 to 8 short poetic lines (~55 to 70 words total) so when spoken slowly with deep emotion it lasts 28 to 35 seconds.
2. For each line provide:
   - "spoken_hi": Natural Hindi/Urdu in Devanagari with '...' pauses for expressive slow voiceover.
   - "display_hinglish": EXACT same line in PURE ROMANIZED HINGLISH (English letters ONLY, ZERO Devanagari, no emojis).
   - "high_words": 1 or 2 most emotional power words from display_hinglish (exact spelling).
3. "pov_hook": A unique, scroll-stopping POV hook in Romanized Hinglish (max 9 words, e.g. "POV: Jaun Elia ki ye line 2 AM hit karti hai..." or "POV: Osho ne jo sach kaha tha...").
4. "scene_queries": 4 distinct cinematic anime/aesthetic night, rain, city, sky, or silhouette visual search queries (2-4 English words each) matching the exact emotion.
5. "title": Catchy viral title in Hinglish (max 55 chars, include author name like Jaun Elia / Osho / Ghalib if applicable).
6. "mood": One of ["sad", "romantic", "motivational", "lofi_night"].

Return ONLY valid JSON:
{{
  "title": "...",
  "mood": "sad",
  "pov_hook": "POV: ...",
  "lines": [
    {{"spoken_hi": "...", "display_hinglish": "...", "high_words": ["..."]}}
  ],
  "scene_queries": ["rain window night", "lonely street rain", "moonlight dark clouds", "neon city midnight"],
  "caption": "2-line emotional Hinglish caption + 6 hashtags",
  "tags": ["RaatKiDhun", "JaunElia", "Osho", "HindiShayari", "DeepQuotes", "Shorts"]
}}
"""
    data = generate_json_resilient(client, prompt)
    lines = data.get("lines") or []
    spoken_hindi = "\n...\n".join(str(ln.get("spoken_hi", "")).strip() for ln in lines if ln.get("spoken_hi"))
    if not spoken_hindi.strip():
        spoken_hindi = "खामोशी में जो बात होती है... वो लफ्ज़ों में कभी बयाँ नहीं होती..."

    voice_wav = TEMP_DIR / "charon_voice.wav"
    if not _generate_charon_voice_wav(spoken_hindi, voice_wav):
        fallback_mp3 = TEMP_DIR / "fallback_voice.mp3"
        asyncio.run(_gen_tts_with_timing(spoken_hindi, "hi-IN-MadhurNeural", fallback_mp3))
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(fallback_mp3), "-ar", "24000", "-ac", "1", str(voice_wav)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
        )

    voice_dur, sp_start, sp_end = _get_wav_duration_and_active_window(voice_wav)
    total_dur = max(voice_dur + 1.8, 18.0)

    beat_wav = TEMP_DIR / "original_lofi_beat.wav"
    synthesize_original_lofi_beat(beat_wav, total_dur)

    final_audio = TEMP_DIR / "monetize_final_mix.wav"
    filter_complex = (
        "[0:a]aresample=44100,adelay=450|450,highpass=f=75,acompressor=threshold=-18dB:ratio=3:attack=15:release=180,"
        "aecho=0.8:0.85:45:0.18,volume=1.35[v];"
        "[1:a]aresample=44100,volume=0.28[b];"
        "[v][b]amix=inputs=2:duration=longest:dropout_transition=2,loudnorm=I=-14:TP=-1.5:LRA=9[out]"
    )
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(voice_wav), "-i", str(beat_wav),
            "-filter_complex", filter_complex,
            "-map", "[out]", "-t", f"{total_dur:.2f}",
            "-ar", "44100", "-ac", "2", str(final_audio),
        ],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
    )

    words = _align_hinglish_words_to_audio(lines, sp_start + 0.45, sp_end + 0.45)
    print(f"✨ Synced {len(words)} Hinglish words ({chosen_cat}) across {total_dur:.1f}s")

    title = (data.get("title") or "RaatKiDhun Deep Lines").strip()
    mood = (data.get("mood") or "lofi_night").strip()
    pov_hook = re.sub(r"[^\x00-\x7F]+", "", str(data.get("pov_hook") or "POV: 2 AM truth...")).strip()
    tags = data.get("tags") or ["RaatKiDhun", "JaunElia", "Osho", "HindiShayari", "DeepQuotes", "Shorts"]
    caption = data.get("caption") or f"{title}\n\nSave for late nights 🌙🎧 #RaatKiDhun #Shayari"

    return {
        "audio_path": str(final_audio),
        "words": words,
        "duration": round(total_dur, 2),
        "title": title,
        "song_title": title,
        "mood": mood,
        "category": chosen_cat,
        "pov_hook": pov_hook,
        "scene_queries": data.get("scene_queries") or [
            "rain window night", "lonely street rain", "moonlight dark clouds", "neon city midnight"
        ],
        "seo_kit": {
            "title": f"{title[:72]} | RaatKiDhun 🌙",
            "description": f"{caption}\n\n100% Original Charon Voiceover & Lo-Fi Beat by RaatKiDhun.",
            "caption": caption,
            "tags": tags,
        },
    }