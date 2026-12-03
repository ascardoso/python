# Eddie Reader 

A small local Mac reader for text-based PDF and EPUB files. It uses:
- Python's standard library for the local web interface and EPUB parsing
- your existing PyMuPDF installation for PDF text extraction
- macOS `say` for speech (choose Eddie if installed)

## Start
1. Unzip this folder.
2. Open Terminal and move into the folder, for example:
   `cd ~/Downloads/EddieReader`
3. Run:
   `python3 app.py`
4. Open Safari at http://127.0.0.1:8765
5. Drop a PDF or EPUB into the page.

Stop the server with Control-C in Terminal.

## Notes
- Everything runs locally; the book is not sent to a remote service.
- Scanned/image-only PDFs need OCR before this prototype can read them.
- Pause/resume uses macOS process signals.
- The local server listens only on 127.0.0.1 (your own Mac).
