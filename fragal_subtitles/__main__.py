"""Command line interface for converting timed transcript JSON to SRT."""
import argparse
import json
from math import isfinite
from pathlib import Path

from .core import render_srt, segment_phrase


def cues_from_transcript(data, max_words, max_duration):
    segments = data.get("segments") if isinstance(data, dict) else None
    if not isinstance(segments, list):
        raise ValueError("expected a JSON object containing a segments array")
    cues = []
    last_start, last_end = -1.0, -1.0
    for index, segment in enumerate(segments, 1):
        items = segment.get("words") if isinstance(segment, dict) else None
        if not isinstance(items, list):
            raise ValueError(f"segment {index} has no words array; enable word timestamps")
        words = []
        for item in items:
            if not isinstance(item, dict):
                raise ValueError(f"invalid word in segment {index}")
            text = item.get("word", item.get("text"))
            start, end = item.get("start"), item.get("end")
            if not isinstance(text, str) or len(text.split()) != 1 or any(
                ord(character) < 32 or character in "\u007f\u0085\u2028\u2029"
                for character in text
            ):
                raise ValueError(f"expected one plain-text word in segment {index}")
            if (type(start) not in (int, float) or type(end) not in (int, float)
                    or not (0 <= start < end <= 1e9)
                    or start < last_start or end < last_end):
                raise ValueError(f"invalid or unordered word timestamps in segment {index}")
            words.append({"text": text, "start": start, "end": end})
            last_start, last_end = start, end
        cues.extend(segment_phrase(words, max_words=max_words, max_duration=max_duration,
                                   mode="strict"))
    if not cues:
        raise ValueError("no timestamped words found")
    return cues


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcript", type=Path, help="JSON with per-word timestamps")
    parser.add_argument("output", type=Path, help="new SRT file (will not overwrite)")
    parser.add_argument("--max-words", type=int, choices=range(1, 13), default=5,
                        metavar="1–12")
    parser.add_argument("--max-duration", type=float, default=3.2, metavar="SECONDS")
    args = parser.parse_args(argv)
    if not isfinite(args.max_duration) or args.max_duration <= 0:
        parser.error("--max-duration must be finite and positive")
    try:
        data = json.loads(args.transcript.read_text(encoding="utf-8-sig"))
        result = render_srt(cues_from_transcript(data, args.max_words, args.max_duration))
        with args.output.open("x", encoding="utf-8", newline="\n") as output:
            output.write(result)
    except (ValueError, OSError) as error:
        parser.exit(1, f"fragal-subtitles: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
