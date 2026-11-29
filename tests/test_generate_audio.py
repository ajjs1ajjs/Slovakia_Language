from __future__ import annotations

import asyncio
import tempfile
import unittest
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import generate_audio


class GenerateAudioTests(unittest.TestCase):
    def test_lesson_id_rejects_path_traversal(self) -> None:
        with self.assertRaisesRegex(ValueError, "некоректний ID"):
            asyncio.run(generate_audio.build_lesson("../outside", only_plan=True))

    def test_plan_mode_does_not_write_audio_or_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / "scripts"
            audio = root / "audio"
            scripts.mkdir()
            (scripts / "001.txt").write_text(
                "[SLOW]\nDobrý deň.\n[NORMAL]\nAko sa máte?\n",
                encoding="utf-8",
            )
            with patch.object(generate_audio, "SCRIPTS", scripts), patch.object(
                generate_audio, "AUDIO", audio
            ):
                asyncio.run(generate_audio.build_lesson("001", only_plan=True))
            self.assertFalse(audio.exists())


if __name__ == "__main__":
    unittest.main()
