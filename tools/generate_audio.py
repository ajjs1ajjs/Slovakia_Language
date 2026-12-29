#!/usr/bin/env python3
"""Генерація MP3 для курсу Slovakia_Language.

Парсить assets/audio-scripts/*.txt ([SLOW]/[NORMAL]), озвучує edge-tts (sk-SK)
і кладе MP3 + index.json у assets/audio/<ID>/.

Використання:
  python tools/generate_audio.py --lesson 001   # одна лекція
  python tools/generate_audio.py --all          # всі 111 (довго!)
  python tools/generate_audio.py --all --plan   # тільки розпарсити, без TTS
  python tools/generate_audio.py --lesson 001 --slow-only  # перегенерувати лише slow
  python tools/generate_audio.py --all --slow-only

Будь-яка помилка TTS валить запуск з кодом 1: частково озвучений курс
не має вважатися успішною збіркою.
"""
import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "assets" / "audio-scripts"
AUDIO = ROOT / "assets" / "audio"
FEMALE = "sk-SK-ViktoriaNeural"
MALE = "sk-SK-LukasNeural"

SKIP_PREFIX = ("LEKCIA", "LEKCI", "Інструкція", "Голос", "Файли", "Інструкц", "Voice", "Súbory")

# Обмежуємо одночасні запити до edge-tts і робимо retry, щоб не ловити 429/обриви.
MAX_CONCURRENT = 6
MAX_RETRIES = 4


def speaker_voice(phrase: str, index: int) -> str:
    """Голос за спікером, якщо у репліці є ім'я/роль; інакше чергуємо голоси."""
    m = re.match(r"^(?:\*\*)?([A-ZА-Я][\wА-Яа-яїієґ'’ -]{1,24})(?:\*\*)?\s*:", phrase)
    if m:
        name = m.group(1).strip().lower()
        return MALE if int.from_bytes(name.encode("utf-8"), "big") % 2 else FEMALE
    return MALE if index % 2 == 1 else FEMALE


def parse_script(path: Path):
    slow, normal, section = [], [], None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith(SKIP_PREFIX):
            continue
        if line.startswith("[SLOW"):
            section = slow
            continue
        if line.startswith("[NORMAL"):
            section = normal
            continue
        if line.startswith("["):
            continue
        if section is None:
            continue
        # прибрати маркери паузи, ремарки у [квадратних дужках] та тире діалогу
        parts = [
            re.sub(r"\[[^\]]*\]", "", p).strip(" —–- \t")
            for p in re.split(r"\[(?:пауза|pauza)\]", line, flags=re.I)
        ]
        for p in parts:
            p = re.sub(r"\s{2,}", " ", p).strip()
            if p and not p.startswith(SKIP_PREFIX):
                section.append(p)

    # прибрати підряд-дублікати ("Dobrý deň. [пауза] Dobrý deň." → 1 фраза)
    def dedup(items):
        out = []
        for x in items:
            if not out or out[-1] != x:
                out.append(x)
        return out

    return dedup(slow), dedup(normal)


async def synth(text, voice, rate, out: Path, sem=None):
    import edge_tts

    out.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            if sem is None:
                comm = edge_tts.Communicate(text, voice, rate=rate)
                await comm.save(str(out))
            else:
                async with sem:
                    comm = edge_tts.Communicate(text, voice, rate=rate)
                    await comm.save(str(out))
            if not out.exists() or out.stat().st_size == 0:
                raise RuntimeError("edge-tts створив порожній файл")
            return
        except Exception:
            if out.exists():
                out.unlink()
            if attempt == MAX_RETRIES:
                raise
            await asyncio.sleep(min(8, 2 ** (attempt - 1)))


async def build_lesson(lid: str, only_plan=False, slow_only=False):
    if not re.fullmatch(r"\d{3}", lid):
        raise ValueError(f"некоректний ID лекції: {lid!r}")
    src = SCRIPTS / f"{lid}.txt"
    if not src.exists():
        raise FileNotFoundError(f"нема скрипта {src}")
    slow, normal = parse_script(src)
    adir = AUDIO / lid
    old_normal = []
    if slow_only and (adir / "index.json").exists():
        try:
            old = json.loads((adir / "index.json").read_text(encoding="utf-8"))
            old_normal = old.get("normal", []) if isinstance(old, dict) else []
        except (OSError, json.JSONDecodeError):
            old_normal = []
    if slow_only:
        normal = [e["text"] for e in old_normal if isinstance(e, dict) and isinstance(e.get("text"), str)]
        print(f"[{lid}] SLOW={len(slow)} NORMAL={len(normal)} (slow-only, normal збережено)")
    else:
        print(f"[{lid}] SLOW={len(slow)} NORMAL={len(normal)}")
    index = {"slow": [], "normal": []}
    sem = asyncio.Semaphore(MAX_CONCURRENT)
    tasks = []
    for i, phrase in enumerate(slow, 1):
        fn = f"slow-{i:02d}.mp3"
        index["slow"].append({"text": phrase, "file": fn})
        if not only_plan:
            tasks.append(synth(phrase, FEMALE, "-20%", adir / fn, sem))
    if slow_only:
        for i, entry in enumerate(old_normal, 1):
            if not isinstance(entry, dict):
                continue
            fn = entry.get("file") or f"dialog-{i:02d}.mp3"
            if not re.fullmatch(r"dialog-\d{2}\.mp3", fn):
                fn = f"dialog-{i:02d}.mp3"
            item = {"text": entry.get("text", ""), "file": fn}
            if entry.get("voice"):
                item["voice"] = entry["voice"]
            index["normal"].append(item)
    else:
        for i, phrase in enumerate(normal, 1):
            fn = f"dialog-{i:02d}.mp3"
            voice = speaker_voice(phrase, i)
            index["normal"].append({"text": phrase, "file": fn, "voice": voice})
            if not only_plan:
                tasks.append(synth(phrase, voice, "+0%", adir / fn, sem))
    if tasks:
        await asyncio.gather(*tasks)
    if not only_plan:
        adir.mkdir(parents=True, exist_ok=True)
        known = {e["file"] for e in index["slow"] + index["normal"]}
        patterns = ("slow-*.mp3",) if slow_only else ("slow-*.mp3", "dialog-*.mp3")
        removed = 0
        for pattern in patterns:
            for mp3 in sorted(adir.glob(pattern)):
                if mp3.name not in known:
                    mp3.unlink()
                    removed += 1
        (adir / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"[{lid}] OK: {adir} (slow={len(index['slow'])}, dialog={len(index['normal'])}, removed={removed})")
    else:
        print(f"[{lid}] PLAN OK (slow={len(index['slow'])}, dialog={len(index['normal'])})")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lesson", default=None)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--plan", action="store_true", help="тільки розпарсити, без TTS")
    ap.add_argument("--slow-only", action="store_true",
                    help="оновити лише slow-аудіо, не чіпаючи normal/dialog файли")
    a = ap.parse_args()
    ids = ([a.lesson] if a.lesson else sorted(p.stem for p in SCRIPTS.glob("*.txt"))) if (a.lesson or a.all) else []
    if not ids:
        print("вкажи --lesson 001 або --all")
        sys.exit(1)
    failed = []
    for lid in ids:
        try:
            await build_lesson(lid, only_plan=a.plan, slow_only=a.slow_only)
        except Exception as e:
            print(f"[{lid}] ПОМИЛКА: {e}")
            failed.append(lid)
    if failed:
        print(f"\nЗБІЙ: {len(failed)} лекцій не озвучено: {', '.join(failed)}")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
