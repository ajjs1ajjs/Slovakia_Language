#!/usr/bin/env python3
"""Перевірка цілісності Anki .apkg: ZIP, SQLite, 2 напрямки карток, підколоди й аудіо."""
from __future__ import annotations

import json
import re
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path


def verify(path: Path) -> tuple[int, int, int, int]:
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
                models = json.loads(conn.execute("SELECT models FROM col").fetchone()[0])
                decks = json.loads(conn.execute("SELECT decks FROM col").fetchone()[0])
                notes = conn.execute("SELECT count(*) FROM notes").fetchone()[0]
                cards = conn.execute("SELECT count(*) FROM cards").fetchone()[0]
                orphan_cards = conn.execute(
                    "SELECT count(*) FROM cards c LEFT JOIN notes n ON n.id=c.nid WHERE n.id IS NULL"
                ).fetchone()[0]
                orphan_notes = conn.execute(
                    "SELECT count(*) FROM notes n LEFT JOIN cards c ON c.nid=n.id WHERE c.id IS NULL"
                ).fetchone()[0]
                if notes < 1 or cards != notes * 2 or orphan_cards or orphan_notes:
                    raise ValueError(
                        f"неузгоджені записи Anki: notes={notes}, cards={cards}, "
                        f"orphan_cards={orphan_cards}, orphan_notes={orphan_notes}"
                    )
                # у кожної ноти рівно дві картки з ord 0 і 1 (SK→UA та UA→SK)
                bad_ord = conn.execute(
                    "SELECT nid, count(*), group_concat(ord, ',') FROM cards GROUP BY nid "
                    "HAVING count(*) != 2 OR min(ord) != 0 OR max(ord) != 1"
                ).fetchall()
                if bad_ord:
                    raise ValueError(f"нотатка без двох напрямків картки: {bad_ord[:3]}")

                mid = conn.execute("SELECT DISTINCT mid FROM notes").fetchall()
                if len(mid) != 1 or str(mid[0][0]) not in models:
                    raise ValueError("нотатки посилаються на невідому модель Anki")
                model = models[str(mid[0][0])]
                tmpls = model.get("tmpls", [])
                if len(tmpls) != 2 or {t.get("ord") for t in tmpls} != {0, 1}:
                    raise ValueError(f"модель має містити 2 шаблони карток, знайдено {len(tmpls)}")
                req = model.get("req", [])
                if len(req) != 2:
                    raise ValueError(f"req моделі має містити 2 напрямки, знайдено {len(req)}")

                deck_ids = {int(k) for k in decks}
                bad_decks = conn.execute(
                    "SELECT DISTINCT did FROM cards"
                ).fetchall()
                unknown_decks = {int(r[0]) for r in bad_decks} - deck_ids
                if unknown_decks:
                    raise ValueError(f"картки посилаються на невідомі колоди: {sorted(unknown_decks)}")
                subdecks = [d for d in decks.values() if "::" in str(d.get("name", ""))]
                if len(subdecks) < 5:
                    raise ValueError(f"очікувалося 5 підколод A0..B2, знайдено {len(subdecks)}")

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
    return notes, cards, len(media), len(subdecks)


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("build/Slovak-0-B2.apkg")
    try:
        notes, cards, audio, subdecks = verify(path)
    except (OSError, ValueError, zipfile.BadZipFile, sqlite3.Error, json.JSONDecodeError) as exc:
        print(f"ERROR {path}: {exc}")
        return 1
    print(f"ANKI OK: {path} (notes={notes}, cards={cards}, subdecks={subdecks}, audio={audio})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
