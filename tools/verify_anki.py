#!/usr/bin/env python3
"""Перевірка цілісності Anki .apkg: ZIP, SQLite та зв'язки аудіо."""
from __future__ import annotations

import json
import re
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path


def verify(path: Path) -> tuple[int, int]:
    if not path.is_file():
        raise FileNotFoundError(path)
    with zipfile.ZipFile(path) as archive:
        bad_member = archive.testzip()
        if bad_member:
            raise ValueError(f"пошкоджений ZIP member: {bad_member}")
        names = set(archive.namelist())
        if len(names) != len(archive.namelist()):
            raise ValueError("ZIP містить дубльовані імена файлів")
        if not {"collection.anki2", "media"}.issubset(names):
            raise ValueError("архів не містить collection.anki2 або media")
        media = json.loads(archive.read("media").decode("utf-8"))
        if not isinstance(media, dict):
            raise ValueError("media має бути JSON-об'єктом")
        for key, filename in media.items():
            if not isinstance(key, str) or not re.fullmatch(r"\d+", key):
                raise ValueError(f"некоректний media key: {key!r}")
            if not isinstance(filename, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", filename) or filename in {".", ".."}:
                raise ValueError(f"некоректне ім'я media: {filename!r}")
            if key not in names:
                raise ValueError(f"у ZIP немає media-файлу {key} ({filename})")
        if len(set(media.values())) != len(media):
            raise ValueError("media містить дубльовані імена файлів")
        archive_media = names - {"collection.anki2", "media"}
        if archive_media != set(media):
            raise ValueError("вміст media JSON не відповідає файлам у ZIP")

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "collection.anki2"
            db_path.write_bytes(archive.read("collection.anki2"))
            conn = sqlite3.connect(db_path)
            try:
                integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
                if integrity != "ok":
                    raise ValueError(f"SQLite integrity_check: {integrity}")
                notes = conn.execute("SELECT count(*) FROM notes").fetchone()[0]
                cards = conn.execute("SELECT count(*) FROM cards").fetchone()[0]
                orphan_cards = conn.execute(
                    "SELECT count(*) FROM cards c LEFT JOIN notes n ON n.id=c.nid WHERE n.id IS NULL"
                ).fetchone()[0]
                if notes < 1 or cards != notes or orphan_cards:
                    raise ValueError(f"неузгоджені записи Anki: notes={notes}, cards={cards}, orphan={orphan_cards}")
                used_audio = set()
                for (fields,) in conn.execute("SELECT flds FROM notes"):
                    used_audio.update(re.findall(r"\[sound:([^\]]+)\]", fields))
                missing_audio = used_audio - set(media.values())
                if missing_audio:
                    raise ValueError(f"у нотатках є відсутнє аудіо: {sorted(missing_audio)[:5]}")
                unused_audio = set(media.values()) - used_audio
                if unused_audio:
                    raise ValueError(f"media містить невикористане аудіо: {sorted(unused_audio)[:5]}")
            finally:
                conn.close()
    return notes, len(media)


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("build/Slovak-0-B2.apkg")
    try:
        notes, audio = verify(path)
    except (OSError, ValueError, zipfile.BadZipFile, sqlite3.Error, json.JSONDecodeError) as exc:
        print(f"ERROR {path}: {exc}")
        return 1
    print(f"ANKI OK: {path} (notes={notes}, cards={notes}, audio={audio})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
