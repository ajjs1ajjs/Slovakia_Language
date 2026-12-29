#!/usr/bin/env python3
"""Контент-лінтер курсу: перевіряє структуру лекцій, посилання на фото/аудіо та ключі.

  python tools/check_course.py           # звіт + код виходу 1 при помилках
  python tools/check_course.py --strict  # попередження теж валять перевірку

Коди виходу: 0 — чисто, 1 — є помилки (або попередження у --strict).
Скрипт нічого не змінює: лише читає файли.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from generate_audio import parse_script

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
FOTO = ROOT / "assets" / "foto"
AUDIO = ROOT / "assets" / "audio"
SCRIPTS = ROOT / "assets" / "audio-scripts"

# рівень -> очікувана кількість лекцій (див. KURIKULUM.md)
LEVELS = {
    "00_A0-Zaklady-vymova": 6,
    "01_A1-Prezitie": 20,
    "02_A2-Kazdodenny-zivot": 25,
    "03_B1-Nezavislost": 30,
    "04_B2-Sloboda": 30,
}

LESSON_RE = re.compile(r"^(\d{3})-(.+)\.md$")
# секції шаблону: шукаємо за ключовим словом, номер і діакритика не важливі
SECTIONS = {
    "FOTO": re.compile(r"(?m)^#{2,4}\s*\d*\.?\s*FOTO\b", re.I),
    "SLOVÍČKA": re.compile(r"(?m)^#{2,4}\s*\d*\.?\s*SLOV[IÍ][ČC]KA\b", re.I),
    "GRAMATIKA": re.compile(r"(?m)^#{2,4}\s*\d*\.?\s*GRAMATIKA\b", re.I),
    "VÝSLOVNOSŤ": re.compile(r"(?m)^#{2,4}\s*\d*\.?\s*V[ÝY]SLOVNOS[TŤ]\b", re.I),
    "CVIČENIA": re.compile(r"(?m)^#{2,4}\s*\d*\.?\s*CVI[ČC]ENIA\b", re.I),
}
KEY_RE = re.compile(r"(?i)K[ĽL]ÚČ|Kľúč|KĽÚČ")
PHOTO_REF_RE = re.compile(r"assets/foto/([A-Za-z0-9_.\-]+\.jpg)")
PLACEHOLDER_RE = re.compile(
    r"Поки фото|згенерувати AI|фото-заглушка|Unsplash|AI-фото|згенеруємо пізніше", re.I
)
LEGACY_QR_RE = re.compile(r"(?m)^#{1,4}\s*\d*\.?\s*QR\b")
LEGACY_ID_RE = re.compile(r"\bT\d{2,3}-\d{2}\b|\b\d{3}-(?:DIALOG|dialog)\.mp3\b")
SLOW_REF_RE = re.compile(r"(slow-\d{2}\.mp3)")
DIALOG_REF_RE = re.compile(r"(dialog-\d{2}\.mp3)")
SLOW_FILE_RE = re.compile(r"slow-\d{2}\.mp3$")
DIALOG_FILE_RE = re.compile(r"dialog-\d{2}\.mp3$")
CYR_RE = re.compile(r"[а-яА-ЯіІїЇєЄґҐ]")
HEADING_RE = re.compile(r"(?m)^#{2,4}\s*\d*\.?\s*(SLOVICKA|VYSLOVNOST|CVICENIA|DIALOG)\b")
FINAL_PALATAL_STOP_RE = re.compile(r"ɟ(?=[\s\]ˈˌ.,;:)])")
ACUTE_RE = re.compile(r"[\u0301\u00b4]")


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def err(self, where: str, msg: str) -> None:
        self.errors.append(f"{where}: {msg}")

    def warn(self, where: str, msg: str) -> None:
        self.warnings.append(f"{where}: {msg}")


def read_audio_index(path: Path, where: str, rep: Report) -> Optional[dict[str, list[dict]]]:
    try:
        index = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        rep.err(where, f"index.json не вдалося прочитати: {e}")
        return None
    if not isinstance(index, dict):
        rep.err(where, "index.json має бути JSON-об'єктом")
        return None

    clean: dict[str, list[dict]] = {}
    seen: set[str] = set()
    for section, pattern in (("slow", SLOW_FILE_RE), ("normal", DIALOG_FILE_RE)):
        if section not in index:
            rep.err(where, f"index.json не містить секцію {section}")
            return None
        entries = index.get(section, [])
        if not isinstance(entries, list):
            rep.err(where, f"index.json.{section} має бути масивом")
            return None
        clean_entries = []
        for pos, entry in enumerate(entries, 1):
            if not isinstance(entry, dict):
                rep.err(where, f"index.json.{section}[{pos}] має бути об'єктом")
                continue
            filename, phrase = entry.get("file"), entry.get("text")
            if not isinstance(filename, str) or not pattern.fullmatch(filename):
                rep.err(where, f"некоректне ім'я файлу в index.json.{section}[{pos}]: {filename!r}")
                continue
            if filename in seen:
                rep.err(where, f"дубль аудіофайлу в index.json: {filename}")
                continue
            if not isinstance(phrase, str) or not phrase.strip():
                rep.err(where, f"порожній або некоректний текст для {filename}")
                continue
            seen.add(filename)
            clean_entries.append(entry)
        clean[section] = clean_entries
    return clean


def load_lessons(rep: Report) -> dict[str, Path]:
    lessons: dict[str, Path] = {}
    for level, expected in LEVELS.items():
        d = ROOT / level
        if not d.is_dir():
            rep.err(level, "немає каталогу рівня")
            continue
        found = 0
        for f in sorted(d.glob("*.md")):
            m = LESSON_RE.match(f.name)
            if not m:
                rep.warn(f.name, "файл не відповідає схемі NNN-nazov.md")
                continue
            lid = m.group(1)
            if lid in lessons:
                rep.err(f.name, f"дубль ID {lid} (вже є {lessons[lid].name})")
                continue
            lessons[lid] = f
            found += 1
        if found != expected:
            rep.err(level, f"лекцій {found}, за курикулумом {expected}")
    return lessons


def check_vocab_row(lid: str, lineno: int, cols: list[str], rep: Report) -> tuple[str, str]:
    """Базова перевірка одного рядка SLOVÍČKA; повертає (SK, Audio)."""
    sk = cols[0] if cols else ""
    ipa = cols[2] if len(cols) >= 3 else ""
    tr = cols[3] if len(cols) >= 4 else ""
    audio = cols[4] if len(cols) >= 5 else ""
    where = f"L{lid}:{lineno}"

    if len(cols) < 4:
        rep.err(where, f"рядок SLOVÍČKA має менше 4 колонок: {cols}")
        return sk, audio
    if CYR_RE.search(sk):
        rep.err(where, f"кирилиця в словацькому слові «{sk}»")
    if ipa and ipa not in ("—", "-"):
        if CYR_RE.search(ipa):
            rep.err(where, f"кирилиця в IPA «{ipa}»")
        if "[" not in ipa or ipa.count("[") != ipa.count("]"):
            rep.err(where, f"незбалансовані дужки IPA: «{ipa}»")
        if sk.lower().rstrip("?!.,;:").endswith("ť") and FINAL_PALATAL_STOP_RE.search(ipa):
            rep.err(where, f"кінцеве ť передано як ɟ замість c: «{ipa}»")
        low = sk.lower()
        if "ch" in low and "x" not in ipa:
            rep.err(where, f"ch у «{sk}» має передаватися як x: «{ipa}»")
    if ACUTE_RE.search(tr):
        rep.err(where, f"наголос-акут у транскрипції (використовуй ВЕЛИКІ склади): «{tr}»")
    elif tr not in ("", "—", "-") and not any(ch.isupper() for ch in tr if ch.isalpha()):
        rep.err(where, f"у транскрипції не позначено наголос великими літерами: «{tr}»")
    return sk, audio


def check_vocab_audio(lid: str, rows: list[tuple[int, str, str]],
                      index: dict[str, list[dict]], rep: Report) -> None:
    slow_files = [e["file"] for e in index.get("slow", [])]
    if not slow_files:
        if rows and any(audio and audio not in ("—", "-") for _, _, audio in rows):
            rep.err(f"L{lid}", "у таблиці SLOVÍČKA є аудіо, але index.json.slow порожній")
        return
    if len(rows) != len(slow_files):
        rep.err(f"L{lid}", f"рядків SLOVÍČKA {len(rows)}, а slow-аудіо {len(slow_files)} — має бути 1 MP3 на рядок")
    known = set(slow_files)
    seen: dict[str, int] = {}
    for lineno, sk, audio in rows:
        if not SLOW_FILE_RE.fullmatch(audio):
            rep.err(f"L{lid}:{lineno}", f"у колонці Audio очікується slow-NN.mp3 для «{sk}», знайдено {audio!r}")
            continue
        if audio not in known:
            rep.err(f"L{lid}:{lineno}", f"посилання на {audio}, якого немає в index.json")
        if audio in seen:
            rep.err(f"L{lid}:{lineno}", f"спільний {audio} для рядків {seen[audio]} і {lineno} (різні слова)")
        else:
            seen[audio] = lineno


def check_lesson(lid: str, path: Path, rep: Report) -> None:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        rep.err(f"L{lid}", f"не UTF-8: {e}")
        return

    for name, rx in SECTIONS.items():
        if not rx.search(text):
            rep.err(f"L{lid}", f"немає секції {name}")

    if HEADING_RE.search(text):
        rep.err(f"L{lid}", "заголовок без діакритики (SLOVICKA/CVICENIA/...)")

    for m in PHOTO_REF_RE.finditer(text):
        if not (FOTO / m.group(1)).exists():
            rep.err(f"L{lid}", f"немає файлу фото {m.group(1)}")

    if PLACEHOLDER_RE.search(text):
        rep.err(f"L{lid}", "залишок заглушки/обіцянки («Поки фото», «згенеруємо пізніше»)")

    if LEGACY_QR_RE.search(text):
        rep.err(f"L{lid}", "секція QR лишилась від старої схеми (QR не використовується)")

    for m in LEGACY_ID_RE.finditer(text):
        rep.err(f"L{lid}", f"легасі-ідентифікатор аудіо «{m.group(0)}»")

    # ключі до вправ обов'язкові, якщо вправи є
    if SECTIONS["CVIČENIA"].search(text) and not KEY_RE.search(text):
        rep.err(f"L{lid}", "немає ключів до вправ")

    idx_path = AUDIO / lid / "index.json"
    index = read_audio_index(idx_path, f"L{lid}", rep) if idx_path.exists() else None
    if idx_path.exists() and index is None:
        return

    in_slov = False
    vocab_rows: list[tuple[int, str, str]] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if SECTIONS["SLOVÍČKA"].match(line):
            in_slov = True
            continue
        if in_slov and re.match(r"^#{2,4}\s", line):
            in_slov = False
        if in_slov and line.startswith("|") and not line.startswith("| SK") and not re.match(r"^\|[\s\-:|]+\|$", line):
            cols = [c.strip() for c in line.strip("|").split("|")]
            sk, audio = check_vocab_row(lid, lineno, cols, rep)
            vocab_rows.append((lineno, sk, audio))

    if index is not None:
        check_vocab_audio(lid, vocab_rows, index, rep)
        have_slow = {e["file"] for e in index.get("slow", [])}
        have_norm = {e["file"] for e in index.get("normal", [])}
        have_all = have_slow | have_norm
        for e in index.get("slow", []) + index.get("normal", []):
            if "[" in e.get("text", "") or "]" in e.get("text", ""):
                rep.err(f"L{lid}", f"неприбраний тег [...] в аудіо {e.get('file')}: {e.get('text')}")
        for ref in SLOW_REF_RE.findall(text):
            if ref not in have_slow:
                rep.err(f"L{lid}", f"посилання на {ref}, якого немає в index.json")
        for ref in DIALOG_REF_RE.findall(text):
            if ref not in have_norm:
                rep.err(f"L{lid}", f"посилання на {ref}, якого немає в index.json")
        for fn in sorted(have_all):
            if not (AUDIO / lid / fn).exists():
                rep.err(f"L{lid}", f"index.json вказує на відсутній {fn}")
        # порожній index.json — нормально для лекцій без озвучки (напр. тест A1),
        # але не тоді, коли текст посилається на slow-NN.mp3 або dialog-NN.mp3
        if not have_all and (SLOW_REF_RE.search(text) or DIALOG_REF_RE.search(text)):
            rep.err(f"L{lid}", "текст посилається на аудіо, а index.json порожній")
    else:
        rep.warn(f"L{lid}", "немає assets/audio/<ID>/index.json")

    script_path = SCRIPTS / f"{lid}.txt"
    if not script_path.exists():
        rep.warn(f"L{lid}", "немає audio-scripts/<ID>.txt")
        if index and (index.get("slow") or index.get("normal")):
            rep.err(f"L{lid}", "index.json має аудіо, але немає audio-scripts/<ID>.txt")
    elif index is not None:
        script_slow, script_normal = parse_script(script_path)
        idx_slow = [e["text"] for e in index.get("slow", [])]
        idx_normal = [e["text"] for e in index.get("normal", [])]
        if idx_slow != script_slow:
            rep.err(f"L{lid}", f"slow у скрипті ({len(script_slow)}) не збігається з index.json ({len(idx_slow)})")
        if idx_normal != script_normal:
            rep.err(f"L{lid}", f"normal у скрипті ({len(script_normal)}) не збігається з index.json ({len(idx_normal)})")


def check_audio(lessons: dict[str, Path], rep: Report) -> None:
    if not AUDIO.is_dir():
        rep.err("assets/audio", "немає каталогу аудіо")
        return
    for d in sorted(p for p in AUDIO.iterdir() if p.is_dir()):
        if d.name not in lessons:
            rep.err(f"audio/{d.name}", "аудіо без лекції")
            continue
        idx = d / "index.json"
        if not idx.exists():
            rep.err(f"audio/{d.name}", "немає index.json")
            continue
        index = read_audio_index(idx, f"audio/{d.name}", rep)
        if index is None:
            continue
        known = {e["file"] for e in index.get("slow", []) + index.get("normal", [])}
        for mp3 in sorted(d.glob("*.mp3")):
            if mp3.name not in known:
                rep.err(f"audio/{d.name}", f"{mp3.name} не згаданий в index.json")


def check_photos(lessons: dict[str, Path], rep: Report) -> None:
    if not FOTO.is_dir():
        rep.err("assets/foto", "немає каталогу фото")
        return
    sources = sorted(FOTO.glob("SOURCES_*.md"))
    if not sources:
        rep.err("assets/foto", "немає файлів атрибуції SOURCES_*.md")
        return
    attributed: dict[str, str] = {}
    for s in sources:
        for lineno, line in enumerate(s.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if not line.startswith("|"):
                continue
            cols = [c.strip() for c in line.strip("|").split("|")]
            if not cols or cols[0].lower() == "file" or re.fullmatch(r"[\s\-:|]+", cols[0]):
                continue
            where = f"{s.name}:{lineno}"
            if len(cols) != 4:
                rep.err(where, f"рядок атрибуції має 4 колонки, знайдено {len(cols)}")
                continue
            fname, _lesson, url, lic = cols
            if not fname.lower().endswith(".jpg"):
                rep.err(where, f"атрибуція для не-jpg файлу: {fname}")
                continue
            if fname in attributed:
                rep.err(where, f"дубль атрибуції для {fname} (вже є в {attributed[fname]})")
            attributed[fname] = s.name
            if "..." in line or "…" in line:
                rep.err(where, f"обрізана атрибуція для {fname} (є «...»)")
            parsed = urlsplit(url)
            if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc or any(ch.isspace() for ch in url):
                rep.err(where, f"некоректний URL джерела для {fname}: {url!r}")
            if not lic:
                rep.err(where, f"порожня ліцензія для {fname}")
            elif "CC BY" in lic and "(" not in lic:
                rep.warn(s.name, f"{fname}: CC BY/BY-SA без автора в дужках")
            if not (FOTO / fname).exists():
                rep.err(where, f"атрибуція вказує на відсутній файл {fname}")
    for jpg in sorted(FOTO.glob("*.jpg")):
        if jpg.name not in attributed:
            rep.err("assets/foto", f"{jpg.name} без атрибуції в SOURCES_*.md")

    # однакові файли фото під різними номерами лекцій — ознака дубліката
    by_hash: dict[str, list[str]] = {}
    for jpg in sorted(FOTO.glob("*.jpg")):
        digest = hashlib.md5(jpg.read_bytes()).hexdigest()
        by_hash.setdefault(digest, []).append(jpg.name)
    for names in by_hash.values():
        if len(names) > 1:
            rep.err("assets/foto", f"однакові фото-дублікати: {', '.join(names)}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true", help="попередження теж вважати помилкою")
    a = ap.parse_args()

    rep = Report()
    lessons = load_lessons(rep)
    for lid, path in lessons.items():
        check_lesson(lid, path, rep)
    check_audio(lessons, rep)
    check_photos(lessons, rep)

    for w in rep.warnings:
        print(f"WARN  {w}")
    for e in rep.errors:
        print(f"ERROR {e}")

    n_err, n_warn = len(rep.errors), len(rep.warnings)
    print(f"\nлекцій: {len(lessons)} · помилок: {n_err} · попереджень: {n_warn}")
    if n_err or (a.strict and n_warn):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
