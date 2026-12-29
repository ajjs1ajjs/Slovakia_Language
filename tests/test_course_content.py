from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CourseContentTests(unittest.TestCase):
    def test_a1_test_does_not_reveal_answers_in_questions(self) -> None:
        text = (ROOT / "01_A1-Prezitie" / "120-Test-A1.md").read_text(encoding="utf-8")
        questions = text.split("**Kľúč / Správne odpovede:**", 1)[0]
        self.assertNotIn("správne «v banke»", questions)
        self.assertRegex(questions, r"14\. Koľko stojí syr\?.*\(kilo / kilo stojí / spolu\)")

    def test_a2_test_has_unambiguous_prompts_and_no_answer_hints(self) -> None:
        text = (ROOT / "02_A2-Kazdodenny-zivot" / "225-Test-A2.md").read_text(encoding="utf-8")
        questions = text.split("**Kľúč / Ключі", 1)[0]
        self.assertIn("3. Idem ___ bratom. a) do b) s c) k", questions)
        self.assertIn("11. On ___ kamaráta. (stretnúť)", questions)
        self.assertIn("12. Včera ___ tam. (ja, nebyť)", questions)
        self.assertNotIn("→ stretol", questions)
        self.assertNotIn("→ Nebola/bol", questions)

    def test_b2_reading_questions_include_the_choices_used_by_the_key(self) -> None:
        text = (ROOT / "04_B2-Sloboda" / "429-Mock-test-pisomny.md").read_text(encoding="utf-8")
        reading = text.split("**SK — Časť 1 Čítanie", 1)[1].split("**Časť 2 Gramatika", 1)[0]
        for question in range(1, 6):
            self.assertRegex(reading, rf"(?m)^{question}\. .+a\).+b\).+c\)")

    def test_interactive_quizzes_match_the_lesson_text(self) -> None:
        quizzes = sorted((ROOT / "assets" / "tests").glob("*.json"))
        self.assertEqual([p.stem for p in quizzes], ["120", "225", "330", "429"])
        for path in quizzes:
            lesson = next(ROOT.glob(f"0*_*/{path.stem}-*.md")).read_text(encoding="utf-8")
            questions = json.loads(path.read_text(encoding="utf-8"))["questions"]
            self.assertEqual([q["n"] for q in questions], list(range(1, len(questions) + 1)))
            for item in questions:
                with self.subTest(lesson=path.stem, question=item["n"]):
                    self.assertIn(item["q"].rstrip(" _"), lesson)
                    if "options" in item:
                        self.assertIn(item["answer"], item["options"])
                        for option in item["options"]:
                            self.assertIn(option, lesson)


if __name__ == "__main__":
    unittest.main()
