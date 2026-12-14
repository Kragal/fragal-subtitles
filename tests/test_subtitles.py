import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from fragal_subtitles.__main__ import cues_from_transcript
from fragal_subtitles.core import render_srt, srt_timestamp


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "transcript.json"


class SubtitleTests(unittest.TestCase):
    def test_word_limit_and_text_preservation(self):
        data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        cues = cues_from_transcript(data, 2, 3.2)
        self.assertTrue(all(1 <= len(cue.words) <= 2 for cue in cues))
        self.assertEqual(" ".join(cue.text for cue in cues),
                         "Todo empieza aquí. ¡Vamos a editar!")
        self.assertEqual((cues[0].start, cues[-1].end), (0.1, 2.81))

    def test_millisecond_carry(self):
        self.assertEqual(srt_timestamp(59.9995), "00:01:00,000")

    def test_nonfinite_or_reversed_times_are_rejected(self):
        for start, end in [(0, float("inf")), (3, 2), (float("nan"), 1), (True, 2)]:
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                cues_from_transcript(
                    {"segments": [{"words": [{"word": "Hola", "start": start, "end": end}]}]},
                    2, 3.2,
                )

    def test_missing_word_timestamps_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "word timestamps"):
            cues_from_transcript({"segments": [{"text": "Hola mundo"}]}, 2, 3.2)

    def test_grouping_duration_and_srt_output(self):
        data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        cues = cues_from_transcript(data, 5, 0.48)
        self.assertTrue(all(len(c.words) == 1 or c.end - c.start <= 0.480001 for c in cues))
        text = render_srt(cues)
        self.assertTrue(text.startswith("1\n00:00:00,100 --> "))
        self.assertTrue(text.endswith("\n\n"))

    def test_cli_writes_example_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "test.srt"
            cmd = [sys.executable, "-m", "fragal_subtitles", str(EXAMPLE), str(output),
                   "--max-words", "2"]
            self.assertEqual(subprocess.run(cmd, cwd=ROOT, capture_output=True).returncode, 0)
            self.assertIn("aquí.", output.read_text(encoding="utf-8"))
            output.write_bytes(b"do not replace")
            self.assertNotEqual(subprocess.run(cmd, cwd=ROOT, capture_output=True).returncode, 0)
            self.assertEqual(output.read_bytes(), b"do not replace")
