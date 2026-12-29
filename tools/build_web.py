#!/usr/bin/env python3
"""Генерація автономного інтерактивного веб-курсу (HTML + аудіо в будь-якому браузері).

  python tools/build_web.py            # build/web/index.html (використовує ../../assets/)
  python tools/build_web.py --bundle   # копіює assets/foto та assets/audio у build/web/assets/
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import urlsplit

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build" / "web"

LEVELS = [
    ("00_A0-Zaklady-vymova", "A0", "Основи вимови"),
    ("01_A1-Prezitie", "A1", "Виживання"),
    ("02_A2-Kazdodenny-zivot", "A2", "Щоденне життя"),
    ("03_B1-Nezavislost", "B1", "Незалежність"),
    ("04_B2-Sloboda", "B2", "Вільне спілкування"),
]


def load_sources() -> dict[str, tuple[str, str]]:
    info: dict[str, tuple[str, str]] = {}
    for src in sorted((ROOT / "assets" / "foto").glob("SOURCES_*.md")):
        for line in src.read_text(encoding="utf-8").splitlines():
            if line.startswith("|") and not line.startswith("| file") and not line.startswith("|---"):
                cols = [c.strip() for c in line.strip("|").split("|")]
                if len(cols) >= 4:
                    url = cols[2]
                    parsed = urlsplit(url)
                    if parsed.scheme.lower() in {"http", "https"} and parsed.netloc:
                        info[cols[0]] = (url, cols[3])
    return info


def load_audio_index(path: Path, lesson_id: str) -> dict[str, list[dict[str, str]]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"[{lesson_id}] не вдалося прочитати {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"[{lesson_id}] audio index має бути JSON-об'єктом")

    result: dict[str, list[dict[str, str]]] = {}
    seen: set[str] = set()
    for section in ("slow", "normal"):
        if section not in data:
            raise ValueError(f"[{lesson_id}] audio index не містить секцію {section}")
        entries = data.get(section, [])
        if not isinstance(entries, list):
            raise ValueError(f"[{lesson_id}] audio index.{section} має бути масивом")
        clean_entries = []
        for entry in entries:
            if not isinstance(entry, dict):
                raise ValueError(f"[{lesson_id}] audio index.{section} містить некоректний запис")
            filename, phrase = entry.get("file"), entry.get("text")
            expected_prefix = "slow" if section == "slow" else "dialog"
            if not isinstance(filename, str) or not re.fullmatch(rf"{expected_prefix}-\d{{2}}\.mp3", filename):
                raise ValueError(f"[{lesson_id}] некоректне ім'я аудіофайлу в index.json: {filename!r}")
            if filename in seen:
                raise ValueError(f"[{lesson_id}] дубль аудіофайлу в index.json: {filename}")
            seen.add(filename)
            if not isinstance(phrase, str) or not phrase.strip():
                raise ValueError(f"[{lesson_id}] текст аудіозапису {filename} порожній або некоректний")
            audio_path = ROOT / "assets" / "audio" / lesson_id / filename
            if not audio_path.is_file():
                raise ValueError(f"[{lesson_id}] немає аудіофайлу {filename}")
            clean_entries.append({"file": filename, "text": phrase})
        result[section] = clean_entries
    return result


def inline_html(s: str) -> str:
    s = re.sub(r"\\([*_`#>\[\]()!\\-])", r"\1", s)
    s = html.escape(s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\w)\*([^*\n]+?)\*(?!\w)", r"<em>\1</em>", s)
    return s


def audio_btn(src: str, label: str = "▶", title: str = "") -> str:
    esc = html.escape(src, quote=True)
    ttl = html.escape(title or src, quote=True)
    return (
        f'<button type="button" class="play-btn" data-src="{esc}" '
        f'title="{ttl}" aria-label="Прослухати: {ttl}">{label}</button>'
    )


STOPWORDS = {
    "a", "sa", "na", "je", "ze", "so", "som", "si", "by", "do", "v", "k", "u",
    "o", "s", "z", "i", "aj", "to", "ta", "ten", "tu", "tam", "mi", "ti", "mu",
    "ju", "ma", "co", "ako", "kde",
}
WORD_RE = re.compile(r"[a-záčďéíĺľňóôŕšťúýž]+")
DIALOG_LINE_RE = re.compile(r"^(?:[—–]\s|\d+\.\s+[—–]|\d+\.\s+\*\*[^*:]+:\*\*)")


def content_tokens(text: str) -> set[str]:
    return {w for w in WORD_RE.findall(text.lower()) if len(w) >= 3 and w not in STOPWORDS}


def map_dialog_audio(lines: list[str], entries: list[dict[str, str]]) -> dict[int, list[str]]:
    """Прив'язати normal-аудіо до рядків секції 4 / діалогу за текстом, а не за індексом."""
    bounds: list[tuple[int, str]] = []
    for i, raw in enumerate(lines):
        s = raw.strip()
        if re.match(r"^#{2,4}\s+", s):
            bounds.append((i, re.sub(r"^#{2,4}\s*", "", s).strip()))
    candidates: list[int] = []
    for bi, (start, hd) in enumerate(bounds):
        end = bounds[bi + 1][0] if bi + 1 < len(bounds) else len(lines)
        is_sec4 = bool(re.match(r"^4\.", hd))
        is_dialog_hd = bool(re.search(r"DIAL[OÓ]G|ROZHOVOR|DISKUSIA", hd, re.I))
        if not (is_sec4 or is_dialog_hd):
            continue
        for i in range(start + 1, end):
            s = lines[i].strip()
            if (not s or s.startswith("|") or s.startswith("---") or s.startswith("<")
                    or s.startswith("assets/foto/") or re.match(r"^\*\*Úroveň", s)):
                continue
            candidates.append(i)
    candidates = list(dict.fromkeys(candidates))
    cand_tokens = {i: content_tokens(lines[i]) for i in candidates}
    cand_norm = {i: re.sub(r"\s+", " ", lines[i].lower()) for i in candidates}
    used: dict[int, int] = {}
    mapping: dict[int, list[str]] = {}
    for e in entries:
        text = e.get("text", "")
        a = content_tokens(text)
        if not a:
            continue
        norm_text = re.sub(r"\s+", " ", text.lower().strip())
        best_idx = None
        best_score = -1.0
        for i in candidates:
            line_tokens = cand_tokens[i]
            if len(a) <= 2:
                if not a.issubset(line_tokens):
                    continue
                cov = 1.0
            else:
                inter = len(a & line_tokens)
                if inter < 2:
                    continue
                cov = inter / len(a)
                if cov < 0.6:
                    continue
            score = cov
            if norm_text and norm_text in cand_norm[i]:
                score += 0.3
            score -= 0.001 * used.get(i, 0)
            if score > best_score:
                best_score = score
                best_idx = i
        if best_idx is not None:
            mapping.setdefault(best_idx, []).append(e["file"])
            used[best_idx] = used.get(best_idx, 0) + 1
    return mapping


def render_table_html(rows_raw: list[str]) -> str:
    rows = []
    for t in rows_raw:
        cells = [c.strip() for c in re.sub(r"^\||\|$", "", t).split("|")]
        if all(re.match(r"^:?-{2,}:?$", c.replace(" ", "")) for c in cells):
            continue
        rows.append(cells)
    if not rows:
        return ""
    hdr, body = rows[0], rows[1:]
    out = ["<div class='tbl-wrap'><table><thead><tr>"]
    for h in hdr:
        out.append(f"<th>{inline_html(h)}</th>")
    out.append("</tr></thead><tbody>")
    for r in body:
        r = (r + [""] * len(hdr))[: len(hdr)]
        out.append("<tr>" + "".join(f"<td>{inline_html(c)}</td>" for c in r) + "</tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


def load_quiz(lid: str) -> dict | None:
    """Інтерактивний тест лекції з assets/tests/<ID>.json (якщо є)."""
    path = ROOT / "assets" / "tests" / f"{lid}.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def render_quiz(quiz: dict) -> str:
    """HTML-форма тесту; перевірка відповідей — у JS сторінки."""
    out = ["<form class='quiz' novalidate><h3>Інтерактивний тест</h3>",
           f"<p>{html.escape(quiz.get('note', ''))}</p>"]
    for item in quiz["questions"]:
        options = item.get("options")
        accept = [item["answer"]] if options else item["accept"]
        data = html.escape(json.dumps(accept, ensure_ascii=False), quote=True)
        out.append(f"<fieldset data-accept='{data}'><legend>{item['n']}. {html.escape(item['q'])}</legend>")
        if options:
            for opt in options:
                out.append(f"<label><input type='radio' name='q{item['n']}' value='{html.escape(opt, quote=True)}'> "
                           f"{html.escape(opt)}</label>")
        else:
            out.append(f"<input type='text' name='q{item['n']}' autocomplete='off' autocapitalize='off' "
                       f"spellcheck='false' aria-label='Відповідь {item['n']}'>")
        out.append("<div class='verdict' aria-live='polite'></div></fieldset>")
    bands = html.escape(json.dumps(quiz.get("bands", []), ensure_ascii=False), quote=True)
    out.append(f"<div class='quiz-actions'><button type='submit'>Перевірити</button> "
               f"<button type='reset'>Почати знову</button></div>"
               f"<p class='quiz-score' data-bands='{bands}' role='status'></p></form>")
    return "".join(out)


def render_lesson_html(lid: str, md_path: Path, asset_prefix: str, sources: dict[str, tuple[str, str]]) -> dict:
    lines = md_path.read_text(encoding="utf-8").splitlines()
    title = next((ln[2:].strip() for ln in lines if ln.startswith("# ")), md_path.stem)
    idx_path = ROOT / "assets" / "audio" / lid / "index.json"
    audio_idx = load_audio_index(idx_path, lid) if idx_path.exists() else {"slow": [], "normal": []}
    normal_entries = audio_idx.get("normal", [])
    normal_titles = {e["file"]: e["text"] for e in normal_entries}
    line_audio = map_dialog_audio(lines, normal_entries)

    parts: list[str] = []
    tbl: list[str] = []
    in_key = False
    in_list = False
    list_tag = "ul"
    in_dialog = False
    section_is_4 = False

    def close_list():
        nonlocal in_list
        if in_list:
            parts.append(f"</{list_tag}>")
            in_list = False

    def flush_tbl():
        nonlocal tbl
        if not tbl:
            return
        html_tbl = render_table_html(tbl)
        # зберегти спеціальну колонку Audio для словникових таблиць
        raw = tbl
        tbl = []
        if not raw:
            return
        rows = []
        for t in raw:
            cells = [c.strip() for c in re.sub(r"^\||\|$", "", t).split("|")]
            if all(re.match(r"^:?-{2,}:?$", c.replace(" ", "")) for c in cells):
                continue
            rows.append(cells)
        if not rows:
            return
        hdr, body = rows[0], rows[1:]
        is_audio_col = len(hdr) >= 5 and re.search(r"audio|▶|слухай", hdr[4], re.I)
        if not is_audio_col:
            parts.append(html_tbl)
            return
        rendered = ["<div class='tbl-wrap'><table><thead><tr>"]
        for h in hdr:
            rendered.append(f"<th>{inline_html(h)}</th>")
        rendered.append("</tr></thead><tbody>")
        for r in body:
            r = (r + [""] * len(hdr))[: len(hdr)]
            rendered.append("<tr>")
            for ci, c in enumerate(r):
                if ci == 4:
                    btns = [audio_btn(f"{asset_prefix}/audio/{lid}/{fn}") for fn in re.findall(r"(?:slow|dialog)-\d{2}\.mp3", c)]
                    rendered.append("<td>" + (" ".join(btns) if btns else "—") + "</td>")
                else:
                    rendered.append(f"<td>{inline_html(c)}</td>")
            rendered.append("</tr>")
        rendered.append("</tbody></table></div>")
        parts.append("".join(rendered))

    def btns_for(lineno: int) -> str:
        return " ".join(
            audio_btn(f"{asset_prefix}/audio/{lid}/{fn}", "▶", normal_titles.get(fn, ""))
            for fn in line_audio.get(lineno, [])
        )

    for lineno, raw in enumerate(lines):
        s = raw.strip()
        if s.startswith("# "):
            continue
        if "<details" in s or "<summary" in s:
            flush_tbl(); close_list()
            if not in_key:
                parts.append("<details class='key-box'><summary>KĽÚČ / Ключі — перевірити себе</summary>")
                in_key = True
            continue
        if "</details>" in s:
            close_list()
            if in_key:
                parts.append("</details>")
                in_key = False
            continue
        if re.match(r"^#{2,4}\s+", s):
            flush_tbl(); close_list()
            if in_key:
                parts.append("</details>"); in_key = False
            hd = re.sub(r"^#{2,4}\s*", "", s)
            in_dialog = bool(re.search(r"DIAL[OÓ]G", hd, re.I))
            section_is_4 = bool(re.match(r"^4\.", hd))
            parts.append(f"<h3>{inline_html(hd)}</h3>")
            continue
        if re.match(r"^\|.*\|$", s):
            close_list()
            tbl.append(s)
            continue
        flush_tbl()
        if not s:
            close_list()
            continue
        if s.startswith("---"):
            close_list()
            parts.append("<hr>")
            continue
        if re.match(r"^\*\*Úroveň:\*\*|^Úroveň:", s):
            close_list()
            parts.append(f"<div class='meta-bar'>{inline_html(s)}</div>")
            continue
        if re.match(r"^\*\*Kľúč", s):
            close_list()
            if not in_key:
                parts.append("<details class='key-box'><summary>KĽÚČ / Ключі — перевірити себе</summary>")
                in_key = True
            rest = re.sub(r"^\*\*Kľúč[^*]*\*\*\s*:?\s*", "", s).strip()
            if rest:
                parts.append(f"<p>{inline_html(rest)}</p>")
            continue
        if "assets/foto/" in s:
            close_list()
            m = re.search(r"assets/foto/([A-Za-z0-9_.\-]+\.jpg)", s)
            if m:
                fn = m.group(1)
                cap = re.sub(r"`?assets/foto/[A-Za-z0-9_.\-]+\.jpg`?\s*[—–-]?\s*", "", s).strip()
                url, lic = sources.get(fn, ("", ""))
                credit = f" · <a href='{html.escape(url, quote=True)}' target='_blank' rel='noopener'>{html.escape(lic)}</a>" if url else ""
                parts.append(
                    f"<figure><img src='{asset_prefix}/foto/{fn}' loading='lazy' alt='{html.escape(title, quote=True)}'>"
                    f"<figcaption>{inline_html(cap)}{credit}</figcaption></figure>"
                )
            continue
        if "audio-scripts/" in s or s.startswith("Джерело: Wikimedia Commons"):
            continue
        if s.startswith(">"):
            close_list()
            parts.append(f"<blockquote>{inline_html(s.lstrip('> ').strip())}</blockquote>")
            continue
        if (in_dialog or section_is_4) and DIALOG_LINE_RE.match(s):
            close_list()
            parts.append(f"<div class='dialog-line'>{btns_for(lineno)}<span>{inline_html(s)}</span></div>")
            continue
        m_num = re.match(r"^(\d+)\.\s+(.*)$", s)
        m_bul = re.match(r"^\\?[*\-]\s+(.*)$", s)
        if m_num or m_bul:
            want = "ol" if m_num else "ul"
            if not in_list or list_tag != want:
                close_list()
                list_tag = want
                parts.append(f"<{list_tag}>")
                in_list = True
            txt = m_num.group(2) if m_num else m_bul.group(1)
            parts.append(f"<li>{btns_for(lineno)}{inline_html(txt)}</li>")
            continue
        close_list()
        parts.append(f"<p>{btns_for(lineno)}{inline_html(s)}</p>")

    flush_tbl(); close_list()
    if in_key:
        parts.append("</details>")

    quiz = load_quiz(lid)
    if quiz:
        parts.append(render_quiz(quiz))

    # Додаткова аудіо-дошка для тренувань
    board_btns = []
    for tag, arr in (("SLOW", audio_idx.get("slow", [])), ("DIALÓG", normal_entries)):
        for e in arr:
            fn = e["file"]
            board_btns.append(
                f"<div class='board-item{' board-dialog' if tag == 'DIALÓG' else ''}'><span class='tag'>{tag}</span>"
                f"{audio_btn(f'{asset_prefix}/audio/{lid}/{fn}', '▶', e['text'])} "
                f"<span>{html.escape(e['text'])}</span></div>"
            )
    if board_btns:
        parts.append("<details class='board-box'><summary>Повна аудіо-дошка лекції</summary><div class='board-grid'>" + "".join(board_btns) + "</div></details>")

    search_text = (title + " " + " ".join(lines)).lower()
    return {"id": lid, "title": title, "html": "\n".join(parts), "searchText": search_text}


def render_simple_md(text: str) -> str:
    """Мінімальний рендер Markdown для довідника (без аудіо/фото)."""
    parts: list[str] = []
    tbl: list[str] = []
    in_list = False
    list_tag = "ul"
    skip_title = True

    def close_list():
        nonlocal in_list
        if in_list:
            parts.append(f"</{list_tag}>")
            in_list = False

    def flush_tbl():
        nonlocal tbl
        if tbl:
            parts.append(render_table_html(tbl))
            tbl = []

    for raw in text.splitlines():
        s = raw.strip()
        if s.startswith("# "):
            if skip_title:
                skip_title = False
            else:
                parts.append(f"<h3>{inline_html(s[2:])}</h3>")
            continue
        if re.match(r"^#{2,3}\s+", s):
            flush_tbl(); close_list()
            hd = re.sub(r"^#{2,3}\s*", "", s)
            parts.append(f"<h3>{inline_html(hd)}</h3>")
            continue
        if s.startswith("|") and s.endswith("|"):
            close_list()
            tbl.append(s)
            continue
        flush_tbl()
        if not s:
            close_list()
            continue
        if s.startswith("---"):
            close_list(); parts.append("<hr>"); continue
        if s.startswith(">"):
            close_list(); parts.append(f"<blockquote>{inline_html(s.lstrip('> ').strip())}</blockquote>"); continue
        m_num = re.match(r"^(\d+)\.\s+(.*)$", s)
        m_bul = re.match(r"^[-*]\s+(.*)$", s)
        if m_num or m_bul:
            want = "ol" if m_num else "ul"
            if not in_list or list_tag != want:
                close_list()
                list_tag = want
                parts.append(f"<{list_tag}>")
                in_list = True
            parts.append(f"<li>{inline_html(m_num.group(2) if m_num else m_bul.group(1))}</li>")
            continue
        close_list()
        parts.append(f"<p>{inline_html(s)}</p>")
    flush_tbl(); close_list()
    return "\n".join(parts)


def build_web(bundle: bool) -> None:
    if OUT.is_symlink() or OUT.parent.is_symlink():
        raise RuntimeError(f"відмова збирати вебкурс через symlink у build output: {OUT}")
    OUT.mkdir(parents=True, exist_ok=True)
    if bundle:
        asset_prefix = "assets"
        assets_root = OUT / "assets"
        if assets_root.is_symlink():
            raise RuntimeError(f"відмова використовувати symlink у build output: {assets_root}")
        for sub in ("foto", "audio"):
            dst = assets_root / sub
            if dst.is_symlink():
                raise RuntimeError(f"відмова перезаписувати symlink у build output: {dst}")
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(ROOT / "assets" / sub, dst)
        for src in (OUT / "assets" / "foto").glob("SOURCES_*.md"):
            src.unlink()
    else:
        asset_prefix = "../../assets"

    sources = load_sources()
    lessons = []
    for folder, lv, lv_name in LEVELS:
        dd = ROOT / folder
        if not dd.is_dir():
            continue
        for md in sorted(dd.glob("*.md")):
            m = re.match(r"^(\d{3})-(.+)\.md$", md.name)
            if not m:
                continue
            item = render_lesson_html(m.group(1), md, asset_prefix, sources)
            item["level"] = lv
            item["level_name"] = lv_name
            lessons.append(item)

    glossary = []
    try:
        import build_anki
        for c in build_anki.parse_vocab():
            audio = ""
            if c.get("audio_path"):
                audio = f"{asset_prefix}/audio/{c['lid']}/{c['audio_path'].name}"
            glossary.append({
                "lid": c["lid"], "level": c["level"], "sk": c["sk"], "ua": c["ua"],
                "ipa": c["ipa"], "tr": c["tr"], "audio": audio,
            })
    except Exception:
        glossary = []

    ref_path = ROOT / "DOVIEDOK-GRAMATIKA.md"
    reference_html = render_simple_md(ref_path.read_text(encoding="utf-8")) if ref_path.exists() else ""

    data_json = json.dumps(lessons, ensure_ascii=False).replace("</", "<\\/")
    glossary_json = json.dumps(glossary, ensure_ascii=False).replace("</", "<\\/")
    reference_json = json.dumps(reference_html, ensure_ascii=False).replace("</", "<\\/")
    template = f"""<!DOCTYPE html>
<html lang="uk">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Slovenčina 0 → B2 — Інтерактивний курс</title>
<style>
:root {{ --blue:#0b4ea2; --bg:#f8fafc; --card:#ffffff; --border:#e2e8f0; --text:#0f172a; --muted:#64748b; --soft:#f1f5f9; --active:#e0ecff; --dialog:#f2f7ff; --keybg:#f0fdf4; --keyborder:#bbf7d0; --keytext:#166534; --code:#eef1f6; }}
body.dark {{ --blue:#3b82f6; --bg:#0f172a; --card:#1e293b; --border:#334155; --text:#e2e8f0; --muted:#94a3b8; --soft:#273449; --active:#1e3a5f; --dialog:#1e293b; --keybg:#14532d33; --keyborder:#166534; --keytext:#86efac; --code:#334155; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; font-family:system-ui,-apple-system,Segoe UI,Roboto,Arial,sans-serif; background:var(--bg); color:var(--text); display:flex; min-height:100vh; }}
aside {{ width:320px; background:var(--card); border-right:1px solid var(--border); display:flex; flex-direction:column; position:sticky; top:0; height:100vh; flex-shrink:0; }}
.brand {{ padding:14px 16px; background:var(--blue); color:#fff; font-weight:700; font-size:16px; }}
.brand small {{ display:block; font-weight:400; opacity:.85; font-size:12px; margin-top:2px; }}
.controls {{ padding:10px; border-bottom:1px solid var(--border); display:flex; flex-direction:column; gap:8px; }}
.controls input {{ width:100%; padding:7px 10px; border:1px solid var(--border); border-radius:6px; font-size:13px; background:var(--card); color:var(--text); }}
.lvl-tabs {{ display:flex; gap:4px; flex-wrap:wrap; }}
.lvl-tabs button {{ flex:1; border:1px solid var(--border); background:var(--soft); color:var(--text); border-radius:6px; padding:4px 6px; font-size:12px; cursor:pointer; }}
.lvl-tabs button.active {{ background:var(--blue); color:#fff; border-color:var(--blue); }}
.ref-links {{ display:flex; gap:6px; }}
.ref-links button, .progress-tools button {{ flex:1; border:1px solid var(--border); background:var(--soft); color:var(--text); border-radius:6px; padding:5px 6px; font-size:12px; cursor:pointer; }}
.progress-tools {{ display:flex; gap:6px; padding:8px 10px; border-top:1px solid var(--border); }}
.nav-list {{ overflow-y:auto; flex:1; padding:6px; }}
.nav-item {{ display:flex; align-items:center; gap:6px; width:100%; text-align:left; border:0; background:transparent; padding:7px 8px; border-radius:6px; cursor:pointer; font-size:13px; color:var(--text); }}
.nav-item:hover {{ background:var(--soft); }}
.nav-item.active {{ background:var(--active); color:var(--blue); font-weight:600; }}
.nav-item .lid {{ font-weight:700; font-size:11px; color:var(--blue); min-width:28px; }}
.nav-item .done {{ margin-left:auto; color:#16a34a; font-size:12px; }}
.backdrop {{ display:none; }}
main {{ flex:1; padding:24px 32px; max-width:980px; margin:0 auto; width:100%; min-width:0; }}
.topbar {{ display:flex; justify-content:space-between; align-items:center; gap:10px; margin-bottom:12px; flex-wrap:wrap; }}
.topbar h1 {{ margin:0; font-size:23px; color:var(--blue); flex:1; min-width:180px; }}
.top-actions {{ display:flex; align-items:center; gap:6px; flex-wrap:wrap; }}
.icon-btn, .top-actions button {{ padding:7px 10px; border-radius:8px; border:1px solid var(--border); background:var(--card); color:var(--text); cursor:pointer; font-size:13px; }}
.done-btn.checked {{ background:#dcfce7; border-color:#16a34a; color:#166534; font-weight:600; }}
.audio-status {{ min-height:18px; font-size:12px; color:#b45309; margin-bottom:6px; }}
.card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:22px; box-shadow:0 1px 3px rgba(0,0,0,.04); }}
.meta-bar {{ background:var(--active); color:var(--blue); padding:8px 12px; border-radius:8px; margin-bottom:14px; font-size:14px; }}
h3 {{ background:var(--blue); color:#fff; padding:6px 12px; border-radius:6px; font-size:15px; margin:20px 0 10px; }}
h4 {{ margin:14px 0 8px; color:var(--blue); }}
figure {{ margin:10px 0 16px; text-align:center; }}
figure img {{ max-width:100%; max-height:320px; border-radius:8px; object-fit:contain; }}
figcaption {{ font-size:12px; color:var(--muted); margin-top:6px; }}
.tbl-wrap {{ overflow-x:auto; }}
table {{ width:100%; border-collapse:collapse; margin:8px 0 14px; font-size:14px; }}
th, td {{ border:1px solid var(--border); padding:7px 9px; text-align:left; vertical-align:top; }}
th {{ background:var(--blue); color:#fff; }}
tr:nth-child(even) td {{ background:var(--soft); }}
code {{ background:var(--code); padding:1px 5px; border-radius:4px; font-size:90%; }}
.dialog-line {{ display:flex; align-items:flex-start; gap:6px; flex-wrap:wrap; background:var(--dialog); padding:8px 10px; border-radius:8px; margin:6px 0; }}
.play-btn {{ background:var(--blue); color:#fff; border:0; border-radius:6px; padding:3px 9px; cursor:pointer; font-size:12px; flex-shrink:0; margin-right:4px; }}
.play-btn.playing {{ background:#16a34a; }}
.key-box, .board-box {{ margin-top:14px; border:1px solid var(--keyborder); background:var(--keybg); border-radius:8px; padding:10px 12px; }}
.board-box {{ border-color:var(--border); background:var(--bg); }}
.key-box summary, .board-box summary {{ cursor:pointer; font-weight:600; color:var(--keytext); }}
.board-box summary {{ color:var(--blue); }}
.board-grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(260px,1fr)); gap:8px; margin-top:10px; }}
.board-item {{ background:var(--card); border:1px solid var(--border); border-radius:6px; padding:8px; font-size:13px; display:flex; align-items:center; gap:6px; }}
.tag {{ background:var(--blue); color:#fff; font-size:10px; font-weight:700; padding:2px 5px; border-radius:4px; }}
.pager {{ display:flex; justify-content:space-between; margin-top:16px; }}
.pager button {{ padding:8px 14px; border-radius:8px; border:1px solid var(--border); background:var(--card); color:var(--text); cursor:pointer; font-size:14px; }}
blockquote {{ border-left:4px solid var(--blue); margin:8px 0; padding:4px 12px; color:var(--muted); background:var(--bg); }}
.glossary-tools {{ display:flex; gap:8px; flex-wrap:wrap; margin:10px 0 14px; }}
.glossary-tools input, .glossary-tools select {{ padding:7px 10px; border:1px solid var(--border); border-radius:6px; background:var(--card); color:var(--text); font-size:13px; }}
.glossary-tools input {{ flex:1; min-width:180px; }}
.ref-nav {{ display:flex; gap:8px; flex-wrap:wrap; margin-bottom:10px; }}
.ref-nav button {{ border:1px solid var(--border); background:var(--soft); color:var(--text); border-radius:6px; padding:5px 9px; cursor:pointer; font-size:12px; }}
#mobileMenuBtn {{ display:none; }}
.quiz fieldset {{ border:1px solid var(--border); border-radius:8px; margin:0 0 10px; padding:8px 12px; min-width:0; }}
.quiz fieldset.right {{ border-color:#2e8b57; }}
.quiz fieldset.wrong {{ border-color:#c0392b; }}
.quiz label {{ display:inline-block; margin:4px 14px 4px 0; cursor:pointer; }}
.quiz input[type=text] {{ width:min(100%, 320px); padding:6px 9px; border:1px solid var(--border); border-radius:6px; background:var(--card); color:var(--text); }}
.quiz button {{ border:1px solid var(--border); background:var(--soft); color:var(--text); border-radius:6px; padding:7px 14px; cursor:pointer; }}
.quiz-score {{ font-weight:600; }}
@media (max-width: 820px) {{
  body {{ display:block; }}
  aside {{ position:fixed; left:0; top:0; bottom:0; width:min(320px, 88vw); height:100vh; z-index:50; transform:translateX(-105%); transition:transform .2s ease; box-shadow:4px 0 18px rgba(0,0,0,.25); }}
  body.nav-open aside {{ transform:none; }}
  body.nav-open .backdrop {{ display:block; position:fixed; inset:0; background:rgba(0,0,0,.45); z-index:40; }}
  main {{ padding:14px; max-width:100%; }}
  #mobileMenuBtn {{ display:inline-flex; }}
}}
</style>
</head>
<body>
<aside id="sidebar" aria-label="Навігація курсом">
  <div class="brand">Slovenčina 0 → B2 <small id="progressText">Прогрес: 0 / 111</small></div>
  <div class="controls">
    <input id="search" type="search" placeholder="Пошук за назвою або текстом..." aria-label="Пошук лекцій">
    <div class="lvl-tabs" id="lvlTabs"></div>
    <div class="ref-links">
      <button type="button" id="glossaryBtn">📚 Глосарій</button>
      <button type="button" id="grammarBtn">📖 Граматика</button>
    </div>
  </div>
  <div class="nav-list" id="navList"></div>
  <div class="progress-tools">
    <button type="button" id="exportBtn" title="Експортувати прогрес у JSON">⬇ Прогрес</button>
    <button type="button" id="importBtn" title="Імпортувати прогрес із JSON">⬆ Імпорт</button>
    <input id="importFile" type="file" accept="application/json" hidden>
  </div>
</aside>
<div class="backdrop" id="backdrop"></div>
<main>
  <div class="topbar">
    <button type="button" id="mobileMenuBtn" class="icon-btn" aria-label="Відкрити меню">☰</button>
    <h1 id="lessonTitle"></h1>
    <div class="top-actions">
      <button type="button" id="speedBtn" title="Швидкість відтворення" aria-label="Швидкість відтворення">1×</button>
      <button type="button" id="playDialogBtn" title="Програти діалог цілком" aria-label="Програти діалог">▶ Діалог</button>
      <button type="button" id="themeBtn" title="Темна/світла тема" aria-label="Перемкнути тему">🌙</button>
      <button type="button" class="done-btn" id="doneBtn"></button>
    </div>
  </div>
  <div id="audioStatus" class="audio-status" role="status" aria-live="polite"></div>
  <article class="card" id="lessonBody"></article>
  <div class="pager" id="pager">
    <button type="button" id="prevBtn">← Попередня</button>
    <button type="button" id="nextBtn">Наступна →</button>
  </div>
</main>
<script>
const LESSONS = {data_json};
const GLOSSARY = {glossary_json};
const REFERENCE_HTML = {reference_json};
let activeLevel = 'ALL', query = '', currentIdx = 0;
let glossaryMode = false, grammarMode = false;
let doneSet = new Set();
try {{
  const saved = JSON.parse(localStorage.getItem('sk_done') || '[]');
  if (Array.isArray(saved)) doneSet = new Set(saved.filter(x => typeof x === 'string'));
}} catch {{ /* Ignore invalid or unavailable local progress storage. */ }}
const player = new Audio();
let activeBtn = null;
let dialogQueue = [], dialogIndex = 0;
const speeds = [0.75, 1, 1.25];
let speedIdx = 1;
try {{
  const savedSpeed = localStorage.getItem('sk_speed');
  const parsedSpeed = parseFloat(savedSpeed);
  if (speeds.includes(parsedSpeed)) speedIdx = speeds.indexOf(parsedSpeed);
}} catch {{ /* Ignore storage errors. */ }}
player.playbackRate = speeds[speedIdx];

function showStatus(msg) {{
  const el = document.getElementById('audioStatus');
  if (!el) return;
  el.textContent = msg || '';
}}
function stopBtn() {{
  if (activeBtn) {{
    activeBtn.classList.remove('playing');
    activeBtn.textContent = '▶';
    activeBtn = null;
  }}
}}
player.addEventListener('error', () => {{
  showStatus('Не вдалося відтворити аудіо. Перевір джерело файлу.');
  dialogQueue = [];
  stopBtn();
}});
player.addEventListener('ended', () => {{
  stopBtn();
  if (dialogQueue.length) {{
    dialogIndex += 1;
    if (dialogIndex < dialogQueue.length) {{
      playButton(dialogQueue[dialogIndex]);
    }} else {{
      dialogQueue = [];
    }}
  }}
}});
function playButton(b) {{
  stopBtn();
  activeBtn = b;
  b.classList.add('playing');
  b.textContent = '■';
  player.src = b.dataset.src;
  player.playbackRate = speeds[speedIdx];
  player.play().catch(() => {{
    showStatus('Не вдалося відтворити аудіо: ' + (b.title || b.dataset.src));
    dialogQueue = [];
    stopBtn();
  }});
}}
document.addEventListener('click', (e) => {{
  const b = e.target.closest('.play-btn');
  if (!b) return;
  if (activeBtn === b && !player.paused) {{ player.pause(); dialogQueue = []; stopBtn(); return; }}
  dialogQueue = [];
  playButton(b);
}});
document.getElementById('speedBtn').addEventListener('click', () => {{
  speedIdx = (speedIdx + 1) % speeds.length;
  player.playbackRate = speeds[speedIdx];
  document.getElementById('speedBtn').textContent = speeds[speedIdx] + '×';
  try {{ localStorage.setItem('sk_speed', String(speeds[speedIdx])); }} catch (err) {{}}
}});
document.getElementById('playDialogBtn').addEventListener('click', () => {{
  const inline = Array.from(document.querySelectorAll('#lessonBody .dialog-line .play-btn'));
  const board = Array.from(document.querySelectorAll('#lessonBody .board-dialog .play-btn'));
  // Аудіо-дошка містить увесь записаний діалог; inline — лише репліки, що збіглися з текстом.
  const buttons = inline.length >= board.length ? inline : board;
  if (!buttons.length) {{ showStatus('У цій лекції немає запису діалогу.'); return; }}
  dialogQueue = buttons;
  dialogIndex = 0;
  playButton(buttons[0]);
}});

function renderTabs() {{
  const lvls = ['ALL', 'A0', 'A1', 'A2', 'B1', 'B2'];
  const tabs = document.getElementById('lvlTabs');
  tabs.replaceChildren();
  for (const level of lvls) {{
    const button = document.createElement('button');
    button.type = 'button';
    button.className = level === activeLevel ? 'active' : '';
    button.textContent = level === 'ALL' ? 'Усі' : level;
    button.setAttribute('aria-label', 'Фільтр рівня ' + level);
    button.addEventListener('click', () => {{ activeLevel = level; renderTabs(); renderNav(); }});
    tabs.append(button);
  }}
}}

function renderNav() {{
  const nav = document.getElementById('navList');
  const savedScroll = nav.scrollTop;
  const q = query.trim().toLowerCase();
  const filtered = LESSONS.filter(x => (activeLevel==='ALL' || x.level===activeLevel) && (!q || x.title.toLowerCase().includes(q) || x.id.includes(q) || (x.searchText || '').includes(q)));
  nav.replaceChildren();
  filtered.forEach(x => {{
    const idx = LESSONS.indexOf(x);
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'nav-item' + (!glossaryMode && !grammarMode && idx === currentIdx ? ' active' : '');
    button.setAttribute('aria-label', 'Відкрити лекцію ' + x.id);
    const id = document.createElement('span');
    id.className = 'lid';
    id.textContent = x.id;
    const title = document.createElement('span');
    title.textContent = x.title.replace(/^\\d+\\s*/, '');
    button.append(id, title);
    if (doneSet.has(x.id)) {{
      const done = document.createElement('span');
      done.className = 'done';
      done.textContent = '✓';
      button.append(done);
    }}
    button.addEventListener('click', () => openLesson(idx));
    nav.append(button);
  }});
  nav.scrollTop = savedScroll;
  document.getElementById('progressText').textContent = 'Прогрес: ' + doneSet.size + ' / ' + LESSONS.length;
}}

function updateDoneButton() {{
  const L = LESSONS[currentIdx];
  const db = document.getElementById('doneBtn');
  const isDone = doneSet.has(L.id);
  db.className = 'done-btn' + (isDone ? ' checked' : '');
  db.textContent = isDone ? '✓ Пройдено' : 'Позначити пройденою';
}}
function showLessonMode() {{
  glossaryMode = false;
  grammarMode = false;
  document.getElementById('pager').style.display = 'flex';
  document.getElementById('playDialogBtn').style.display = '';
}}
window.openLesson = (idx) => {{
  showLessonMode();
  currentIdx = Math.max(0, Math.min(LESSONS.length - 1, idx));
  const L = LESSONS[currentIdx];
  location.hash = L.id;
  document.getElementById('lessonTitle').textContent = L.title;
  document.getElementById('lessonBody').innerHTML = L.html;
  showStatus('');
  updateDoneButton();
  document.getElementById('prevBtn').disabled = currentIdx === 0;
  document.getElementById('nextBtn').disabled = currentIdx === LESSONS.length - 1;
  document.body.classList.remove('nav-open');
  renderNav();
  window.scrollTo(0, 0);
}};
function openGlossary() {{
  glossaryMode = true; grammarMode = false;
  location.hash = 'glossary';
  showStatus('');
  document.getElementById('pager').style.display = 'none';
  document.getElementById('playDialogBtn').style.display = 'none';
  document.getElementById('lessonTitle').textContent = 'Словник-глосарій (' + GLOSSARY.length + ')';
  const body = document.getElementById('lessonBody');
  body.replaceChildren();
  const tools = document.createElement('div');
  tools.className = 'glossary-tools';
  const inp = document.createElement('input');
  inp.type = 'search'; inp.id = 'glossarySearch'; inp.placeholder = 'Пошук SK / UA / IPA...'; inp.setAttribute('aria-label', 'Пошук у глосарії');
  const sel = document.createElement('select'); sel.id = 'glossaryLevel'; sel.setAttribute('aria-label', 'Рівень глосарію');
  for (const lv of ['ALL','A0','A1','A2','B1','B2']) {{
    const o = document.createElement('option'); o.value = lv; o.textContent = lv === 'ALL' ? 'Усі рівні' : lv; sel.append(o);
  }}
  tools.append(inp, sel);
  const wrap = document.createElement('div');
  wrap.id = 'glossaryTable';
  body.append(tools, wrap);
  const draw = () => {{
    const q = inp.value.trim().toLowerCase();
    const lv = sel.value;
    const rows = GLOSSARY.filter(x => (lv === 'ALL' || x.level === lv) && (!q || (x.sk + ' ' + x.ua + ' ' + x.ipa + ' ' + x.tr + ' ' + x.lid).toLowerCase().includes(q)));
    wrap.replaceChildren();
    const tbl = document.createElement('table');
    const thead = document.createElement('thead');
    const hr = document.createElement('tr');
    for (const h of ['Аудіо','SK','UA','IPA','Транскрипція','Урок']) {{
      const th = document.createElement('th'); th.textContent = h; hr.append(th);
    }}
    thead.append(hr); tbl.append(thead);
    const tb = document.createElement('tbody');
    for (const r of rows) {{
      const tr = document.createElement('tr');
      const tdA = document.createElement('td');
      if (r.audio) {{
        const b = document.createElement('button');
        b.type = 'button'; b.className = 'play-btn'; b.textContent = '▶'; b.dataset.src = r.audio;
        b.title = r.sk; b.setAttribute('aria-label', 'Прослухати: ' + r.sk);
        tdA.append(b);
      }} else {{ tdA.textContent = '—'; }}
      tr.append(tdA);
      for (const val of [r.sk, r.ua, r.ipa, r.tr, r.lid]) {{
        const td = document.createElement('td'); td.textContent = val; tr.append(td);
      }}
      tb.append(tr);
    }}
    tbl.append(tb);
    wrap.append(tbl);
    const note = document.createElement('p');
    note.textContent = 'Показано: ' + rows.length + ' із ' + GLOSSARY.length;
    note.style.fontSize = '12px';
    wrap.append(note);
  }};
  inp.addEventListener('input', draw);
  sel.addEventListener('change', draw);
  draw();
  document.body.classList.remove('nav-open');
  renderNav();
  window.scrollTo(0, 0);
}}
function openGrammar() {{
  if (!REFERENCE_HTML) return;
  glossaryMode = false; grammarMode = true;
  location.hash = 'grammar';
  showStatus('');
  document.getElementById('pager').style.display = 'none';
  document.getElementById('playDialogBtn').style.display = 'none';
  document.getElementById('lessonTitle').textContent = 'Граматичний довідник';
  const body = document.getElementById('lessonBody');
  body.innerHTML = '<div class="ref-nav"><button type="button" id="refGlossaryBtn">📚 До глосарію</button></div>' + REFERENCE_HTML;
  const gb = document.getElementById('refGlossaryBtn');
  if (gb) gb.addEventListener('click', openGlossary);
  document.body.classList.remove('nav-open');
  renderNav();
  window.scrollTo(0, 0);
}}

document.getElementById('doneBtn').onclick = () => {{
  if (glossaryMode || grammarMode) return;
  const id = LESSONS[currentIdx].id;
  if (doneSet.has(id)) doneSet.delete(id); else doneSet.add(id);
  try {{ localStorage.setItem('sk_done', JSON.stringify([...doneSet])); }} catch (err) {{ /* Storage may be disabled or full. */ }}
  updateDoneButton();
  renderNav();
}};
document.getElementById('prevBtn').onclick = () => openLesson(currentIdx - 1);
document.getElementById('nextBtn').onclick = () => openLesson(currentIdx + 1);
document.getElementById('search').oninput = (e) => {{ query = e.target.value; renderNav(); }};
document.getElementById('glossaryBtn').onclick = openGlossary;
document.getElementById('grammarBtn').onclick = openGrammar;
if (!REFERENCE_HTML) document.getElementById('grammarBtn').style.display = 'none';

document.getElementById('exportBtn').onclick = () => {{
  const blob = new Blob([JSON.stringify({{ done: [...doneSet] }}, null, 2)], {{ type: 'application/json' }});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'slovencina-progress.json';
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}};
document.getElementById('importBtn').onclick = () => document.getElementById('importFile').click();
document.getElementById('importFile').addEventListener('change', (e) => {{
  const file = e.target.files && e.target.files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {{
    try {{
      const data = JSON.parse(String(reader.result));
      const arr = Array.isArray(data) ? data : (data && Array.isArray(data.done) ? data.done : null);
      if (!arr) throw new Error('bad progress file');
      doneSet = new Set(arr.filter(x => typeof x === 'string' && LESSONS.some(l => l.id === x)));
      try {{ localStorage.setItem('sk_done', JSON.stringify([...doneSet])); }} catch (err) {{}}
      renderNav(); updateDoneButton(); showStatus('Прогрес імпортовано: ' + doneSet.size + ' лекцій.');
    }} catch (err) {{
      showStatus('Не вдалося імпортувати файл прогресу.');
    }}
  }};
  reader.readAsText(file);
  e.target.value = '';
}});

const mobileBtn = document.getElementById('mobileMenuBtn');
const backdrop = document.getElementById('backdrop');
mobileBtn.addEventListener('click', () => document.body.classList.toggle('nav-open'));
backdrop.addEventListener('click', () => document.body.classList.remove('nav-open'));

function applyTheme(dark) {{
  document.body.classList.toggle('dark', dark);
  document.getElementById('themeBtn').textContent = dark ? '☀️' : '🌙';
}}
let darkTheme = false;
try {{ darkTheme = localStorage.getItem('sk_theme') === 'dark'; }} catch (err) {{}}
applyTheme(darkTheme);
document.getElementById('themeBtn').addEventListener('click', () => {{
  darkTheme = !darkTheme;
  applyTheme(darkTheme);
  try {{ localStorage.setItem('sk_theme', darkTheme ? 'dark' : 'light'); }} catch (err) {{}}
}});

const normAnswer = (v) => v.normalize('NFC').toLowerCase().replace(/[.,!?…;]/g, ' ').replace(/\\s+/g, ' ').trim();
document.addEventListener('submit', (e) => {{
  const form = e.target.closest('.quiz');
  if (!form) return;
  e.preventDefault();
  const items = Array.from(form.querySelectorAll('fieldset'));
  let score = 0;
  for (const item of items) {{
    const accept = JSON.parse(item.dataset.accept);
    const field = item.querySelector('input[type=radio]:checked') || item.querySelector('input[type=text]');
    const ok = !!field && accept.map(normAnswer).includes(normAnswer(field.value));
    if (ok) score += 1;
    item.className = ok ? 'right' : 'wrong';
    item.querySelector('.verdict').textContent = ok ? '✓ Правильно' : '✗ Правильна відповідь: ' + accept[0];
  }}
  const out = form.querySelector('.quiz-score');
  const band = JSON.parse(out.dataset.bands).find(b => score >= b[0]);
  out.textContent = 'Результат: ' + score + ' / ' + items.length + (band ? ' — ' + band[1] : '');
}});
document.addEventListener('reset', (e) => {{
  const form = e.target.closest('.quiz');
  if (!form) return;
  for (const item of form.querySelectorAll('fieldset')) {{
    item.className = '';
    item.querySelector('.verdict').textContent = '';
  }}
  form.querySelector('.quiz-score').textContent = '';
}});

window.addEventListener('hashchange', () => {{
  const id = location.hash.replace('#', '');
  if (id === 'glossary') {{ if (!glossaryMode) openGlossary(); return; }}
  if (id === 'grammar') {{ if (!grammarMode) openGrammar(); return; }}
  const i = LESSONS.findIndex(x => x.id === id);
  if (i >= 0 && (i !== currentIdx || glossaryMode || grammarMode)) openLesson(i);
}});
document.addEventListener('keydown', (e) => {{
  if (e.altKey || e.ctrlKey || e.metaKey) return;
  const tag = (e.target && e.target.tagName) || '';
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || e.target.isContentEditable) return;
  if (e.key === 'Escape') {{ document.body.classList.remove('nav-open'); return; }}
  if (glossaryMode || grammarMode) return;
  if (e.key === 'ArrowLeft' && currentIdx > 0) openLesson(currentIdx - 1);
  if (e.key === 'ArrowRight' && currentIdx < LESSONS.length - 1) openLesson(currentIdx + 1);
}});

const hashId = location.hash.replace('#', '');
renderTabs();
if (hashId === 'glossary') {{ openGlossary(); }}
else if (hashId === 'grammar' && REFERENCE_HTML) {{ openGrammar(); }}
else {{
  const startIdx = Math.max(0, LESSONS.findIndex(x => x.id === hashId));
  openLesson(startIdx);
}}
</script>
</body>
</html>
"""
    (OUT / "index.html").write_text(template, encoding="utf-8")
    print(f"WEB OK: {OUT / 'index.html'} (lessons={len(lessons)}, glossary={len(glossary)}, bundle={bundle})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", action="store_true", help="скопіювати фото та MP3 у build/web/assets")
    a = ap.parse_args()
    build_web(a.bundle)
    return 0


if __name__ == "__main__":
    sys.exit(main())
