from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
