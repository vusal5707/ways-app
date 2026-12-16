import shutil
import subprocess
from pathlib import Path

import pytest

from app import media_tools, style

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="нет ffmpeg")


def test_normalize_clamps_and_drops_garbage():
    cfg = style.normalize({
        "colors": {"primary": "12ab34", "accent": "red"},
        "logo": {"key": "../etc/passwd", "position": "nowhere", "size": 500, "opacity": -3},
        "subtitles": {"font": "Comic Sans'; rm -rf", "size": "90", "words": 99, "highlight_mode": "box"},
        "extra": {"x": 1},
    })
    assert cfg["colors"]["primary"] == "#12AB34"
    assert cfg["colors"]["accent"] == style.DEFAULT["colors"]["accent"]
    assert cfg["logo"]["key"] == ""
    assert cfg["logo"]["position"] == "top-right"
    assert cfg["logo"]["size"] == 50 and cfg["logo"]["opacity"] == 10
    assert cfg["subtitles"]["font"] == "Montserrat"
    assert cfg["subtitles"]["size"] == 90 and cfg["subtitles"]["words"] == 6
    assert cfg["subtitles"]["highlight_mode"] == "color"
    assert "extra" not in cfg


def test_ass_colors_and_style_line():
    assert style.ass_color("#FFE500") == "&H0000E5FF"
    assert style.ass_color("#000000", 60) == "&H66000000"
    sub = style.normalize({"subtitles": {"position": "top", "offset": 10, "box": True, "font": "Roboto"}})["subtitles"]
    line = style.ass_style_line(sub, 1080, 1920)
    assert line.startswith("Style: Main,Roboto,")
    assert ",3," in line  # плашка
    assert line.endswith(",8,76,76,192,1")  # сверху, отступ 10% высоты


def test_build_ass_uses_style():
    words = [{"word": w, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, w in enumerate("раз два три четыре".split())]
    sub = style.normalize({"subtitles": {"words": 2, "uppercase": False, "highlight": "#00FF00"}})["subtitles"]
    ass = media_tools.build_ass(words, 0, 3, style=sub)
    dialogues = [line for line in ass.splitlines() if line.startswith("Dialogue")]
    assert len(dialogues) == 4
    assert "{\\c&H00FF00&}раз" in dialogues[0] and "два" in dialogues[0] and "три" not in dialogues[0]
    # без стиля — прежний вид: капс и жёлтая подсветка
    plain = media_tools.build_ass(words, 0, 3)
    assert "{\\c&H00E5FF&}РАЗ" in plain


def test_logo_xy():
    assert style.logo_xy("top-right", 40) == ("W-w-40", "40")
    assert style.logo_xy("center", 0) == ("(W-w)/2", "(H-h)/2")
    assert style.logo_xy("bottom-center", 10) == ("(W-w)/2", "H-h-10")


def _png(path: Path) -> Path:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=200x100", "-frames:v", "1",
                    str(path)], check=True)
    return path


def _video(path: Path, size: str = "640x360") -> Path:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=s={size}:d=1:r=10",
                    "-f", "lavfi", "-i", "sine=d=1", "-shortest", "-c:v", "libx264", "-c:a", "aac", str(path)],
                   check=True)
    return path


@needs_ffmpeg
async def test_style_api_logo_and_preview(owner_client, tmp_path):
    r = await owner_client.get("/api/style")
    assert r.status_code == 200
    assert r.json()["config"]["subtitles"]["font"] == "Montserrat" and r.json()["logo_url"] is None

    cfg = r.json()["config"]
    cfg["subtitles"]["font"] = "Bebas Neue"
    cfg["logo"]["key"] = "styles/1/hack.png"  # логотип сохраняется только загрузкой
    r = await owner_client.put("/api/style", json={"config": cfg})
    assert r.json()["config"]["subtitles"]["font"] == "Bebas Neue"
    assert r.json()["config"]["logo"]["key"] == ""

    r = await owner_client.post("/api/style/logo", files={"file": ("x.txt", b"hello", "text/plain")})
    assert r.status_code == 400
    png = _png(tmp_path / "logo.png").read_bytes()
    r = await owner_client.post("/api/style/logo", files={"file": ("logo.png", png, "image/png")})
    assert r.status_code == 200, r.text
    assert r.json()["logo_url"].startswith("/media/styles/")
    assert r.json()["config"]["subtitles"]["font"] == "Bebas Neue"

    r = await owner_client.post("/api/style/preview", json={"config": cfg})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/jpeg" and len(r.content) > 1000

    r = await owner_client.delete("/api/style/logo")
    assert r.json()["logo_url"] is None


@needs_ffmpeg
async def test_brand_video_and_cut_with_logo(tmp_path, monkeypatch):
    monkeypatch.setattr(style, "get_storage", lambda: _Store(tmp_path))
    _png(tmp_path / "styles" / "logo.png") if (tmp_path / "styles").mkdir() is None else None
    brand = style.Style(style.normalize({"logo": {"key": "styles/logo.png", "position": "bottom-left"}}))
    src = _video(tmp_path / "in.mp4")
    out = tmp_path / "out.mp4"
    assert await style.brand_video(src, out, brand)
    info = await media_tools.probe(out)
    assert (info.width, info.height) == (640, 360) and info.has_audio

    words = [{"word": "привет", "start": 0.0, "end": 0.5}, {"word": "мир", "start": 0.5, "end": 0.9}]
    subs = tmp_path / "s.ass"
    subs.write_text(media_tools.build_ass(words, 0, 1, style=brand.subtitles), encoding="utf-8")
    clip = tmp_path / "clip.mp4"
    await media_tools.cut(src, clip, 0, 1, "blur", subs, True, logo=brand.logo_path("studio"),
                          logo_config=brand.config)
    info = await media_tools.probe(clip)
    assert (info.width, info.height) == (1080, 1920)

    brand.config["logo"]["on_generations"] = False
    assert not await style.brand_video(src, tmp_path / "none.mp4", brand)


class _Store:
    def __init__(self, root: Path):
        self.root = root

    def path(self, key: str) -> Path:
        return self.root / key


@needs_ffmpeg
async def test_worker_puts_logo_on_plain_generation(owner_client, tmp_path):
    from app import db, worker
    from app.models import Generation, User
    from app.storage import get_storage
    from sqlalchemy import select

    png = _png(tmp_path / "logo.png").read_bytes()
    r = await owner_client.post("/api/style/logo", files={"file": ("logo.png", png, "image/png")})
    assert r.status_code == 200
    storage = get_storage()
    async with db.SessionLocal() as session:
        user = (await session.scalars(select(User))).first()
        key = f"generations/{user.id}/g1-0.mp4"
        storage.path(key).parent.mkdir(parents=True, exist_ok=True)
        _video(storage.path(key))
        g = Generation(user_id=user.id, endpoint_id="x", prompt="p")
        files = await worker.apply_style(session, g, [{"key": key, "kind": "video"}])
        assert [f["kind"] for f in files] == ["video", "original"]
        assert files[0]["key"].endswith("-brand.mp4") and storage.path(files[0]["key"]).is_file()
