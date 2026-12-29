from __future__ import annotations

import asyncio
import json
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

    def test_parse_script_handles_pauses_remarks_and_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "001.txt"
            script.write_text(
                "LEKCIA 001 — test\n"
                "[SLOW]\n"
                "Dobrý deň. [пауза] Dobrý deň.\n"
                "— Ahoj! (ремарка)\n"
                "[NORMAL]\n"
                "— Dobrý deň!\n"
                "[пауза]\n"
                "— Ako sa máte?\n"
                "Голос: жіночий\n",
                encoding="utf-8",
            )
            slow, normal = generate_audio.parse_script(script)
            self.assertEqual(slow, ["Dobrý deň.", "Ahoj! (ремарка)"])
            self.assertEqual(normal, ["Dobrý deň!", "Ako sa máte?"])

    def test_slow_only_preserves_dialogs_and_removes_stale_slow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / "scripts"
            audio = root / "audio"
            scripts.mkdir()
            adir = audio / "001"
            adir.mkdir(parents=True)
            (scripts / "001.txt").write_text(
                "[SLOW]\nnové slovo\ndruhé slovo\n[NORMAL]\n— Dobrý deň!\n",
                encoding="utf-8",
            )
            (adir / "index.json").write_text(
                json.dumps({
                    "slow": [{"text": "staré slovo", "file": "slow-01.mp3"}],
                    "normal": [{"text": "— Dobrý deň!", "file": "dialog-01.mp3", "voice": "sk-SK-LukasNeural"}],
                }),
                encoding="utf-8",
            )
            (adir / "slow-01.mp3").write_bytes(b"old-slow")
            (adir / "slow-99.mp3").write_bytes(b"stale")
            (adir / "dialog-01.mp3").write_bytes(b"dialog")

            async def fake_synth(text, voice, rate, out, sem=None):
                out.write_bytes(text.encode("utf-8"))

            with patch.object(generate_audio, "SCRIPTS", scripts), patch.object(
                generate_audio, "AUDIO", audio
            ), patch.object(generate_audio, "synth", fake_synth):
                asyncio.run(generate_audio.build_lesson("001", slow_only=True))

            index = json.loads((adir / "index.json").read_text(encoding="utf-8"))
            self.assertEqual([e["text"] for e in index["slow"]], ["nové slovo", "druhé slovo"])
            self.assertEqual(index["normal"], [{
                "text": "— Dobrý deň!",
                "file": "dialog-01.mp3",
                "voice": "sk-SK-LukasNeural",
            }])
            self.assertEqual((adir / "dialog-01.mp3").read_bytes(), b"dialog")
            self.assertFalse((adir / "slow-99.mp3").exists())


if __name__ == "__main__":
    unittest.main()
