"""Фирменный стиль роликов: логотип (водяной знак), цвета бренда и оформление субтитров.

Настройки хранятся в brand_styles.config (JSON) и всегда проходят через normalize(): неизвестные поля
отбрасываются, числа зажимаются в допустимые рамки, цвета приводятся к #RRGGBB. Так ffmpeg никогда не
получит из настроек что-то, что сломает команду."""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import media_tools
from .models import BrandStyle, Generation
from .storage import get_storage

# Шрифты с кириллицей, которые ставятся в Docker-образ (см. Dockerfile)
FONTS = ("Montserrat", "Roboto", "Open Sans", "PT Sans", "Bebas Neue", "Comfortaa", "DejaVu Sans")
LOGO_POSITIONS = ("top-left", "top-center", "top-right", "center-left", "center", "center-right",
                  "bottom-left", "bottom-center", "bottom-right")
SUB_POSITIONS = ("top", "middle", "bottom")
HIGHLIGHT_MODES = ("color", "scale", "none")
LOGO_TYPES = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
LOGO_LIMIT = 5 * 1024 * 1024

DEFAULT: dict = {
    "colors": {"primary": "#8B5CF6", "accent": "#FFE500", "text": "#FFFFFF"},
    "logo": {
        "key": "", "position": "top-right", "size": 18, "opacity": 85, "margin": 4,
        # где ставить логотип: обычные генерации Higgsfield и готовые ролики студии (нарезка, UGC, из ссылки)
        "on_generations": True, "on_studio": True,
    },
    "subtitles": {
        "font": "Montserrat", "size": 84, "bold": True, "uppercase": True,
        "color": "#FFFFFF", "highlight": "#FFE500", "highlight_mode": "color",
        "outline_color": "#000000", "outline": 6, "shadow": 2,
        "box": False, "box_color": "#000000", "box_opacity": 60,
        "position": "bottom", "offset": 27, "words": 3,
    },
}

HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")


def _color(value, fallback: str) -> str:
    m = HEX.match(str(value or "").strip())
    return f"#{m.group(1).upper()}" if m else fallback


def _num(value, fallback: int, low: int, high: int) -> int:
    try:
        return int(max(low, min(high, round(float(value)))))
    except (TypeError, ValueError):
        return fallback


def _choice(value, options: tuple, fallback: str) -> str:
    return value if value in options else fallback


def normalize(raw: dict | None) -> dict:
    raw = raw or {}
    d = DEFAULT
    colors, logo, subs = (raw.get(k) if isinstance(raw.get(k), dict) else {} for k in ("colors", "logo", "subtitles"))
    out = copy.deepcopy(d)
    for name in d["colors"]:
        out["colors"][name] = _color(colors.get(name), d["colors"][name])
    dl = d["logo"]
    key = str(logo.get("key") or "")
    out["logo"].update(
        key=key if key.startswith("styles/") and ".." not in key else "",
        position=_choice(logo.get("position"), LOGO_POSITIONS, dl["position"]),
        size=_num(logo.get("size"), dl["size"], 5, 50),
        opacity=_num(logo.get("opacity"), dl["opacity"], 10, 100),
        margin=_num(logo.get("margin"), dl["margin"], 0, 20),
        on_generations=bool(logo.get("on_generations", dl["on_generations"])),
        on_studio=bool(logo.get("on_studio", dl["on_studio"])),
    )
    ds = d["subtitles"]
    out["subtitles"].update(
        font=_choice(subs.get("font"), FONTS, ds["font"]),
        size=_num(subs.get("size"), ds["size"], 40, 160),
        bold=bool(subs.get("bold", ds["bold"])),
        uppercase=bool(subs.get("uppercase", ds["uppercase"])),
        color=_color(subs.get("color"), ds["color"]),
        highlight=_color(subs.get("highlight"), ds["highlight"]),
        highlight_mode=_choice(subs.get("highlight_mode"), HIGHLIGHT_MODES, ds["highlight_mode"]),
        outline_color=_color(subs.get("outline_color"), ds["outline_color"]),
        outline=_num(subs.get("outline"), ds["outline"], 0, 16),
        shadow=_num(subs.get("shadow"), ds["shadow"], 0, 10),
        box=bool(subs.get("box", ds["box"])),
        box_color=_color(subs.get("box_color"), ds["box_color"]),
        box_opacity=_num(subs.get("box_opacity"), ds["box_opacity"], 0, 100),
        position=_choice(subs.get("position"), SUB_POSITIONS, ds["position"]),
        offset=_num(subs.get("offset"), ds["offset"], 3, 45),
        words=_num(subs.get("words"), ds["words"], 1, 6),
    )
    return out


# ------------------------------------------------------------------ хранение

async def get_row(session: AsyncSession, user_id: int, style_id: str | None = None) -> BrandStyle | None:
    """Стиль человека: указанный или основной. Когда появятся бренды, сюда придёт style_id из задачи."""
    q = select(BrandStyle).where(BrandStyle.user_id == user_id)
    q = q.where(BrandStyle.id == style_id) if style_id else q.order_by(BrandStyle.is_default.desc(),
                                                                       BrandStyle.created_at)
    return (await session.scalars(q.limit(1))).first()


async def load(session: AsyncSession, user_id: int, style_id: str | None = None) -> "Style":
    row = await get_row(session, user_id, style_id)
    return Style(normalize(row.config if row else None))


@dataclass
class Style:
    config: dict

    @property
    def subtitles(self) -> dict:
        return self.config["subtitles"]

    def logo_path(self, where: str) -> Path | None:
        """Файл логотипа, если он загружен и включён для этого вида роликов (generations | studio)."""
        logo = self.config["logo"]
        if not logo["key"] or not logo.get(f"on_{where}", True):
            return None
        path = get_storage().path(logo["key"])
        return path if path.is_file() else None


# ------------------------------------------------------------------ ffmpeg

def ass_color(hex_color: str, opacity: int = 100) -> str:
    """#RRGGBB → &HAABBGGRR (в ASS альфа 00 — непрозрачно)."""
    h = _color(hex_color, "#FFFFFF")[1:]
    alpha = 255 - round(255 * max(0, min(100, opacity)) / 100)
    return f"&H{alpha:02X}{h[4:6]}{h[2:4]}{h[0:2]}"


def ass_style_line(sub: dict, width: int, height: int) -> str:
    """Строка Style: для субтитров. BorderStyle 3 — плашка под текстом цвета box_color."""
    alignment = {"bottom": 2, "middle": 5, "top": 8}[sub["position"]]
    margin_v = round(height * sub["offset"] / 100) if sub["position"] != "middle" else 0
    if sub["box"]:
        border, outline, shadow = 3, max(6, sub["outline"]), 0
        outline_colour = back = ass_color(sub["box_color"], sub["box_opacity"])
    else:
        border, outline, shadow = 1, sub["outline"], sub["shadow"]
        outline_colour, back = ass_color(sub["outline_color"]), ass_color("#000000", 50)
    primary = ass_color(sub["color"])
    return (f"Style: Main,{sub['font']},{sub['size']},{primary},{primary},{outline_colour},{back},"
            f"{-1 if sub['bold'] else 0},0,0,0,100,100,0,0,{border},{outline},{shadow},{alignment},"
            f"{round(width * 0.07)},{round(width * 0.07)},{margin_v},1")


def word_markup(text: str, sub: dict, current: bool) -> str:
    if not current or sub["highlight_mode"] == "none":
        return text
    if sub["highlight_mode"] == "scale":
        return f"{{\\fscx118\\fscy118\\c{_bgr(sub['highlight'])}}}{text}{{\\fscx100\\fscy100\\c{_bgr(sub['color'])}}}"
    return f"{{\\c{_bgr(sub['highlight'])}}}{text}{{\\c{_bgr(sub['color'])}}}"


def _bgr(hex_color: str) -> str:
    h = _color(hex_color, "#FFFFFF")[1:]
    return f"&H{h[4:6]}{h[2:4]}{h[0:2]}&"


def logo_xy(position: str, margin_px: int) -> tuple[str, str]:
    v, _, hz = position.partition("-")
    if position == "center":
        v, hz = "center", "center"
    x = {"left": f"{margin_px}", "center": "(W-w)/2", "right": f"W-w-{margin_px}"}[hz or "center"]
    y = {"top": f"{margin_px}", "center": "(H-h)/2", "bottom": f"H-h-{margin_px}"}[v]
    return x, y


def logo_filter(config: dict, base: str, logo_input: int, out: str, width: int, height: int) -> str:
    """Кусок filter_complex: логотип из входа logo_input поверх [base] → [out].
    Размер — процент от короткой стороны кадра, чтобы на горизонтальном видео логотип не стал огромным."""
    logo = config["logo"]
    short = min(width, height) or 1080
    w = max(16, round(short * logo["size"] / 100)) // 2 * 2
    margin = round(short * logo["margin"] / 100)
    x, y = logo_xy(logo["position"], margin)
    alpha = logo["opacity"] / 100
    return (f"[{logo_input}:v]scale={w}:-2,format=rgba,colorchannelmixer=aa={alpha:.2f}[lg];"
            f"[{base}][lg]overlay=x={x}:y={y}:format=auto[{out}]")


async def brand_video(src: Path, out: Path, style: Style) -> bool:
    """Логотип на готовое видео Higgsfield (любой размер кадра). False — логотипа нет, файл не создан."""
    logo = style.logo_path("generations")
    if logo is None:
        return False
    info = await media_tools.probe(src)
    chain = logo_filter(style.config, "0:v", 1, "v0", info.width, info.height) + ";[v0]format=yuv420p[v]"
    args = ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-i", str(logo), "-filter_complex", chain,
            "-map", "[v]", "-map", "0:a:0?", "-c:a", "copy", "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "20", "-movflags", "+faststart"]
    tmp = out.with_suffix(".part.mp4")
    await media_tools.run(*args, str(tmp), timeout=1800)
    tmp.replace(out)
    return True


SAMPLE = "Так будут выглядеть субтитры в ваших роликах"


async def render_preview(session: AsyncSession, user_id: int, config: dict, out: Path, workdir: Path) -> Path:
    """Кадр 9:16 с логотипом и субтитрами — тем же ffmpeg и libass, что и в роликах.
    Фон — кадр из последнего готового видео человека, иначе градиент из цветов бренда."""
    style = Style(normalize(config))
    W, H = media_tools.W, media_tools.H
    sub = style.subtitles
    words, t = [], 0.0
    for w in SAMPLE.split():
        words.append({"word": w, "start": t, "end": t + 0.4})
        t += 0.4
    group = sub["words"]
    at = 0.4 * min(1, group - 1) + 0.2  # второе слово фразы подсвечено (или первое, если по одному слову)
    ass = workdir / "preview.ass"
    ass.write_text(media_tools.build_ass(words, 0, t, style=sub), encoding="utf-8")

    background = await _background_video(session, user_id)
    if background is not None:
        inputs = ["-ss", "1", "-i", str(background)]
        chain = f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1[bg]"
    else:
        primary = style.config["colors"]["primary"].lstrip("#")
        inputs = ["-f", "lavfi", "-i", f"color=c=0x{primary}:s={W}x{H}:d=1"]
        chain = "[0:v]format=yuv444p,eq=brightness=-0.22,vignette=PI/4,setsar=1[bg]"
    last = "bg"
    logo = get_storage().path(style.config["logo"]["key"]) if style.config["logo"]["key"] else None
    if logo is not None and logo.is_file():
        inputs += ["-i", str(logo)]
        chain += ";" + logo_filter(style.config, last, 1, "lg1", W, H)
        last = "lg1"
    # ass берёт время кадра из PTS: сдвигаем кадр на момент, когда подсвечено нужное слово
    chain += f";[{last}]setpts=PTS-STARTPTS+{at}/TB,{media_tools.ass_filter(ass)},scale=540:-2[v]"
    await media_tools.run("ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", chain, "-map", "[v]",
                          "-frames:v", "1", str(out), timeout=120)
    return out


async def _background_video(session: AsyncSession, user_id: int) -> Path | None:
    rows = (await session.scalars(select(Generation).where(Generation.user_id == user_id,
                                                           Generation.status == "completed",
                                                           Generation.category == "video")
                                  .order_by(Generation.created_at.desc()).limit(10))).all()
    storage = get_storage()
    for g in rows:
        for f in g.files or []:
            if f.get("kind") in ("original", "video"):
                try:
                    path = storage.path(f["key"])
                except ValueError:
                    continue
                if path.is_file() and path.suffix.lower() in (".mp4", ".mov", ".webm", ".mkv"):
                    return path
    return None
