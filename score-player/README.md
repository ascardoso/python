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

- Drop a **PDF**, **PNG/JPG/TIFF** scan, a **MusicXML** (`.mxl`, `.musicxml`) or a **MIDI** (`.mid`) file
  on the page. MusicXML skips recognition, so it's useful for checking or editing in
  MuseScore and playing back.
- **Pages:** limit recognition to some pages, for example `1 3-4`. Long PDFs take about 20–60 s per page.
- **Play repeats:** unfold repeat signs and D.C./D.S. If this is off and the score is a
  single file, a cursor follows along in the score.
- **Tempo** changes speed without changing pitch. Click a part name to mute it.
- **Space** plays or pauses. You can download the result as **MIDI** or **MusicXML**.

## MIDI files

You can also drop in a **.mid** file. It plays exactly as recorded, with the original
timing, velocities and tempo, and music21 writes it out as notation so you get the
score, the bar counter and the keyboard. Notation made from MIDI is approximate:
note spellings (F♯ vs G♭) and rhythms that aren't on the beat may look odd, but
that doesn't change what you hear. MIDI files have no repeat signs.

## Recent scores

Every score you read is saved automatically in the `library` folder inside
`score-player`. Click a score in **Recent scores** to reopen it instantly, with no
recognition needed. Each saved score is a folder that holds:

- `score.musicxml`: the recognised notes. You can open and fix this file in MuseScore.
- `original.pdf`: the file you dropped in.
- `audiveris-project.omr`: the Audiveris project. Open it in the Audiveris app to
  correct recognition mistakes on the scanned page itself.

If you drop the same PDF in again with the same Pages setting, the saved result is
used. Untick **Use saved result** to make Audiveris read it again.
✎ renames a score, 📁 shows its files in Finder, and ✕ removes it from the list.
Removed scores aren't deleted: they're moved to `library/.removed`.

## Repeats

With **Play repeats** on, repeat signs, 1st/2nd endings, D.C. and D.S. are unfolded.
Audiveris often misreads repeat signs, so the server repairs common mistakes:
an unclosed start-repeat, two start-repeats in a row, or a start-repeat on the wrong
side of a barline. If D.S./D.C./Coda or the endings still don't make sense, it skips
just those parts. The page says what happened under the score details.
If it says *no repeat signs were recognised*, Audiveris didn't see any.

## Accuracy

OMR is good on clean, printed, engraved scores, ideally 300 dpi or better. It struggles
with handwriting, photos taken at an angle, very dense piano writing, and jazz lead
sheets with chord symbols (chord symbols aren't played). For a perfect result, download
the MusicXML, fix the wrong notes in MuseScore, then drop the corrected file back in.

## Options

- Different Audiveris location: `AUDIVERIS=/path/to/Audiveris ./start.command`
- Different port: `SCORE_PLAYER_PORT=9000 ./start.command`
- Different library folder: `SCORE_PLAYER_LIBRARY=/path/to/folder ./start.command`
- Fallback engine **oemer**, a deep-learning OMR (slower, often less accurate):
  `.venv/bin/pip install oemer pymupdf`. Choose it under *Engine*, or it's used
  automatically when Audiveris isn't installed.
