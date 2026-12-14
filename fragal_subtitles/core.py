"""Local subtitle segmentation and SRT export from Fragal."""

from copy import deepcopy
from dataclasses import asdict, dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite
import os
from pathlib import Path
import tempfile
import unicodedata
from uuid import uuid4


def rounded_time_units(seconds, units_per_second):
    value = Decimal(str(seconds)) * Decimal(units_per_second)
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


VALID_MODES = {"intelligent", "flexible", "strict"}


WEAK_ENDINGS = {
    "a", "ante", "bajo", "con", "contra", "de", "del", "desde",
    "durante", "en", "entre", "hacia", "hasta", "para", "por",
    "según", "sin", "sobre", "tras", "y", "e", "o", "u",
    "que", "si", "como", "cuando", "donde", "mi", "mis",
    "tu", "tus", "su", "sus", "el", "la", "los", "las",
    "un", "una", "unos", "unas", "me", "te", "se", "lo",
    "le", "les", "nos", "os", "he", "ha", "han", "hay",
    "es", "son", "fue", "era", "ser", "estar"
}


WEAK_BEGINNINGS = {
    "que", "y", "e", "o", "pero", "porque", "aunque",
    "como", "cuando", "donde", "si", "ni", "de", "del",
    "al", "con", "para", "por", "sin", "mi", "mis",
    "tu", "tus", "su", "sus", "el", "la", "los", "las",
    "un", "una", "unos", "unas", "me", "te", "se",
    "lo", "le", "les", "nos", "os"
}


CONNECTORS = {
    "y", "e", "o", "pero", "porque", "aunque", "entonces",
    "cuando", "mientras", "si", "que"
}


@dataclass
class SubtitleCue:
    start: float
    end: float
    text: str
    words: list
    protected: bool = False
    style: dict = field(default_factory=dict)
    id: str = field(default_factory=lambda: str(uuid4()))
    join_separator: str = " "
    webvtt_identifier: str = ""
    webvtt_settings: str = ""

    def to_dict(self):
        return asdict(self)


def _word_text(word):
    if isinstance(word, dict):
        return str(word.get("text", "")).strip()
    return str(getattr(word, "text", word)).strip()


def _word_start(word):
    if isinstance(word, dict):
        return float(word.get("start", 0))
    return float(getattr(word, "start", 0))


def _word_end(word):
    if isinstance(word, dict):
        return float(word.get("end", 0))
    return float(getattr(word, "end", 0))


def _normalize(text):
    return normalize_subtitle_token(text)


def normalize_subtitle_token(text):
    """Case-fold a token while ignoring punctuation only at its edges.

    Internal punctuation is meaningful for contractions and similar forms,
    so ``can't`` must not silently compare equal to ``cant``.
    """
    value = unicodedata.normalize(
        "NFC", str(text).casefold().replace("\u2019", "'").replace("\u02bc", "'")
    )
    start, end = 0, len(value)
    while start < end and unicodedata.category(value[start])[0] in "PS":
        start += 1
    while end > start and unicodedata.category(value[end - 1])[0] in "PS":
        end -= 1
    return value[start:end]


def normalize_caption_text(text):
    """Normalize newline encodings without discarding intentional blank lines."""
    return str(text).replace("\r\n", "\n").replace("\r", "\n").strip(" \t")


def _cut_penalty(words, cut):
    """Score a phrase boundary using grammar, punctuation, and speech pauses."""
    left = _normalize(_word_text(words[cut - 1]))
    right = _normalize(_word_text(words[cut]))

    penalty = 0

    if left in WEAK_ENDINGS:
        penalty += 12

    if right in WEAK_BEGINNINGS:
        penalty += 12

    if left in CONNECTORS:
        penalty += 5

    # Favorece los cortes después de puntuación.
    original_left = _word_text(words[cut - 1])
    if original_left.endswith((".", "?", "!", ",", ";", ":")):
        penalty -= 8

    # A short silence is useful evidence for a natural block boundary. Keep
    # this a preference rather than a hard split so punctuation/grammar and
    # the configured word/duration limits still determine the final layout.
    pause = _word_start(words[cut]) - _word_end(words[cut - 1])
    if pause >= .25:
        penalty -= min(8, 2 + round((pause - .25) * 8))

    return penalty


def _partition_phrase(words, max_words, max_duration, mode):
    """Busca cortes naturales dentro de una frase sin mezclar segmentos."""

    count = len(words)
    if count == 0:
        return []

    if mode not in VALID_MODES:
        mode = "intelligent"

    if mode == "strict":
        limit = max_words
    elif mode == "flexible":
        limit = min(12, max_words + 2)
    else:
        limit = min(12, max_words + 1)

    limit = max(1, limit)

    # Programación dinámica: menor puntuación total = mejor segmentación.
    costs = [float("inf")] * (count + 1)
    previous = [-1] * (count + 1)
    costs[0] = 0

    for end in range(1, count + 1):
        for start in range(max(0, end - limit), end):
            size = end - start

            duration = (
                _word_end(words[end - 1]) - _word_start(words[start])
            )

            if duration > max_duration and size > 1:
                continue

            # Bloques de una palabra reciben una penalización.
            score = costs[start]

            if size == 1:
                score += 7
            elif size == 2:
                score += 2
            elif size == 3:
                score += 0
            elif size == 4:
                score += 0
            else:
                score += (size - 4) * 0.7

            # Evitar bloques demasiado largos.
            if duration > max_duration:
                score += (duration - max_duration) * 4

            # Evaluar el corte anterior.
            if start > 0:
                score += _cut_penalty(words, start)

            costs[end] = min(costs[end], score)
            if costs[end] == score:
                previous[end] = start

    # Reconstruir los grupos.
    groups = []
    end = count

    while end > 0:
        start = previous[end]

        if start < 0:
            start = max(0, end - limit)

        groups.append(words[start:end])
        end = start

    groups.reverse()
    return groups


def segment_phrase(words, max_words=5, max_duration=3.2,
                   mode="intelligent"):
    """Divide las palabras de un segmento Whisper en bloques naturales."""

    valid_words = [
        word for word in words
        if _word_text(word)
    ]

    if not valid_words:
        return []

    groups = _partition_phrase(
        valid_words,
        max_words=max_words,
        max_duration=max_duration,
        mode=mode
    )

    cues = []

    for group in groups:
        text = " ".join(_word_text(word) for word in group)

        cues.append(
            SubtitleCue(
                start=_word_start(group[0]),
                end=_word_end(group[-1]),
                text=text,
                words=[
                    dict(deepcopy(word), **{
                        "text": _word_text(word),
                        "start": _word_start(word),
                        "end": _word_end(word)
                    }) if isinstance(word, dict) else {
                        "text": _word_text(word), "start": _word_start(word), "end": _word_end(word)
                    }
                    for word in group
                ]
            )
        )

    return cues


def segment_words(words, max_words=5, max_duration=3.2,
                  mode="intelligent"):
    """Compatibilidad para segmentar una lista de palabras."""

    return segment_phrase(
        words,
        max_words=max_words,
        max_duration=max_duration,
        mode=mode
    )


def srt_timestamp(seconds):
    seconds = float(seconds)
    if not isfinite(seconds) or seconds < 0:
        raise ValueError("El tiempo de subtítulo debe ser finito y no negativo.")
    milliseconds = rounded_time_units(seconds, 1000)

    hours = milliseconds // 3600000
    milliseconds %= 3600000

    minutes = milliseconds // 60000
    milliseconds %= 60000

    secs = milliseconds // 1000
    milliseconds %= 1000

    return f"{hours:02}:{minutes:02}:{secs:02},{milliseconds:03}"


def _ordered_export_cues(cues):
    cues = list(cues)
    for cue in cues:
        try:
            start, end = float(cue.start), float(cue.end)
        except (AttributeError, TypeError, ValueError) as error:
            raise ValueError("Un bloque tiene tiempos de exportación no válidos.") from error
        if (not isfinite(start) or not isfinite(end)
                or start < 0 or end <= start):
            raise ValueError("Un bloque tiene tiempos de exportación no válidos.")
        if rounded_time_units(start, 1000) >= rounded_time_units(end, 1000):
            raise ValueError(
                "La duración de un bloque es inferior a la resolución de 1 ms "
                "de SRT/WebVTT."
            )
    return sorted(cues, key=lambda cue: (float(cue.start), float(cue.end)))


def _write_text_atomically(path, text, encoding):
    destination = Path(path)
    temp_path = None
    try:
        descriptor, temp_path = tempfile.mkstemp(
            prefix=f".{destination.name}.", suffix=".tmp",
            dir=str(destination.parent),
        )
        with os.fdopen(descriptor, "w", encoding=encoding) as output:
            output.write(text)
        os.replace(temp_path, destination)
        temp_path = None
    finally:
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except FileNotFoundError:
                pass


def _plain_text_cue_payload(cue, number):
    """Return portable SRT/WebVTT cue text or reject unrepresentable blank lines."""
    text = getattr(cue, "text", None)
    if not isinstance(text, str):
        raise ValueError(f"El bloque {number} no contiene texto válido.")
    payload = (text.replace("\r\n", "\n").replace("\r", "\n")
               .replace("\u2028", "\n").replace("\u2029", "\n"))
    if not payload.strip():
        raise ValueError(f"El bloque {number} no contiene texto válido.")
    if any(not line.strip() for line in payload.split("\n")):
        raise ValueError(
            f"El bloque {number} contiene una línea vacía. SRT y WebVTT usan "
            "las líneas vacías para separar cues y no pueden conservarlas. "
            "Elimina esos renglones o exporta como ASS/video."
        )
    return payload


def render_srt(cues):
    lines = []

    ordered_cues = _ordered_export_cues(cues)
    for index, cue in enumerate(ordered_cues, start=1):
        content = _plain_text_cue_payload(cue, index)
        lines.extend([
            str(index),
            f"{srt_timestamp(cue.start)} --> {srt_timestamp(cue.end)}",
            content,
            ""
        ])

    return "\n".join(lines) + ("\n" if lines else "")


def export_srt(cues, path):
    _write_text_atomically(path, render_srt(cues), "utf-8")
