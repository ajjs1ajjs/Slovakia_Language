#!/usr/bin/env python3
"""Перевірка зібраного PDF: сторінки + кількість вбудованих Sound-анотацій.

  python tools/verify_pdf.py build/pdf/004.pdf --expect-audio 004

Якщо --expect-audio задано, очікувана кількість звуків береться з
assets/audio/<ID>/index.json. Код виходу 1 — розбіжність.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
AUDIO = ROOT / "assets" / "audio"


def count_sounds(reader) -> int:
    total = 0
    for page in reader.pages:
        for annot in page.get("/Annots") or []:
            if str(annot.get_object().get("/Subtype")) == "/Sound":
                total += 1
    return total


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf", nargs="?", help="PDF для перевірки")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--all", action="store_true", help="перевірити всі build/pdf/<ID>.pdf")
    mode.add_argument("--course", action="store_true", help="перевірити повний PDF курсу")
    ap.add_argument("--expect-audio", default=None, metavar="LESSON_ID",
                    help="звірити кількість звуків з assets/audio/<ID>/index.json")
    a = ap.parse_args()
    if a.expect_audio and not re.fullmatch(r"\d{3}", a.expect_audio):
        ap.error("LESSON_ID має містити рівно три цифри")

    from pypdf import PdfReader

    if a.all or a.course:
        if a.pdf or a.expect_audio:
            ap.error("--all/--course не можна комбінувати з pdf або --expect-audio")
        if a.all:
            paths = sorted((ROOT / "build" / "pdf").glob("[0-9][0-9][0-9].pdf"))
            if len(paths) != 111:
                print(f"ERROR PDF лекцій: знайдено {len(paths)}, очікувалося 111")
                return 1
            expected_by_path = {p: p.stem for p in paths}
        else:
            paths = [ROOT / "build" / "Slovak-0-B2-full.pdf"]
            expected_by_path = {paths[0]: None}
    else:
        if not a.pdf:
            ap.error("вкажи pdf, --all або --course")
        paths = [Path(a.pdf)]
        expected_by_path = {paths[0]: a.expect_audio}

    failed = 0
    for path in paths:
        if not path.is_file():
            print(f"ERROR немає файлу {path}")
            failed += 1
            continue
        try:
            reader = PdfReader(str(path))
            if reader.is_encrypted:
                raise ValueError("PDF зашифрований")
            pages = len(reader.pages)
            if pages < 1:
                raise ValueError("PDF не містить сторінок")
            sounds = count_sounds(reader)
            expected_id = expected_by_path[path]
            if expected_id is None and (a.course or a.all):
                ids = sorted(p.name for p in AUDIO.iterdir() if p.is_dir())
                expected = 0
                for lid in ids:
                    idx_path = AUDIO / lid / "index.json"
                    index = json.loads(idx_path.read_text(encoding="utf-8"))
                    expected += len(index.get("slow", [])) + len(index.get("normal", []))
            elif expected_id:
                idx_path = AUDIO / expected_id / "index.json"
                index = json.loads(idx_path.read_text(encoding="utf-8"))
                expected = len(index.get("slow", [])) + len(index.get("normal", []))
            else:
                expected = None
            if expected is not None and sounds != expected:
                raise ValueError(f"звуків {sounds}, очікували {expected}")
            print(f"OK {path}: сторінок={pages} звуків={sounds}" + (f"/{expected}" if expected is not None else ""))
        except Exception as exc:
            print(f"ERROR {path}: {exc}")
            failed += 1
    print(f"\nPDF перевірено: {len(paths) - failed}/{len(paths)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
