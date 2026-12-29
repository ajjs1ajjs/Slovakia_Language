from __future__ import annotations

import tempfile
import unittest
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_web


class BuildWebTests(unittest.TestCase):
    def test_audio_index_rejects_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            index = Path(tmp) / "index.json"
            index.write_text(
                '{"slow":[{"file":"../../outside.mp3","text":"hello"}],"normal":[]}',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "некоректне ім'я аудіофайлу"):
                build_web.load_audio_index(index, "001")

    def test_audio_index_requires_existing_audio_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            index = Path(tmp) / "index.json"
            index.write_text(
                '{"slow":[{"file":"slow-01.mp3","text":"hello"}],"normal":[]}',
                encoding="utf-8",
            )
            with patch.object(build_web, "ROOT", Path(tmp)):
                with self.assertRaisesRegex(ValueError, "немає аудіофайлу"):
                    build_web.load_audio_index(index, "001")

    def test_attribution_rejects_non_http_url_schemes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            foto = Path(tmp) / "assets" / "foto"
            foto.mkdir(parents=True)
            (foto / "SOURCES_test.md").write_text(
                "| file | title | URL | license |\n"
                "|---|---|---|---|\n"
                "| bad.jpg | Bad | javascript:alert(1) | CC0 |\n",
                encoding="utf-8",
            )
            with patch.object(build_web, "ROOT", Path(tmp)):
                self.assertEqual(build_web.load_sources(), {})

    def test_image_title_is_escaped_for_single_quoted_attribute(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lesson = Path(tmp) / "001-test.md"
            lesson.write_text(
                "# Title' onerror='alert(1)\n\nassets/foto/test.jpg Caption\n",
                encoding="utf-8",
            )
            result = build_web.render_lesson_html("001", lesson, "assets", {})
            self.assertIn("alt='Title&#x27; onerror=&#x27;alert(1)'", result["html"])
            self.assertNotIn("alt='Title' onerror=", result["html"])

    def test_navigation_uses_text_nodes_for_lesson_titles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(build_web, "OUT", Path(tmp)):
                build_web.build_web(bundle=False)
            generated = (Path(tmp) / "index.html").read_text(encoding="utf-8")
            self.assertIn("title.textContent = x.title.replace", generated)
            self.assertNotIn("${x.title.replace", generated)
            self.assertIn("tabs.replaceChildren()", generated)

    def test_dialog_audio_is_matched_to_its_text_line(self) -> None:
        lines = [
            "### 4. ROZHOVOR",
            "— Ahoj, ako sa voláš?",
            "— Volám sa Peter.",
            "— Dovidenia.",
        ]
        entries = [
            {"text": "Volám sa Peter.", "file": "dialog-01.mp3"},
            {"text": "Ahoj, ako sa voláš?", "file": "dialog-02.mp3"},
            {"text": "Dovidenia.", "file": "dialog-03.mp3"},
        ]
        self.assertEqual(
            build_web.map_dialog_audio(lines, entries),
            {
                1: ["dialog-02.mp3"],
                2: ["dialog-01.mp3"],
                3: ["dialog-03.mp3"],
            },
        )


if __name__ == "__main__":
    unittest.main()
