# Python scripts

Helpful Python scripts and small local apps for macOS, made with ChatGPT and Claude. They cover everyday utilities (files, bookmarks, Messages, outlines), audio and music analysis, reading books aloud, and experiments with EEG headsets.

Tested on macOS 26.6.2 with Python 3.13.14.

---

## Quick start

1. Clone or download the repo:
   ```sh
   git clone https://github.com/ascardoso/python.git
   cd python
   ```
2. Install the requirements for the script you want to use. Each folder that needs extra packages has its own `requirements.txt`:
   ```sh
   python3 -m pip install -r FileViewer/requirements.txt
   ```
   Using `python3 -m pip` makes sure the packages go to the same Python that runs the script.
3. Run the script:
   ```sh
   python3 Outliner/Outliner.py
   ```

**Running a script by name:** to run a script from any Terminal folder, put it in a folder that is on your `PATH` and make it executable with `chmod +x <script>`. Scripts that start with `#!/usr/bin/env python3` can then be run by typing their name.

---

## The scripts

Folders with their own README have more detail.

### Everyday utilities

| Script | What it does | Run |
|---|---|---|
| [FileViewer](FileViewer/) | A file browser built with PySide6. Pick a folder to list its files (recursively) on the left and preview the selected one on the right: text and source code, RTF, HTML, images, PDF (with page, zoom and fit controls) and WAV audio. Search with Find and F3, sort by name or date, and edit and save text files with unsaved-change protection. `FileViewer_01` is the earlier version, without the HTML web view. | `python3 FileViewer/FileViewer` |
| [WebViewer](WebViewer/) | Safari bookmark browser and cleaner. Reads an exported `bookmarks.html`, removes duplicate entries and shows the selected site. It can check links for dead pages (404) and remove them, and saves which sites work in a JSON file. Uses PyObjC and WebKit. | `python3 WebViewer/WebViewerEditor.py bookmarks.html` |
| [ExportMessages](ExportMessages/) | Reads the Apple Messages database (`chat.db`) on your Mac and exports conversations to readable text files, with dates, sender names and attachments where their files can be found. `VerifyAttachments.py` checks which attachments could be resolved, and `export.sh` copies the Messages database and attachments into the current folder to work on a copy. | `python3 ExportMessages/ExportMessages.py --all` or `python3 ExportMessages/ExportMessages.py "Contact name"` |
| [Outliner](Outliner/) | A hierarchical outliner built with PySide6. Create, edit, reorder, indent and outdent nested threads with their own text. Autosaves to JSON, and can open, save and print whole outlines. | `python3 Outliner/Outliner.py` |
| [EddieReader](EddieReader/) | A private book reader that reads PDFs and EPUBs aloud with the Mac's built-in voices (the `say` command). Runs as a small web page on your own computer, with chapters, a position slider and a saved place for each book. | `python3 EddieReader/app.py` |

### Music and audio

| Script | What it does | Run |
|---|---|---|
| [score-player](score-player/) | Turns a PDF, scan or photo of printed sheet music into sound. Reads the notes with Audiveris (optical music recognition), converts them to MIDI with music21 and plays them in the browser with a sampled piano. Also opens MusicXML and `.mid` files. | Double-click `score-player/start.command` |
| [Spectogram](Spectogram/) | Harmonic analyzer. Loads a WAV recording and shows a large spectrogram, an FFT spectrum, the fundamental frequency (F0) and numbered harmonics in a table, with zoom and pan. | `python3 Spectogram/Spectogram.py` |
| [FFT](FFT/) | Fourier Lab. Synthesizes an instrument-like tone, analyzes it with a short-time Fourier transform (librosa), rebuilds the audio from it and compares the two, then saves a PNG of the waveform, spectrum and spectrogram. | `python3 FFT/fourier_lab.py` |

### EEG and brain-computer experiments

These scripts read live data from EEG hardware over a serial port. The port names in the scripts (such as `/dev/cu.MindWaveMobile` or `/dev/cu.usbserial-…`) are for one particular setup, so change them to match yours. They need `pyserial`, and the EEG scripts also need `numpy` and `scipy`.

| Script | What it does |
|---|---|
| [MindWave](MindWave/) | Scripts for the NeuroSky MindWave Mobile headset: test the connection, read raw packets and print attention, meditation and the eight EEG band powers. |
| [EEG](EEG/) | `checkPort.py` reads a two-channel OpenEEG-style board, filters the signal (60 Hz notch and 1–40 Hz band-pass) and runs a timed eyes-open / eyes-closed test. `brain-music-live.html` and `brain-music-live-midi.html` turn EEG data into music in the browser. They read the board over Web Serial (or use simulated data), and the MIDI version sends notes to a synth. Both need Chrome or Edge. |

### Weather and sky

These need the `requests` package. The coordinates are set in each script, so change them for your location. NOAA uses a point in California. Rise uses New York's coordinates as its example but shows times in Pacific Time.

| Script | What it does | Run |
|---|---|---|
| [NOAA](NOAA/) | Gets the forecast for a location from the US National Weather Service API (api.weather.gov) and prints the next five days. | `python3 NOAA/stations.py` |
| [Rise](Rise/) | Lists the next 24 hours of sunrise, sunset, moonrise and moonset in time order, from Open-Meteo, in Pacific Time. | `python3 Rise/Rise.py` |

---

## Privacy

Everything runs on your own Mac. The weather scripts and some web pages contact public services (weather APIs, or CDNs for page libraries), but none of the tools upload your files, books, messages or recordings.

ExportMessages reads your Messages history. macOS only allows that if Terminal (or the app you run it from) has **Full Disk Access** in System Settings → Privacy & Security.

## License

[MIT](LICENSE.txt) © 2026 asc
