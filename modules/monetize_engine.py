import asyncio
import json
import random
import subprocess
import wave
from pathlib import Path
import edge_tts
import numpy as np
from database import BASE_DIR
from modules.gemini_client import get_client, generate_json_resilient

TEMP_DIR = BASE_DIR / "temp"
TEMP_DIR.mkdir(parents=True, exist_ok=True)

CATEGORIES = [
    "late_night_shayari",
    "heart_touching_quotes",
    "dark_psychology_mindset",
    "poetic_story_micro",
]


def synthesize_original_lofi_beat(out_wav: Path, duration: float):
    """100% Original Copyright-Free Lo-Fi Rhodes + Soft Rain Beat (Guaranteed YouTube & FB Monetization)."""
    sr = 44100
    n = int(sr * duration)
    t = np.linspace(0, duration, n, endpoint=False)
    chords = [
        [220.00, 261.63, 329.63, 392.00, 493.88],
        [174.61, 220.00, 261.63, 329.63, 392.00],
        [146.83, 220.00, 261.63, 329.63, 349.23],
        [164.81, 220.00, 246.94, 293.66, 392.00],
    ]
    sig_l, sig_r = np.zeros(n), np.zeros(n)
    chord_dur = 3.5
    num_chords = int(duration // chord_dur) + 1
    for c_idx in range(num_chords):
        st = int(c_idx * chord_dur * sr)
        en = min(n, int((c_idx + 1) * chord_dur * sr))
        if st >= en:
            break
        seg_t = np.linspace(0, (en - st) / sr, en - st, endpoint=False)
        env = (1.0 - np.exp(-seg_t / 0.05)) * np.exp(-seg_t / 2.6)
        notes = chords[c_idx % len(chords)]
        for j, f in enumerate(notes):
            ph = 2 * np.pi * f * seg_t
            tone = (0.72 * np.sin(ph) + 0.16 * np.sin(2 * ph) * np.exp(-seg_t / 0.9)) * env * 0.18
            pan = 0.35 + 0.3 * (j / max(1, len(notes) - 1))
            sig_l[st:en] += tone * (1 - pan)
            sig_r[st:en] += tone * pan

    rng = np.random.default_rng(random.randint(1, 9999))
    rain = np.convolve(rng.standard_normal(n), np.ones(24) / 24, mode="same") * 0.045
    fade = np.minimum(1.0, t / 0.5) * np.minimum(1.0, (duration - t) / 1.0)
    sig_l = np.tanh((sig_l + rain) * fade) * 0.78
    sig_r = np.tanh((sig_r + rain) * fade) * 0.78

    pcm = (np.column_stack((sig_l, sig_r)) * 32767).astype(np.int16)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


async def _gen_tts_with_timing(text_hindi: str, voice: str, out_mp3: Path) -> list[dict]:
    comm = edge_tts.Communicate(text_hindi, voice, rate="-8%", pitch="-2Hz")
    words = []
    with open(out_mp3, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                s = chunk["offset"] / 10_000_000.0
                d = chunk["duration"] / 10_000_000.0
                words.append({"word": chunk["text"], "start": round(s, 2), "end": round(s + max(0.15, d), 2)})
    return words


def generate_monetizable_audio_pack(category: str = None) -> dict:
    """Gemini se 100% original emotional script + edge-tts voice + original Lo-Fi beat mix karta hai."""
    cat = category if category in CATEGORIES else random.choice(CATEGORIES)
    client = get_client()
    prompt = f"""You are India's #1 viral late-night Hindi/Hinglish poetic Reels writer.
Category: {cat}
Write an ORIGINAL, deeply heart-touching 22-30 second piece (35-50 words) that makes viewers pause, feel goosebumps, and share.

Return STRICT JSON object only:
{{
  "title": "Short poetic title (3-5 words)",
  "mood": "sad",
  "song_tag": "2 AM THOUGHTS",
  "pov_hook": "Unique relatable POV line (6-9 words)",
  "hindi_voice_script": "Exact Hindi Devanagari text for natural Indian voiceover",
  "hinglish_words": [
    {{"word": "Raat", "w": "med"}},
    {{"word": "khamoshi", "w": "high"}}
  ],
  "scene_queries": ["anime night rain", "anime lonely walk", "anime sky moon", "anime glowing window"],
  "yt_title": "Emotional Shorts title with #shorts #lofi",
  "caption": "2-line relatable Hinglish caption",
  "hashtags": ["#raatkidhun", "#hindishayari", "#lofi", "#aesthetic", "#shorts", "#reelsindia"]
}}"""

    plan = generate_json_resilient(client, prompt)
    if isinstance(plan, list) and plan:
        plan = plan[0]

    voice_mp3 = TEMP_DIR / "monetize_vo.mp3"
    voice = random.choice(["hi-IN-MadhurNeural", "hi-IN-SwaraNeural"])
    raw_words = asyncio.run(_gen_tts_with_timing(plan["hindi_voice_script"], voice, voice_mp3))

    # Align Hinglish display words + emotional weights to exact TTS millisecond timings
    hinglish_list = plan.get("hinglish_words", [])
    synced_words = []
    if raw_words:
        total_dur = max(20.0, raw_words[-1]["end"] + 1.8)
        for i, rw in enumerate(raw_words):
            hw = hinglish_list[i] if i < len(hinglish_list) else {"word": rw["word"], "w": "med"}
            synced_words.append({
                "word": str(hw.get("word", rw["word"])),
                "w": hw.get("w", "med") if hw.get("w") in ("low", "med", "high") else "med",
                "start": round(rw["start"] + 0.45, 2),
                "end": round(rw["end"] + 0.45, 2),
            })
    else:
        total_dur = 24.0

    bg_wav = TEMP_DIR / "monetize_lofi_bg.wav"
    synthesize_original_lofi_beat(bg_wav, total_dur)

    final_audio = TEMP_DIR / "hook_audio.mp3"
    subprocess.run([
        "ffmpeg", "-y", "-i", str(bg_wav), "-i", str(voice_mp3),
        "-filter_complex", "[0:a]volume=0.35[bg];[1:a]adelay=450|450,volume=1.35[vo];[bg][vo]amix=inputs=2:duration=first[aout]",
        "-map", "[aout]", "-b:a", "192k", "-t", f"{total_dur:.2f}", str(final_audio)
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    plan["audio_path"] = final_audio
    plan["duration"] = round(total_dur, 2)
    plan["words"] = synced_words
    plan["category"] = cat
    return plan