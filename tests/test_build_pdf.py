from __future__ import annotations

import sys
import unittest
from pathlib import Path

from reportlab.platypus import Paragraph

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_pdf


class BuildPdfTests(unittest.TestCase):
    def test_numbered_exercises_remain_numbered_body_text(self) -> None:
        build_pdf.register_fonts()
        story, _ = build_pdf.build_story(
            [
                "### 6. CVIČENIA",
                "1. Prečítaj si zadanie dvakrát.",
                "2. Ak nevieš, preskoč a vráť sa na konci.",
            ],
            500,
        )

        headings = [item for item in story if isinstance(item, Paragraph) and item.style.name == "h2"]
        numbered = [item for item in story if isinstance(item, Paragraph) and item.style.name == "bullet"]
        self.assertEqual(len(headings), 1)
        self.assertEqual(len(numbered), 2)
        self.assertIn("<b>1.</b>", numbered[0].text)
        self.assertIn("<b>2.</b>", numbered[1].text)


if __name__ == "__main__":
    unittest.main()
