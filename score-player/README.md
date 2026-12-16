# Score Player

Turns a PDF (or a scan or photo) of printed sheet music into sound. A small local
server reads the notes with optical music recognition (OMR), converts them to
MIDI, and the web page shows the score and plays it with a sampled piano.

```
PDF ──► Audiveris (OMR) ──► MusicXML ──► music21 ──► MIDI ──► browser piano
```

Everything runs on your Mac. Nothing is uploaded anywhere. The page only loads
its playback and score-drawing libraries and the piano samples from public CDNs.

## Setup (once)

1. **Install Audiveris**, the free note-reading engine. Download the macOS `.dmg` from
   https://github.com/Audiveris/audiveris/releases: `…-macosx-arm64.dmg` for
   Apple Silicon or `…-macosx-x86_64.dmg` for Intel. Drag it to Applications.
   It brings its own Java, so you don't need anything else.
   If macOS blocks it the first time, right-click Audiveris.app → **Open** once.
2. **Python 3** must be installed (`python3 --version` in Terminal). If it's missing,
   get it from https://www.python.org/downloads/macos/.

## Run

Double-click **`start.command`**. The first time, it creates a `.venv` folder here and
installs `music21` (needs internet once). Then it opens http://localhost:8765.

If double-clicking is blocked, run it from Terminal instead:

```
cd path/to/score-player
chmod +x start.command
./start.command
```

Stop the server with **Ctrl+C** in that Terminal window.

## Using it

- Drop a **PDF**, **PNG/JPG/TIFF** scan, or a **MusicXML** (`.mxl`, `.musicxml`) file
  on the page. MusicXML skips recognition, so it's useful for checking or editing in
  MuseScore and playing back.
- **Pages:** limit recognition to some pages, for example `1 3-4`. Long PDFs take about 20–60 s per page.
- **Play repeats:** unfold repeat signs and D.C./D.S. If this is off and the score is a
  single file, a cursor follows along in the score.
- **Tempo** changes speed without changing pitch. Click a part name to mute it.
- **Space** plays or pauses. You can download the result as **MIDI** or **MusicXML**.

## Accuracy

OMR is good on clean, printed, engraved scores, ideally 300 dpi or better. It struggles
with handwriting, photos taken at an angle, very dense piano writing, and jazz lead
sheets with chord symbols (chord symbols aren't played). For a perfect result, download
the MusicXML, fix the wrong notes in MuseScore, then drop the corrected file back in.

## Options

- Different Audiveris location: `AUDIVERIS=/path/to/Audiveris ./start.command`
- Different port: `SCORE_PLAYER_PORT=9000 ./start.command`
- Fallback engine **oemer**, a deep-learning OMR (slower, often less accurate):
  `.venv/bin/pip install oemer pymupdf`. Choose it under *Engine*, or it's used
  automatically when Audiveris isn't installed.
