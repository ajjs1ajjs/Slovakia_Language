#!/usr/bin/env python3
"""Перевірка автономного вебкурсу та всіх локальних посилань на ресурси."""
from __future__ import annotations

import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_HTML = ROOT / "build" / "web" / "index.html"


class ResourceParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.resources: list[str] = []
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        values = dict(attrs)
        if tag == "img" and values.get("src"):
            self.resources.append(values["src"])
        if tag == "button" and values.get("data-src"):
            self.resources.append(values["data-src"])
        if tag == "a" and values.get("href"):
            self.links.append(values["href"])


def verify(path: Path) -> tuple[int, int]:
    source = path.read_text(encoding="utf-8")
    match = re.search(
        r"const LESSONS = (.*?);\nconst GLOSSARY = (.*?);\nconst REFERENCE_HTML = (.*?);\nlet activeLevel",
        source,
        re.S,
    )
    if not match:
        raise ValueError("не знайдено LESSONS/GLOSSARY/REFERENCE_HTML у згенерованому HTML")
    lessons = json.loads(match.group(1))
    glossary = json.loads(match.group(2))
    reference_html = json.loads(match.group(3))
    if not isinstance(lessons, list) or len(lessons) != 111:
        raise ValueError(f"очікувалося 111 лекцій, знайдено {len(lessons) if isinstance(lessons, list) else 'не масив'}")
    if any(not isinstance(lesson, dict) for lesson in lessons):
        raise ValueError("масив LESSONS містить запис не-об'єкт")
    ids = [lesson.get("id") for lesson in lessons]
    if any(not isinstance(lid, str) for lid in ids):
        raise ValueError("ID лекції має бути рядком")
    if len(set(ids)) != 111 or any(not re.fullmatch(r"\d{3}", lid) for lid in ids):
        raise ValueError("ID лекцій відсутні, дублюються або мають некоректний формат")
    if not isinstance(glossary, list) or len(glossary) < 1000:
        raise ValueError(f"очікувався глосарій >= 1000 записів, знайдено {len(glossary) if isinstance(glossary, list) else 'не масив'}")
    if not isinstance(reference_html, str) or not reference_html.strip():
        raise ValueError("REFERENCE_HTML має бути непорожнім рядком (очікується DOVIEDOK-GRAMATIKA.md)")

    parser = ResourceParser()
    for lesson in lessons:
        if not isinstance(lesson.get("title"), str) or not isinstance(lesson.get("html"), str):
            raise ValueError(f"некоректні поля лекції {lesson.get('id')}")
        if not isinstance(lesson.get("searchText"), str) or not lesson["searchText"].strip():
            raise ValueError(f"у лекції {lesson.get('id')} немає searchText для повнотекстового пошуку")
        parser.feed(lesson["html"])

    for entry in glossary:
        if not isinstance(entry, dict) or not all(isinstance(entry.get(k), str) for k in ("lid", "level", "sk", "ua", "ipa", "tr")):
            raise ValueError("некоректний запис глосарію")
        if not re.fullmatch(r"\d{3}", entry["lid"]):
            raise ValueError(f"некоректний lid у глосарії: {entry['lid']!r}")
        audio = entry.get("audio", "")
        if audio:
            parser.resources.append(audio)

    asset_root = path.parent / "assets"
    checked = 0
    seen_resources: set[str] = set()
    for resource in parser.resources:
        if resource in seen_resources:
            continue
        seen_resources.add(resource)
        parsed = urlsplit(resource)
        if parsed.scheme or parsed.netloc or not resource.startswith("assets/"):
            raise ValueError(f"посилання на ресурс не є локальним: {resource}")
        target = (path.parent / resource).resolve()
        try:
            target.relative_to(asset_root.resolve())
        except ValueError as exc:
            raise ValueError(f"ресурс виходить за межі assets/: {resource}") from exc
        if not target.is_file():
            raise FileNotFoundError(f"відсутній ресурс: {resource}")
        checked += 1

    for link in parser.links:
        parsed = urlsplit(link)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"небезпечна схема зовнішнього посилання: {link}")
    return len(lessons), checked


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_HTML
    try:
        lessons, resources = verify(path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR {path}: {exc}")
        return 1
    print(f"WEB OK: {path} (lessons={lessons}, local resources={resources})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
