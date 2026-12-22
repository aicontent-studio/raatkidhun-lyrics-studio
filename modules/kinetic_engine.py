import random
from pathlib import Path

# Real fonts installed on Ubuntu GitHub Actions (Google Fonts + Liberation/Noto) AND Windows fallback
SERIF_FONTS = ["Playfair Display", "Noto Serif", "Liberation Serif", "DejaVu Serif"]
SANS_FONTS = ["Montserrat", "Poppins", "Liberation Sans", "Noto Sans"]
BOLD_FONTS = ["Montserrat", "Poppins", "Liberation Sans"]

MOTION_PRIMITIVES = [
    "emotional_hierarchy",
    "vertical_cascade",
    "horizontal_glide",
    "tilt_reveal",
    "tracking_expand",
    "karaoke_glow_sweep",
]

PALETTE_BANK = {
    "sad": [
        {"accent": "&H005EC2F5", "accent2": "&H0093C5FD", "main": "&H00F8FAFC", "dim": "&H5594A3B8", "glow": "&H550C1B33"},
        {"accent": "&H0078D6FA", "accent2": "&H00D4C4FB", "main": "&H00F1F5F9", "dim": "&H5594A3B8", "glow": "&H550F172A"},
    ],
    "romantic": [
        {"accent": "&H0080B8FF", "accent2": "&H00C8A8FF", "main": "&H00FFF7ED", "dim": "&H55CBD5E1", "glow": "&H55431407"},
        {"accent": "&H00A8C8FF", "accent2": "&H00FFD6E0", "main": "&H00FFFBEB", "dim": "&H55D6D3D1", "glow": "&H553B0764"},
    ],
    "motivational": [
        {"accent": "&H0038BDF8", "accent2": "&H004ADE80", "main": "&H00FFFFFF", "dim": "&H55CBD5E1", "glow": "&H55111827"},
        {"accent": "&H000BB5F5", "accent2": "&H0060A5FA", "main": "&H00FFFFFF", "dim": "&H55A1A1AA", "glow": "&H550F172A"},
    ],
    "lofi_night": [
        {"accent": "&H00D8B4FE", "accent2": "&H006EE7B7", "main": "&H00F8FAFC", "dim": "&H5594A3B8", "glow": "&H551E1B4B"},
        {"accent": "&H0047E0FD", "accent2": "&H00C4B5FD", "main": "&H00FAF5FF", "dim": "&H55A1A1AA", "glow": "&H551E1B4B"},
    ],
}


def fmt_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _get_weight(w: dict) -> str:
    # FIXED: Reads both 'weight' (from monetize_engine) and 'w' (legacy)
    return str(w.get("weight") or w.get("w") or w.get("emphasis") or "med").lower()


def group_words_into_phrases(words, max_words=3, max_gap=0.40):
    phrases, cur = [], []
    for w in words:
        if cur:
            gap = w["start"] - cur[-1]["end"]
            if len(cur) >= max_words or gap > max_gap:
                phrases.append(cur)
                cur = []
        cur.append(w)
    if cur:
        phrases.append(cur)
    return phrases


def pick_style(recent_styles=None):
    return f"cinema_editorial_{random.randint(1000, 9999)}"


def _styled_inline_word(w: dict, f_sans: str, f_serif: str, accent: str, main_c: str, dim_c: str) -> str:
    """Har word ko uske emotional weight ke hisaab se cinema editorial hierarchy deta hai."""
    weight = _get_weight(w)
    if weight == "high":
        return f"{{\\fn{f_serif}\\fs112\\i1\\b1\\c{accent}\\blur1.8}}{w['word']}{{\\r}}"
    elif weight == "low":
        return f"{{\\fn{f_sans}\\fs46\\i0\\b0\\c{dim_c}\\blur0.3}}{w['word']}{{\\r}}"
    return f"{{\\fn{f_sans}\\fs68\\i0\\b1\\c{main_c}\\blur0.5}}{w['word']}{{\\r}}"


def generate_kinetic_ass(
    words,
    output_ass_path: Path,
    mood="lofi_night",
    style=None,
    song_tag="RAAT KI DHUN",
    pov_hook="",
):
    mood_key = (mood or "lofi_night").lower()
    if mood_key not in PALETTE_BANK:
        mood_key = "lofi_night"
    pal = random.choice(PALETTE_BANK[mood_key])
    f_sans = random.choice(SANS_FONTS[:2])
    f_serif = random.choice(SERIF_FONTS[:2])
    f_bold = random.choice(BOLD_FONTS[:2])
    phrases = group_words_into_phrases(words, max_words=3)

    # Golden vertical center for 1080x1920 Reels/Shorts (completely safe from top & bottom UI)
    CENTER_Y = 960

    header = f"""[Script Info]
Title: RaatKiDhun v5 Cinema Editorial Typography ({f_sans}/{f_serif})
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: CleanSans,{f_sans},62,{pal['main']},{pal['dim']},{pal['glow']},&H85050810,1,0,0,0,100,100,2.4,0,1,2.6,4.2,5,90,90,40,1
Style: HeroSerif,{f_serif},114,{pal['accent']},{pal['dim']},{pal['glow']},&H90050810,1,1,0,0,100,100,1.8,0,1,3.2,5.5,5,75,75,40,1
Style: BoldImpact,{f_bold},74,{pal['main']},{pal['dim']},&H65000000,&H90000000,1,0,0,0,100,100,3.2,0,1,3.0,4.5,5,85,85,40,1
Style: MoodTag,{f_sans},26,&H50E2E8F0,&H50E2E8F0,&H80000000,&H00000000,1,0,0,0,100,100,8,0,1,1.5,2.0,5,80,80,40,1
Style: PovHook,{f_serif},42,&H00FFFFFF,&H00FFFFFF,&H70000000,&H85000000,1,1,0,0,100,100,1.5,0,1,2.6,4.0,5,95,95,40,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    if words:
        total_end = words[-1]["end"] + 0.8
        events.append(
            f"Dialogue: 0,0:00:00.20,{fmt_time(total_end)},MoodTag,,0,0,0,,"
            f"{{\\an5\\pos(540,245)\\fad(450,450)}}{song_tag.upper()}"
        )
    if pov_hook:
        events.append(
            f"Dialogue: 0,0:00:00.05,0:00:02.60,PovHook,,0,0,0,,"
            f"{{\\an5\\move(540,385,540,350,0,320)\\fad(200,420)\\c{pal['accent']}}}{pov_hook}"
        )

    order = MOTION_PRIMITIVES[:]
    random.shuffle(order)

    for idx, phrase in enumerate(phrases):
        mode = order[idx % len(order)]
        accent = pal["accent"] if idx % 2 == 0 else pal["accent2"]
        p_start = phrase[0]["start"]
        p_end = phrase[-1]["end"] + 0.16

        high_indices = [i for i, w in enumerate(phrase) if _get_weight(w) == "high"]

        if mode == "emotional_hierarchy" or high_indices:
            hero_idx = high_indices[0] if high_indices else max(range(len(phrase)), key=lambda i: len(phrase[i]["word"]))
            others = [w for i, w in enumerate(phrase) if i != hero_idx]
            hw = phrase[hero_idx]
            ms = max(90, min(260, int((hw["end"] - hw["start"]) * 450)))

            if others:
                top_styled = " ".join(
                    _styled_inline_word(w, f_sans, f_serif, accent, pal["main"], pal["dim"]) for w in others
                )
                events.append(
                    f"Dialogue: 1,{fmt_time(p_start)},{fmt_time(p_end)},CleanSans,,0,0,0,,"
                    f"{{\\an5\\move(540,{CENTER_Y - 50},540,{CENTER_Y - 82},0,{ms})\\fad(90,160)}}{top_styled}"
                )
            events.append(
                f"Dialogue: 2,{fmt_time(hw['start'])},{fmt_time(p_end)},HeroSerif,,0,0,0,,"
                f"{{\\an5\\pos(540,{CENTER_Y + 48})\\c{accent}\\fad(80,180)\\blur8\\fscx78\\fscy78"
                f"\\t(0,{ms},\\blur1.0\\fscx108\\fscy108)\\t({ms},{ms + 110},\\fscx100\\fscy100)}}{hw['word']}"
            )

        elif mode == "vertical_cascade":
            base_y = CENTER_Y - ((len(phrase) - 1) * 52)
            for wi, w in enumerate(phrase):
                ms = max(80, min(220, int((w["end"] - w["start"]) * 450)))
                y_pos = base_y + (wi * 104)
                weight = _get_weight(w)
                fs = 104 if weight == "high" else (48 if weight == "low" else 72)
                st_name = "HeroSerif" if weight == "high" else ("CleanSans" if weight == "low" else "BoldImpact")
                c_tag = f"\\c{accent}" if weight == "high" else ""
                events.append(
                    f"Dialogue: {wi + 1},{fmt_time(w['start'])},{fmt_time(p_end)},{st_name},,0,0,0,,"
                    f"{{\\an5\\fs{fs}\\move(540,{y_pos + 32},540,{y_pos},0,{ms})\\fad(70,150)"
                    f"\\fscx82\\fscy82\\t(0,{ms},\\fscx105\\fscy105)\\t({ms},{ms + 90},\\fscx100\\fscy100){c_tag}}}{w['word']}"
                )

        elif mode == "horizontal_glide":
            direction = -90 if idx % 2 == 0 else 90
            styled_line = " ".join(
                _styled_inline_word(w, f_sans, f_serif, accent, pal["main"], pal["dim"]) for w in phrase
            )
            events.append(
                f"Dialogue: 1,{fmt_time(p_start)},{fmt_time(p_end)},CleanSans,,0,0,0,,"
                f"{{\\an5\\move({540 + direction},{CENTER_Y},540,{CENTER_Y},0,240)\\fad(100,170)}}{styled_line}"
            )

        elif mode == "tilt_reveal":
            angle = -3.5 if idx % 2 == 0 else 3.5
            styled_line = " ".join(
                _styled_inline_word(w, f_sans, f_serif, accent, pal["main"], pal["dim"]) for w in phrase
            )
            events.append(
                f"Dialogue: 1,{fmt_time(p_start)},{fmt_time(p_end)},CleanSans,,0,0,0,,"
                f"{{\\an5\\pos(540,{CENTER_Y})\\frz{angle}\\fscx86\\fscy86\\fad(90,160)"
                f"\\t(0,220,\\frz0\\fscx104\\fscy104)\\t(220,310,\\fscx100\\fscy100)}}{styled_line}"
            )

        elif mode == "tracking_expand":
            txt = " ".join(w["word"] for w in phrase).upper()
            events.append(
                f"Dialogue: 1,{fmt_time(p_start)},{fmt_time(p_end)},CleanSans,,0,0,0,,"
                f"{{\\an5\\pos(540,{CENTER_Y})\\fsp1\\fs56\\fad(100,180)\\c{pal['main']}"
                f"\\t(0,550,\\fsp9\\c{accent})}}{txt}"
            )

        else:  # karaoke_glow_sweep
            parts = [f"{{\\kf{max(10, int((w['end'] - w['start']) * 100))}}}{w['word']}" for w in phrase]
            events.append(
                f"Dialogue: 1,{fmt_time(p_start)},{fmt_time(p_end)},HeroSerif,,0,0,0,,"
                f"{{\\an5\\move(540,{CENTER_Y + 25},540,{CENTER_Y - 10},0,260)\\c{accent}\\fad(100,170)\\fs84\\blur1.0}}{' '.join(parts)}"
            )

    output_ass_path.parent.mkdir(parents=True, exist_ok=True)
    output_ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return f"{f_sans}+{f_serif}"