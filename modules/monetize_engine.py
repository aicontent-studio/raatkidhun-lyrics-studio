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
        "Pick an authentic, lesser-overused, deeply piercing real couplet/sher by Jaun Elia "
        "(credit '— Jaun Elia' naturally) and turn its core raw emotion into a tight, goosebump-inducing 20-second Hindi monologue."
    ),
    "osho": (
        "Pick a sharp, counter-intuitive real truth by Osho about attachment, silence, ego, or solitude "
        "(credit '— Osho' naturally) and deliver it like a calm, piercing late-night realization."
    ),
    "legendary_shayars": (
        "Pick a timeless real sher by Mirza Ghalib, Gulzar, Rahat Indori, Ahmad Faraz, or Faiz Ahmad Faiz "
        "(mention the shayar's name naturally) and unpack its hidden pain in a crisp 20-second poetic Hindi reflection."
    ),
    "real_life_facts": (
        "Deliver 1 brutal, unforgettable human psychology or life reality truth in poetic Hindi "
        "that makes viewers pause and re-read (e.g., why quiet people notice everything, why letting go hurts later)."
    ),
    "late_night": "A raw, relatable late-night emotional realization about unspoken feelings, distance, or inner peace — zero clichés.",
    "mindset": "A calm, stoic, deeply grounded Hindi monologue on silent discipline, self-respect, and outgrowing old versions of yourself.",
}

GEMINI_TTS_MODELS = [
    "gemini-2.5-flash-preview-tts",
    "gemini-3.1-flash-tts-preview",
    "gemini-3.8-flash-tts",
]

# 4 rotating warm late-night chord progressions so every video sounds fresh & musical
CHORD_PROGRESSIONS = [
    # Warm Am9 -> Fmaj7 -> Cmaj9 -> G6
    [
        [220.00, 261.63, 329.63, 392.00, 493.88],
        [174.61, 220.00, 261.63, 329.63, 392.00],
        [130.81, 196.00, 246.94, 293.66, 329.63],
        [196.00, 246.94, 293.66, 329.63, 392.00],
    ],
    # Melancholic Dm9 -> Bbmaj7 -> Gm7 -> A7sus4
    [
        [146.83, 174.61, 220.00, 261.63, 329.63],
        [116.54, 174.61, 220.00, 293.66, 349.23],
        [196.00, 233.08, 293.66, 349.23, 392.00],
        [220.00, 293.66, 329.63, 392.00, 440.00],
    ],
    # Cinematic Em9 -> Cmaj7 -> Am9 -> B7
    [
        [164.81, 196.00, 246.94, 293.66, 369.99],
        [130.81, 164.81, 196.00, 246.94, 329.63],
        [220.00, 261.63, 329.63, 392.00, 493.88],
        [123.47, 185.00, 220.00, 246.94, 311.13],
    ],
    # Deep Midnight Cm9 -> Abmaj7 -> Fm9 -> G7sus4
    [
        [130.81, 155.56, 196.00, 233.08, 293.66],
        [207.65, 261.63, 311.13, 392.00, 466.16],
        [174.61, 207.65, 261.63, 311.13, 392.00],
        [196.00, 261.63, 293.66, 349.23, 392.00],
    ],
]


def synthesize_original_lofi_beat(out_wav: Path, duration: float):
    """100% original copyright-free stereo warm Lo-Fi Rhodes + gentle rain + vinyl crackle."""
    sr = 44100
    n = int(sr * duration)
    chords = random.choice(CHORD_PROGRESSIONS)
    bpm = random.choice([68.0, 72.0, 76.0])
    chord_len = (60.0 / bpm) * 4.0

    pad_l = np.zeros(n, dtype=np.float64)
    pad_r = np.zeros(n, dtype=np.float64)
    bass = np.zeros(n, dtype=np.float64)
    rng = np.random.default_rng(random.randint(1, 99999))

    for idx in range(int(np.ceil(duration / chord_len))):
        s_i = int(idx * chord_len * sr)
        e_i = min(n, int((idx + 1) * chord_len * sr))
        if s_i >= n:
            break
        lt = np.linspace(0, (e_i - s_i) / sr, e_i - s_i, endpoint=False)
        env = np.minimum(1.0, lt / 0.25) * np.exp(-lt * 0.38)
        notes = chords[idx % len(chords)]

        # Subtle detuned stereo Rhodes warmth (L/R shimmer)
        layer_l = np.zeros_like(lt)
        layer_r = np.zeros_like(lt)
        for ni, f in enumerate(notes):
            lfo = 1.0 + 0.0018 * np.sin(2 * np.pi * (0.35 + ni * 0.07) * lt)
            layer_l += 0.19 * np.sin(2 * np.pi * f * lfo * lt) + 0.04 * np.sin(4 * np.pi * f * lt)
            layer_r += 0.19 * np.sin(2 * np.pi * (f * 1.0022) * lt) + 0.04 * np.sin(4 * np.pi * f * lt)
        pad_l[s_i:e_i] += layer_l * env
        pad_r[s_i:e_i] += layer_r * env
        bass[s_i:e_i] += 0.26 * np.sin(2 * np.pi * (notes[0] / 2.0) * lt) * np.exp(-lt * 0.55)

    # Soft muted lo-fi heartbeat kick + brushed rim
    beat_sec = 60.0 / bpm
    drums = np.zeros(n, dtype=np.float64)
    for b in range(int(duration / beat_sec)):
        pos = int(b * beat_sec * sr)
        if b % 2 == 0:
            klen = min(int(0.16 * sr), n - pos)
            kt = np.linspace(0, klen / sr, klen, endpoint=False)
            freq = 95 * np.exp(-kt * 20) + 40
            phase = 2 * np.pi * np.cumsum(freq) / sr
            drums[pos : pos + klen] += 0.24 * np.sin(phase) * np.exp(-kt * 13)
        else:
            slen = min(int(0.09 * sr), n - pos)
            st = np.linspace(0, slen / sr, slen, endpoint=False)
            drums[pos : pos + slen] += 0.065 * rng.normal(0, 1, slen) * np.exp(-st * 30)

    # Warm filtered rain bed + subtle vinyl crackle pops
    rain_l = np.convolve(rng.normal(0, 0.014, n), np.ones(18) / 18.0, mode="same")
    rain_r = np.convolve(rng.normal(0, 0.014, n), np.ones(18) / 18.0, mode="same")
    crackle_idx = rng.integers(0, max(1, n - 4), size=max(10, int(duration * 3.5)))
    for ci in crackle_idx:
        pop = rng.uniform(0.025, 0.055) * rng.choice([-1.0, 1.0])
        rain_l[ci : ci + 2] += pop
        rain_r[ci : ci + 2] += pop * 0.7

    mix_l = (pad_l * 0.54) + (bass * 0.42) + (drums * 0.34) + rain_l
    mix_r = (pad_r * 0.54) + (bass * 0.42) + (drums * 0.34) + rain_r

    # Smooth warm low-pass filter on stereo bed so Charon's voice sits cleanly in front
    kernel = np.ones(6) / 6.0
    mix_l = np.convolve(mix_l, kernel, mode="same")
    mix_r = np.convolve(mix_r, kernel, mode="same")

    fade_in = min(int(1.0 * sr), n)
    fade_out = min(int(1.8 * sr), n)
    fin = np.linspace(0, 1, fade_in)
    fout = np.linspace(1, 0, fade_out)
    mix_l[:fade_in] *= fin
    mix_r[:fade_in] *= fin
    mix_l[-fade_out:] *= fout
    mix_r[-fade_out:] *= fout

    peak = max(float(np.max(np.abs(mix_l))), float(np.max(np.abs(mix_r))), 1e-6)
    mix_l = np.clip((mix_l / peak) * 0.70, -0.98, 0.98)
    mix_r = np.clip((mix_r / peak) * 0.70, -0.98, 0.98)

    stereo = np.empty((n, 2), dtype="<i2")
    stereo[:, 0] = (mix_l * 32767).astype("<i2")
    stereo[:, 1] = (mix_r * 32767).astype("<i2")

    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(stereo.tobytes())


def _generate_charon_voice_wav(spoken_hindi: str, out_wav: Path) -> bool:
    client = get_client()
    tts_prompt = (
        "Speak this Hindi poetry/monologue in a deep, warm, calm, emotional late-night "
        "male narrator voice with crisp pronunciation and brief natural pauses between lines. "
        "Do not add any intro or extra words:\n\n"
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

    comm = edge_tts.Communicate(text_hindi, voice=voice, rate="-10%", pitch="-5Hz")
    await comm.save(str(out_mp3))
    return []


def _analyze_voice_segments(wav_path: Path, n_lines: int) -> tuple[float, list[tuple[float, float]]]:
    """Detects real speech active windows/pauses in WAV so each line syncs tightly to Charon's voice."""
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        n = wf.getnframes()
        raw = wf.readframes(n)
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    total_dur = len(samples) / float(sr)
    if total_dur < 1.0:
        return 22.0, [(0.3, 21.0)]

    hop = max(1, int(sr * 0.02))  # 20ms frames
    n_frames = len(samples) // hop
    frames = samples[: n_frames * hop].reshape(n_frames, hop)
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    thresh = max(0.012, float(np.percentile(rms, 90)) * 0.11)

    active = rms > thresh
    active_idx = np.where(active)[0]
    if len(active_idx) == 0:
        return total_dur, [(0.35, max(2.0, total_dur - 0.35))]

    speech_start = max(0.12, active_idx[0] * 0.02)
    speech_end = min(total_dur - 0.12, active_idx[-1] * 0.02)

    # Extract speech islands separated by >= 0.22s silence
    islands = []
    in_seg = False
    seg_s = 0
    min_sil_frames = 11  # 220ms
    sil_count = 0
    for i, val in enumerate(active):
        if val:
            if not in_seg:
                in_seg = True
                seg_s = i
            sil_count = 0
        else:
            if in_seg:
                sil_count += 1
                if sil_count >= min_sil_frames:
                    end_i = i - sil_count
                    if (end_i - seg_s) >= 8:  # >= 160ms
                        islands.append((seg_s * 0.02, end_i * 0.02))
                    in_seg = False
                    sil_count = 0
    if in_seg:
        islands.append((seg_s * 0.02, active_idx[-1] * 0.02))

    # If detected islands match line count closely, map directly!
    if len(islands) == n_lines and n_lines > 0:
        return total_dur, islands

    # Otherwise return overall active window for proportional allocation
    return total_dur, [(speech_start, max(speech_start + 2.0, speech_end))]


def _align_hinglish_words_to_audio(
    lines: list[dict],
    segments: list[tuple[float, float]],
    offset_sec: float = 0.45,
) -> list[dict]:
    all_line_tokens = []
    for ln in lines:
        hinglish = re.sub(r"[^\x00-\x7F]+", "", str(ln.get("display_hinglish", ""))).strip()
        if not hinglish:
            continue
        high_set = {w.lower().strip(".,!?\"'-") for w in (ln.get("high_words") or [])}
        tokens = [tok for tok in hinglish.split() if tok.strip()]
        if tokens:
            all_line_tokens.append((tokens, high_set))

    if not all_line_tokens:
        all_line_tokens = [
            (["Khamoshi", "mein", "jo", "baat", "hoti", "hai"], {"khamoshi", "baat"}),
            (["Wo", "lafzon", "mein", "kabhi", "bayaan", "nahi", "hoti"], {"lafzon", "bayaan"}),
        ]

    words_out = []

    # Exact 1-to-1 line island mapping when speech pauses match line count
    if len(segments) == len(all_line_tokens):
        for (tokens, high_set), (seg_s, seg_e) in zip(all_line_tokens, segments):
            span = max(0.8, seg_e - seg_s)
            cws = [max(2, len(re.sub(r"[^a-zA-Z0-9]", "", tok))) for tok in tokens]
            tot_c = sum(cws) or 1
            cursor = seg_s + offset_sec
            for tok, cw in zip(tokens, cws):
                dur = max(0.16, (cw / tot_c) * span)
                clean_tok = tok.lower().strip(".,!?\"'-")
                wt = "high" if clean_tok in high_set else ("low" if len(clean_tok) <= 3 else "med")
                words_out.append({
                    "word": tok, "text": tok,
                    "start": round(cursor, 3), "end": round(cursor + dur, 3),
                    "weight": wt, "w": wt, "emphasis": wt,
                })
                cursor += dur
        return words_out

    # Proportional fallback across active window
    speech_start, speech_end = segments[0][0] + offset_sec, segments[-1][1] + offset_sec
    line_pause = 0.32
    total_pauses = line_pause * max(0, len(all_line_tokens) - 1)
    speak_span = max(4.0, (speech_end - speech_start) - total_pauses)

    char_weights = [[max(2, len(re.sub(r"[^a-zA-Z0-9]", "", tok))) for tok in tokens] for tokens, _ in all_line_tokens]
    total_chars = sum(sum(cw) for cw in char_weights) or 1

    cursor = speech_start
    for (tokens, high_set), cws in zip(all_line_tokens, char_weights):
        for tok, cw in zip(tokens, cws):
            dur = max(0.16, (cw / total_chars) * speak_span)
            clean_tok = tok.lower().strip(".,!?\"'-")
            wt = "high" if clean_tok in high_set else ("low" if len(clean_tok) <= 3 else "med")
            words_out.append({
                "word": tok, "text": tok,
                "start": round(cursor, 3), "end": round(cursor + dur, 3),
                "weight": wt, "w": wt, "emphasis": wt,
            })
            cursor += dur
        cursor += line_pause

    return words_out


def _get_recent_titles() -> list[str]:
    try:
        items, _ = load_cloud_queue()
        return [str(x.get("title") or x.get("song_title") or "") for x in (items or [])[:25] if x]
    except Exception:
        return []


def generate_monetizable_audio_pack(category: str = None) -> dict:
    chosen_cat = category if category in CATEGORIES else random.choice(CATEGORIES)
    theme_desc = CATEGORY_PROMPTS[chosen_cat]
    recent_titles = _get_recent_titles()
    avoid_block = f"\nNEVER repeat or reuse any of these previous topics/titles: {recent_titles}" if recent_titles else ""

    client = get_client()
    prompt = f"""
You are the creative director for 'RaatKiDhun', a viral Indian Midnight Aesthetic Shorts/Reels channel.
Create a deeply emotional, scroll-stopping **18-to-24 second** Hindi narration for category: {chosen_cat}.
Direction: {theme_desc}
{avoid_block}

STRICT ANTI-CLICHE & RETENTION RULES:
1. Write **5 to 6 punchy poetic lines** (**38 to 52 words TOTAL**) so when spoken slowly with emotion it lasts **18 to 24 seconds** (NEVER longer than 26 seconds).
2. **BANNED OPENERS**: NEVER start the title or first line with "Raat ke 2 baje", "Raat ke 3 baje", "Raat ki khamoshi", or "Raat ke sannate". Start directly with a sharp emotional hook or unforgettable truth!
3. **LOOPABLE ENDING**: Make the final line hit hard emotionally so viewers feel compelled to re-watch or save.
4. For each line provide:
   - "spoken_hi": Natural Hindi/Urdu in Devanagari with '...' pauses for expressive slow voiceover.
   - "display_hinglish": EXACT same line in PURE ROMANIZED HINGLISH (English letters ONLY, ZERO Devanagari, no emojis).
   - "high_words": 1 or 2 most emotional power words from display_hinglish (exact spelling).
5. "pov_hook": A sharp, unique 4-to-7 word hook in Romanized Hinglish (NO clichés, e.g. "Kuch log sirf yaad banke rehte hain" or "Jaun Elia ne sach hi kaha tha...").
6. "scene_queries": 4 distinct cinematic dark/night/rain/moody visual search queries (2-4 English words each) matching the exact emotion.
7. "title": Fresh, catchy viral title in Hinglish (max 52 chars, include author name like Jaun Elia / Osho / Ghalib if applicable — NO "Raat ke 2 baje").
8. "mood": One of ["sad", "romantic", "motivational", "lofi_night"].

Return ONLY valid JSON:
{{
  "title": "...",
  "mood": "sad",
  "pov_hook": "...",
  "lines": [
    {{"spoken_hi": "...", "display_hinglish": "...", "high_words": ["..."]}}
  ],
  "scene_queries": ["rain window night", "lonely street rain", "moonlight dark clouds", "neon city midnight"],
  "caption": "2-line emotional Hinglish caption + 6 relevant hashtags",
  "tags": ["RaatKiDhun", "JaunElia", "HindiShayari", "DeepQuotes", "MidnightVibes", "Shorts"]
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

    voice_dur, segments = _analyze_voice_segments(voice_wav, len(lines))
    total_dur = max(voice_dur + 1.6, 15.0)

    beat_wav = TEMP_DIR / "original_lofi_beat.wav"
    synthesize_original_lofi_beat(beat_wav, total_dur)

    # Headphone Midnight Mastering Chain: warm EQ + subtle room reverb + clean -17dB lofi bed + -14 LUFS
    final_audio = TEMP_DIR / "monetize_final_mix.wav"
    filter_complex = (
        "[0:a]aresample=44100,adelay=450|450,highpass=f=80,"
        "equalizer=f=220:t=q:w=1.2:g=2.5,equalizer=f=3200:t=q:w=1.5:g=1.8,"
        "acompressor=threshold=-18dB:ratio=3:attack=12:release=160,"
        "aecho=0.8:0.86:42:0.15,volume=1.38[v];"
        "[1:a]aresample=44100,volume=0.22[b];"
        "[v][b]amix=inputs=2:duration=longest:dropout_transition=2,loudnorm=I=-14:TP=-1.5:LRA=8[out]"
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

    words = _align_hinglish_words_to_audio(lines, segments, offset_sec=0.45)
    print(f"✨ Synced {len(words)} Hinglish words ({chosen_cat}) across {total_dur:.1f}s")

    title = (data.get("title") or "RaatKiDhun Deep Lines").strip()
    mood = (data.get("mood") or "lofi_night").strip()
    pov_hook = re.sub(r"[^\x00-\x7F]+", "", str(data.get("pov_hook") or "")).strip()
    tags = data.get("tags") or ["RaatKiDhun", "JaunElia", "Osho", "HindiShayari", "DeepQuotes", "Shorts"]
    caption = data.get("caption") or f"{title}\n\nSave for late nights 🌙🎧 #RaatKiDhun #Shayari"
    yt_title = f"{title[:72]} | RaatKiDhun 🌙"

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
            "title": yt_title,
            "yt_title": yt_title,
            "description": f"{caption}\n\n100% Original Charon Voiceover & Lo-Fi Soundscape by RaatKiDhun.",
            "caption": caption,
            "tags": tags,
            "hashtags": [f"#{str(t).lstrip('#')}" for t in tags[:8]],
        },
    }