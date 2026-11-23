import random
from pathlib import Path

SERIF_FONTS = ["Georgia", "Palatino Linotype", "Cambria", "Constantia"]
SANS_FONTS = ["Segoe UI", "Trebuchet MS", "Candara", "Calibri", "Verdana"]
BOLD_FONTS = ["Franklin Gothic Medium", "Trebuchet MS", "Segoe UI", "Candara"]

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
        {"accent": "&H00F8D080", "accent2": "&H00FFA870", "main": "&H00F8FAFC", "dim": "&H7094A3B8", "glow": "&H651E3A5F"},
        {"accent": "&H00FFE4B5", "accent2": "&H00D4C4FB", "main": "&H00F1F5F9", "dim": "&H7094A3B8", "glow": "&H650F172A"},
    ],
    "romantic": [
        {"accent": "&H0099C8FF", "accent2": "&H00B4A0FF", "main": "&H00FFF7ED", "dim": "&H70CBD5E1", "glow": "&H65431407"},
        {"accent": "&H00B8D4FF", "accent2": "&H00FFD6E0", "main": "&H00FFFBEB", "dim": "&H70D6D3D1", "glow": "&H653B0764"},
    ],
    "energetic": [
        {"accent": "&H0048E5FF", "accent2": "&H00FF80E5", "main": "&H00FFFFFF", "dim": "&H65A1A1AA", "glow": "&H653B0764"},
        {"accent": "&H0000F0FF", "accent2": "&H0055FF99", "main": "&H00FFFFFF", "dim": "&H65CBD5E1", "glow": "&H65111827"},
    ],
    "lofi": [
        {"accent": "&H00D8B4FE", "accent2": "&H0093F5D5", "main": "&H00F1F5F9", "dim": "&H7094A3B8", "glow": "&H651E1B4B"},
        {"accent": "&H00FDE047", "accent2": "&H00C4B5FD", "main": "&H00FAF5FF", "dim": "&H70A1A1AA", "glow": "&H651E1B4B"},
    ],
}


def fmt_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def group_words_into_phrases(words, max_words=3, max_gap=0.45):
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
    return f"soul_dynamic_{random.randint(1000, 9999)}"


def _styled_inline_word(w: dict, f_sans: str, f_serif: str, accent: str, main_c: str, dim_c: str) -> str:
    """Har word ko uske emotional weight ke hisaab se alag size, font aur glow deta hai."""
    weight = w.get("w", "med")
    if weight == "high":
        return f"{{\\fn{f_serif}\\fs104\\i1\\b1\\c{accent}\\blur1.6}}{w['word']}{{\\r}}"
    elif weight == "low":
        return f"{{\\fn{f_sans}\\fs42\\i0\\b0\\c{dim_c}\\blur0.3}}{w['word']}{{\\r}}"
    return f"{{\\fn{f_sans}\\fs64\\i0\\b1\\c{main_c}\\blur0.6}}{w['word']}{{\\r}}"


def generate_kinetic_ass(words, output_ass_path: Path, mood="sad", style=None,
                         song_tag="LO-FI ANIME", pov_hook=""):
    pal = random.choice(PALETTE_BANK.get(mood.lower(), PALETTE_BANK["lofi"]))
    f_sans = random.choice(SANS_FONTS)
    f_serif = random.choice(SERIF_FONTS)
    f_bold = random.choice(BOLD_FONTS)
    phrases = group_words_into_phrases(words, max_words=3)

    header = f"""[Script Info]
Title: Soul-Weighted Dynamic Lyrics ({f_sans}/{f_serif}/{f_bold})
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: CleanSans,{f_sans},56,{pal['main']},{pal['dim']},{pal['glow']},&H90050810,1,0,0,0,100,100,2.2,0,1,2.2,3.5,5,80,80,40,1
Style: HeroSerif,{f_serif},106,{pal['accent']},{pal['dim']},{pal['glow']},&H95050810,1,1,0,0,100,100,1.5,0,1,3.0,4.8,5,70,70,40,1
Style: BoldImpact,{f_bold},70,{pal['main']},{pal['dim']},&H60000000,&H90000000,1,0,0,0,100,100,3.0,0,1,2.8,4.0,5,80,80,40,1
Style: MoodTag,{f_sans},24,&H65E2E8F0,&H65E2E8F0,&H80000000,&H00000000,0,0,0,0,100,100,6,0,1,1.2,0,5,80,80,40,1
Style: PovHook,{f_serif},36,&H00FFFFFF,&H00FFFFFF,&H80000000,&H80000000,1,1,0,0,100,100,1.5,0,1,2.0,3.0,5,90,90,40,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    if words:
        total_end = words[-1]["end"] + 0.5
        events.append(
            f"Dialogue: 0,0:00:00.20,{fmt_time(total_end)},MoodTag,,0,0,0,,"
            f"{{\\an5\\pos(540,305)\\fad(450,450)}}{song_tag.upper()}"
        )
    if pov_hook:
        events.append(
            f"Dialogue: 0,0:00:00.10,0:00:02.40,PovHook,,0,0,0,,"
            f"{{\\an5\\move(540,410,540,385,0,300)\\fad(220,400)\\c{pal['accent']}}}{pov_hook}"
        )

    order = MOTION_PRIMITIVES[:]
    random.shuffle(order)

    for idx, phrase in enumerate(phrases):
        mode = order[idx % len(order)]
        accent = pal["accent"] if idx % 2 == 0 else pal["accent2"]
        p_start = phrase[0]["start"]
        p_end = phrase[-1]["end"] + 0.14

        high_indices = [i for i, w in enumerate(phrase) if w.get("w") == "high"]

        if mode == "emotional_hierarchy" or high_indices:
            hero_idx = high_indices[0] if high_indices else max(range(len(phrase)), key=lambda i: len(phrase[i]["word"]))
            others = [w for i, w in enumerate(phrase) if i != hero_idx]
            hw = phrase[hero_idx]
            ms = max(90, min(280, int((hw["end"] - hw["start"]) * 480)))

            if others:
                top_styled = " ".join(
                    _styled_inline_word(w, f_sans, f_serif, accent, pal["main"], pal["dim"]) for w in others
                )
                events.append(
                    f"Dialogue: 1,{fmt_time(p_start)},{fmt_time(p_end)},CleanSans,,0,0,0,,"
                    f"{{\\an5\\move(540,555,540,525,0,{ms})\\fad(90,150)}}{top_styled}"
                )
            events.append(
                f"Dialogue: 2,{fmt_time(hw['start'])},{fmt_time(p_end)},HeroSerif,,0,0,0,,"
                f"{{\\an5\\pos(540,655)\\c{accent}\\fad(80,180)\\blur9\\fscx78\\fscy78"
                f"\\t(0,{ms},\\blur1.0\\fscx110\\fscy110)\\t({ms},{ms + 120},\\fscx100\\fscy100)}}{hw['word']}"
            )

        elif mode == "vertical_cascade":
            for wi, w in enumerate(phrase):
                ms = max(80, min(220, int((w["end"] - w["start"]) * 450)))
                y_pos = 505 + (wi * 92)
                weight = w.get("w", "med")
                fs = 98 if weight == "high" else (44 if weight == "low" else 68)
                st_name = "HeroSerif" if weight == "high" else ("CleanSans" if weight == "low" else "BoldImpact")
                c_tag = f"\\c{accent}" if weight == "high" else ""
                events.append(
                    f"Dialogue: {wi + 1},{fmt_time(w['start'])},{fmt_time(p_end)},{st_name},,0,0,0,,"
                    f"{{\\an5\\fs{fs}\\move(540,{y_pos + 30},540,{y_pos},0,{ms})\\fad(70,150)"
                    f"\\fscx80\\fscy80\\t(0,{ms},\\fscx106\\fscy106)\\t({ms},{ms + 90},\\fscx100\\fscy100){c_tag}}}{w['word']}"
                )

        elif mode == "horizontal_glide":
            direction = -95 if idx % 2 == 0 else 95
            styled_line = " ".join(
                _styled_inline_word(w, f_sans, f_serif, accent, pal["main"], pal["dim"]) for w in phrase
            )
            events.append(
                f"Dialogue: 1,{fmt_time(p_start)},{fmt_time(p_end)},CleanSans,,0,0,0,,"
                f"{{\\an5\\move({540 + direction},600,540,600,0,260)\\fad(110,170)}}{styled_line}"
            )

        elif mode == "tilt_reveal":
            angle = -4 if idx % 2 == 0 else 4
            styled_line = " ".join(
                _styled_inline_word(w, f_sans, f_serif, accent, pal["main"], pal["dim"]) for w in phrase
            )
            events.append(
                f"Dialogue: 1,{fmt_time(p_start)},{fmt_time(p_end)},CleanSans,,0,0,0,,"
                f"{{\\an5\\pos(540,605)\\frz{angle}\\fscx85\\fscy85\\fad(90,160)"
                f"\\t(0,220,\\frz0\\fscx104\\fscy104)\\t(220,320,\\fscx100\\fscy100)}}{styled_line}"
            )

        elif mode == "tracking_expand":
            txt = " ".join(w["word"] for w in phrase).upper()
            events.append(
                f"Dialogue: 1,{fmt_time(p_start)},{fmt_time(p_end)},CleanSans,,0,0,0,,"
                f"{{\\an5\\pos(540,595)\\fsp0\\fs50\\fad(110,190)\\c{pal['main']}"
                f"\\t(0,600,\\fsp9\\c{accent})}}{txt}"
            )

        else:  # karaoke_glow_sweep
            parts = [f"{{\\kf{max(10, int((w['end'] - w['start']) * 100))}}}{w['word']}" for w in phrase]
            events.append(
                f"Dialogue: 1,{fmt_time(p_start)},{fmt_time(p_end)},HeroSerif,,0,0,0,,"
                f"{{\\an5\\move(540,610,540,580,0,260)\\c{accent}\\fad(110,170)\\fs78\\blur1.0}}{' '.join(parts)}"
            )

    output_ass_path.parent.mkdir(parents=True, exist_ok=True)
    output_ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return f"{f_sans}+{f_serif}+{f_bold}"