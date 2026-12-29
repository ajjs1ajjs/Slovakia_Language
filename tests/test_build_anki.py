from __future__ import annotations

import tempfile
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_anki
import verify_anki


class BuildAnkiTests(unittest.TestCase):
    def test_stable_id_is_deterministic_and_salted(self) -> None:
        a = build_anki.stable_id("001|ahoj|привіт", "note")
        self.assertEqual(a, build_anki.stable_id("001|ahoj|привіт", "note"))
        self.assertNotEqual(a, build_anki.stable_id("001|ahoj|привіт", "card"))
        self.assertNotEqual(a, build_anki.stable_id("002|ahoj|привіт", "note"))
        self.assertGreater(a, 0)

    def test_parse_vocab_has_all_course_cards(self) -> None:
        cards = build_anki.parse_vocab()
        self.assertEqual(len(cards), 1340)
        self.assertEqual({c["level"] for c in cards}, {"A0", "A1", "A2", "B1", "B2"})
        for card in cards:
            self.assertTrue(card["sk"] and card["ua"])
            if card["lid"] == "120":
                self.assertIsNone(card["audio_path"])
            else:
                self.assertIsNotNone(card["audio_path"], card["lid"] + " " + card["sk"])

    def test_build_apkg_produces_valid_two_direction_deck(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            audio = root / "slow-01.mp3"
            audio.write_bytes(b"fake-audio")
            cards = [{
                "lid": "001", "level": "A0", "title": "001 Test",
                "sk": "ahoj", "ua": "привіт", "ipa": "[ˈaɦɔj]", "tr": "А-гой",
                "audio_path": audio,
            }]
            out = root / "deck.apkg"
            build_anki.build_apkg(cards, out)
            notes, n_cards, media, subdecks = verify_anki.verify(out)
            self.assertEqual((notes, n_cards, media, subdecks), (1, 2, 1, 5))


if __name__ == "__main__":
    unittest.main()
