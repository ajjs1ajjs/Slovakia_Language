from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import check_course


class CheckCourseTests(unittest.TestCase):
    def test_audio_index_rejects_path_traversal_and_empty_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            index = Path(tmp) / "index.json"
            index.write_text(
                '{"slow":[{"file":"../outside.mp3","text":"hello"}],'
                '"normal":[{"file":"dialog-01.mp3","text":" "}]}',
                encoding="utf-8",
            )
            report = check_course.Report()
            parsed = check_course.read_audio_index(index, "test", report)
            self.assertIsNotNone(parsed)
            self.assertEqual(len(report.errors), 2)

    def test_vocab_row_validates_ipa_and_transcription(self) -> None:
        def check(cols: list[str]) -> list[str]:
            rep = check_course.Report()
            check_course.check_vocab_row("001", 10, cols, rep)
            return rep.errors

        self.assertTrue(any("кінцеве ť" in e for e in check([
            "súhlasiť", "погоджуватись", "[ˈsuːɦlaɟ]", "СУ-гла-сіць", "slow-01.mp3",
        ])))
        self.assertTrue(any("ch у «chlieb»" in e for e in check([
            "chlieb", "хліб", "[ˈɦli̯ep]", "ХЛІБ", "slow-01.mp3",
        ])))
        self.assertTrue(any("акут" in e for e in check([
            "dobrý", "добрий", "[ˈdobriː]", "ДО-бри́й", "slow-01.mp3",
        ])))
        self.assertTrue(any("кирилиця в IPA" in e for e in check([
            "dobrý", "добрий", "[добрий]", "ДО-брій", "slow-01.mp3",
        ])))
        self.assertTrue(any("незбалансовані дужки IPA" in e for e in check([
            "dobrý", "добрий", "[ˈdobriː", "ДО-брій", "slow-01.mp3",
        ])))
        self.assertEqual(check([
            "chlieb", "хліб", "[ˈxli̯ep]", "ХЛІБ", "slow-01.mp3",
        ]), [])
        self.assertEqual(check([
            "choď", "іди", "[ˈxɔɟ]", "ХОДЬ", "slow-01.mp3",
        ]), [])
        self.assertTrue(any("не позначено наголос" in e for e in check([
            "vlak", "поїзд", "[vlak]", "влак", "slow-01.mp3",
        ])))

    def test_vocab_audio_requires_unique_slow_file_per_row(self) -> None:
        report = check_course.Report()
        rows = [(10, "a", "slow-01.mp3"), (11, "b", "slow-01.mp3")]
        index = {"slow": [{"file": "slow-01.mp3", "text": "a"}], "normal": []}
        check_course.check_vocab_audio("001", rows, index, report)
        self.assertTrue(any("має бути 1 MP3 на рядок" in e for e in report.errors))
        self.assertTrue(any("спільний slow-01.mp3" in e for e in report.errors))

    def test_vocab_audio_rejects_dash_when_audio_exists(self) -> None:
        report = check_course.Report()
        rows = [(10, "a", "—")]
        index = {"slow": [{"file": "slow-01.mp3", "text": "a"}], "normal": []}
        check_course.check_vocab_audio("001", rows, index, report)
        self.assertTrue(any("очікується slow-NN.mp3" in e for e in report.errors))

    def test_photos_reject_truncated_attribution_and_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            foto = Path(tmp)
            (foto / "a.jpg").write_bytes(b"same")
            (foto / "b.jpg").write_bytes(b"same")
            (foto / "SOURCES_test.md").write_text(
                "| file | lesson | source URL | license |\n"
                "|---|---|---|---|\n"
                "| a.jpg | 001 | https://commons.wikimedia.org/wiki/File%3AA.jpg | CC BY-SA 4.0 (Author...) |\n"
                "| b.jpg | 002 | https://commons.wikimedia.org/wiki/File%3AB.jpg | CC BY 4.0 (Author) |\n",
                encoding="utf-8",
            )
            report = check_course.Report()
            with patch.object(check_course, "FOTO", foto):
                check_course.check_photos({}, report)
            self.assertTrue(any("обрізана атрибуція" in e for e in report.errors))
            self.assertTrue(any("однакові фото-дублікати" in e for e in report.errors))

            # без обрізаної атрибуції та дубліката — чисто
            (foto / "b.jpg").write_bytes(b"different")
            (foto / "SOURCES_test.md").write_text(
                "| file | lesson | source URL | license |\n"
                "|---|---|---|---|\n"
                "| a.jpg | 001 | https://commons.wikimedia.org/wiki/File%3AA.jpg | CC BY-SA 4.0 (Author) |\n"
                "| b.jpg | 002 | https://commons.wikimedia.org/wiki/File%3AB.jpg | CC BY 4.0 (Author) |\n",
                encoding="utf-8",
            )
            report = check_course.Report()
            with patch.object(check_course, "FOTO", foto):
                check_course.check_photos({}, report)
            self.assertEqual(report.errors, [])


if __name__ == "__main__":
    unittest.main()
