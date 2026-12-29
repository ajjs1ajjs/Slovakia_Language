#!/usr/bin/env python3
"""Кеш PCM 22050Hz 16-bit mono big-endian для всіх MP3 (для Sound-анотацій у PDF).
PDF вимагає 16-біт семпли big-endian (s16be) — little-endian дає шипіння.
Якість помітно вища за muLaw 8000 (~5.5x розмір), Acrobat грає нормально.
  python tools/make_pcm.py --all | --lesson 001
Вивід: build/wav22050/<ID>/<file>.pcm (сирі s16be-байти без заголовка).
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
FF = __import__("imageio_ffmpeg").get_ffmpeg_exe()
OUT = ROOT / "build" / "wav22050"


def is_fresh(mp3: Path, out: Path) -> bool:
    """PCM актуальний, якщо існує, непорожній і не старіший за MP3."""
    try:
        st = out.stat()
        return st.st_size > 0 and st.st_mtime >= mp3.stat().st_mtime
    except OSError:
        return False


def conv(mp3: Path, out: Path) -> str:
    if is_fresh(mp3, out):
        return "skip"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    try:
        subprocess.run([FF, "-y", "-v", "error", "-i", str(mp3),
                        "-ar", "22050", "-ac", "1", "-f", "s16be", str(tmp)], check=True)
        if tmp.stat().st_size <= 0:
            raise RuntimeError(f"порожній PCM для {mp3}")
        tmp.replace(out)
    finally:
        if tmp.exists():
            tmp.unlink()
    return "ok"


def clean_stale(lesson_dir: Path, pcm_dir: Path) -> int:
    """Видалити PCM-файли, для яких більше немає відповідного MP3."""
    if not pcm_dir.is_dir():
        return 0
    known = {mp3.name + ".pcm" for mp3 in lesson_dir.glob("*.mp3")}
    removed = 0
    for pcm in sorted(pcm_dir.glob("*.pcm")):
        if pcm.name not in known:
            pcm.unlink()
            removed += 1
    return removed


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--lesson", default=None)
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    if a.lesson and not re.fullmatch(r"\d{3}", a.lesson):
        raise SystemExit("ID лекції має містити рівно три цифри")
    dirs = [ROOT / "assets" / "audio" / a.lesson] if a.lesson else sorted((ROOT / "assets" / "audio").glob("[0-9]*"))
    if not dirs:
        raise SystemExit("вкажи --lesson 001 або --all")
    n = ok = removed = 0
    for d in dirs:
        for mp3 in sorted(d.glob("*.mp3")):
            r = conv(mp3, OUT / d.name / (mp3.name + ".pcm"))
            n += 1
            ok += r == "ok"
        removed += clean_stale(d, OUT / d.name)
    total = sum(f.stat().st_size for f in OUT.rglob("*.pcm")) if OUT.exists() else 0
    print(f"pcm: files={n} new={ok} removed={removed} total={total//1024}KB")
