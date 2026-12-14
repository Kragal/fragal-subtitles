# Fragal Subtitles

A small, offline Python tool that turns **already timestamped words** into readable SRT captions. It comes from Fragal, a Windows video editor built for creators who want to edit and caption their videos locally.

This early release includes the caption grouping and SRT export code, not the Fragal editor. It does not transcribe audio, download models, or send files to a server.

## Try it

With Python 3.10 or newer, run from the repository root. No packages to install:

```sh
python -m fragal_subtitles examples/transcript.json ejemplo.srt --max-words 2
```

Open `ejemplo.srt` in your editor. The command refuses to replace an existing file. To run the tests:

```sh
python -m unittest discover -s tests -v
```

## Input

Pass a JSON object with a `segments` array. Each segment needs `words`; each word needs `word` (or `text`), `start`, and `end`. Times are in seconds. Whisper-style JSON with word timestamps works directly. A transcript with only segment-level timestamps is not enough.

```json
{
  "segments": [
    {"words": [
      {"word": "Hola", "start": 0.0, "end": 0.3},
      {"word": "mundo.", "start": 0.35, "end": 0.85}
    ]}
  ]
}
```

Grouping respects pauses, punctuation, and a strict word limit. It uses Spanish word-boundary heuristics; the exporter preserves accents and writes UTF-8. The duration limit is a grouping limit: a single long word is kept intact rather than shortened.

## En español

Divide una transcripción con tiempos por palabra en bloques para subtítulos. Puedes indicar un máximo de palabras por bloque. El archivo SRT se genera en tu equipo y lo puedes importar en Fragal u otro editor. Si solo tienes el audio, primero debes transcribirlo con una herramienta que incluya tiempos por palabra.

Licensed under MIT. This standalone release does not include Fragal project files, media, or third-party binaries.
