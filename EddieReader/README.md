# 🎧 Eddie Reader

A small, private book reader that reads PDFs and EPUBs aloud using the voices already built into your Mac. It runs a tiny web page on your own computer, hands your book to macOS's built-in `say` command, and nothing ever leaves your machine.

## What it does

- **Reads PDF and EPUB files aloud.** Drop a file on the page (or click to choose one) and press Read.
- **Skip to any point.** Pick a chapter from the menu, or drag the position slider anywhere in the book. A short preview of the text at that spot is shown so you know where you're landing.
- **Remembers your place.** Your position is saved per book, so loading the same book later offers to resume where you stopped.
- **Handles very long books.** The text is fed to `say` in small pieces (about 1,500 characters at a time), so even a book of hundreds of thousands of words starts speaking right away.
- **Pause, resume, stop** and a speed control (110–260 words per minute).
- **Pick any installed voice** from a dropdown, including Enhanced and Premium voices.
- **Fully local.** The server listens only on `127.0.0.1`. Your book is not uploaded to the internet.

## Requirements

- A Mac (it relies on the built-in `/usr/bin/say`)
- Python 3
- [PyMuPDF](https://pymupdf.readthedocs.io/) for PDF support (EPUBs need no extra packages)

## Install and run

```bash
pip install -r requirements.txt
python3 app.py
```

Then open <http://127.0.0.1:8765> in your browser. Press Control-C in the terminal to quit.

If `pip` points at a different Python than `python3`, use `python3 -m pip install -r requirements.txt`.

## Using it

1. Drop in a PDF or EPUB. The page shows how many words it found and the start of the text.
2. Choose a voice and a speaking speed.
3. Optionally choose a chapter or drag the position slider.
4. Press **Read**. Changing the chapter or slider while it's reading restarts from the new spot.

## Voices: Enhanced and Premium sound much better

The basic system voices work, but Apple's **Enhanced** and **Premium** voices are far more natural and much easier to listen to for long stretches. They're free, they download once, and they work fully offline. Apple's own voices are the whole point of this tool: no accounts, no subscriptions, no API keys.

To add them on macOS 26 (Tahoe):

1. Open **System Settings → Accessibility → Read & Speak** (you may need to scroll down in the sidebar).
2. Click the info button next to **System voice**.
3. Find a voice marked Enhanced or Premium and download it.

On earlier versions of macOS this area is called **Spoken Content**, and voices are under **System voice → Manage Voices**.

Siri does not need to be turned on for any of this.

Once a voice finishes downloading, confirm your Mac can see it:

```bash
say -v ? | grep -i -E "premium|enhanced"
```

Then reload the page and pick it from the dropdown. Voices appear with their full names, such as `Kate (Enhanced)` or `Zoe (Premium)`. The right voice is a matter of taste, so try a few on a page of text before settling on one for a whole book. Speaking speed matters too, and the best setting varies by voice.

> Voice quality is subjective, and these voices are still synthetic. They are a big step up from the basic ones, but judge for yourself.

## Limitations

- **DRM-protected EPUBs can't be read.** If a book is protected, the page will say so. Use a DRM-free copy.
- **Scanned PDFs need OCR first.** The app reads selectable text only. A PDF that's just page images will report that no text was found.
- **Image-based books** (comics, fixed-layout books) have no text to speak.
- **Resume restarts the current part.** Your place is saved at the granularity of one part (a paragraph or two), so you may hear a little you've already heard.
- **Saved positions are tied to the file name** and are stored in your browser. Renaming the file, or using a different browser, starts you from the top.
- **Chapter menu quality depends on the book.** For EPUBs, labels are taken from the first line of each chapter. For PDFs, the menu uses the PDF's outline if it has one, otherwise 10-page blocks.
- **One book at a time.** Loading a new book replaces the current one.

## Troubleshooting

**Nothing speaks.** Check that `say` works on its own first: `say "testing"`. Then check the status line on the page and the terminal running `app.py`, which print the real error from `say` if it fails. The app tries the full voice name, then the short name, then the system default voice.

**A voice I downloaded isn't in the dropdown.** Run `say -v ? | grep -i NAME` to see whether macOS lists it, and give a fresh download a few minutes to finish. Reload the page afterwards.

**Using voice names in the shell.** Names with parentheses must be quoted in Terminal, for example `say -v "Kate (Enhanced)" "hello"`. The app handles this for you.

**Where files go.** Uploads are stored temporarily in a folder called `eddie-reader` inside your system's temp directory. The app does not send them anywhere.

## How it works

`app.py` starts a small local web server (Python standard library only, plus PyMuPDF for PDFs). It extracts the text from your book, splits it into chapters and then into small speakable pieces, and a background thread feeds each piece to `say` in turn. Pausing and resuming freeze and unfreeze the current `say` process.

## Files

- `app.py` — the whole application
- `requirements.txt` — Python dependencies
- `README.md` — this file
