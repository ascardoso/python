#!/usr/bin/env python3
"""
Score Player – local server.

Upload a PDF (or PNG/JPG scan, or a MusicXML file) of sheet music; the server
reads the notes with optical music recognition (Audiveris, or oemer as a
fallback), converts the result to MIDI with music21, and the web page plays it.

Run:  python3 server.py          then open http://localhost:8765
"""
from __future__ import annotations

import base64
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

HERE = Path(__file__).resolve().parent
PORT = int(os.environ.get("SCORE_PLAYER_PORT", "8765"))
MAX_UPLOAD = 200 * 1024 * 1024  # 200 MB
WORK = Path(tempfile.gettempdir()) / "score-player-jobs"
WORK.mkdir(exist_ok=True)

JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()


# --------------------------------------------------------------------------- #
# Engine discovery
# --------------------------------------------------------------------------- #
def find_audiveris() -> str | None:
    candidates = [
        os.environ.get("AUDIVERIS", ""),
        "/Applications/Audiveris.app/Contents/MacOS/Audiveris",
        str(Path.home() / "Applications/Audiveris.app/Contents/MacOS/Audiveris"),
        "/opt/audiveris/bin/Audiveris",
        r"C:\Program Files\Audiveris\Audiveris.exe",
    ]
    for c in candidates:
        if c and Path(c).is_file() and os.access(c, os.X_OK):
            return c
    for name in ("audiveris", "Audiveris"):
        p = shutil.which(name)
        if p:
            return p
    return None


def find_oemer() -> str | None:
    p = shutil.which("oemer")
    if p:
        return p
    local = Path(sys.executable).parent / "oemer"
    return str(local) if local.exists() else None


def have_module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except Exception:
        return False


def engine_status() -> dict:
    return {
        "audiveris": find_audiveris(),
        "oemer": find_oemer(),
        "pymupdf": have_module("fitz"),
        "music21": have_module("music21"),
    }


# --------------------------------------------------------------------------- #
# Job helpers
# --------------------------------------------------------------------------- #
def log(job: dict, msg: str) -> None:
    msg = msg.rstrip()
    if not msg:
        return
    with JOBS_LOCK:
        job["log"].append(msg)
        job["log"] = job["log"][-400:]


def set_state(job: dict, **kw) -> None:
    with JOBS_LOCK:
        job.update(kw)


def run_streaming(job: dict, cmd: list[str], cwd: Path | None = None, timeout: int = 1800) -> int:
    log(job, "$ " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
    proc = subprocess.Popen(
        cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, errors="replace", bufsize=1,
    )
    start = time.time()
    assert proc.stdout is not None
    for line in proc.stdout:
        log(job, line)
        if time.time() - start > timeout:
            proc.kill()
            log(job, "Timed out.")
            return -1
    return proc.wait()


# --------------------------------------------------------------------------- #
# OMR engines
# --------------------------------------------------------------------------- #
def omr_audiveris(job: dict, exe: str, src: Path, out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    cmd = [exe, "-batch", "-export", "-output", str(out)]
    if job.get("sheets"):
        cmd += ["-sheets"] + job["sheets"].split()
    cmd += ["--", str(src)]
    rc = run_streaming(job, cmd)
    files = sorted(glob.glob(str(out / "**" / "*.mxl"), recursive=True))
    files += sorted(glob.glob(str(out / "**" / "*.musicxml"), recursive=True))
    files += sorted(f for f in glob.glob(str(out / "**" / "*.xml"), recursive=True)
                    if not f.endswith("playlist.xml"))
    if not files:
        raise RuntimeError(f"Audiveris finished (exit code {rc}) but produced no MusicXML. "
                           "The pages may be too low-resolution or not recognised as music.")
    return [Path(f) for f in files]


def pdf_to_pngs(job: dict, src: Path, out: Path, dpi: int = 300) -> list[Path]:
    import fitz  # PyMuPDF
    out.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(str(src))
    pngs = []
    for i, page in enumerate(doc):
        p = out / f"page-{i + 1:03d}.png"
        page.get_pixmap(dpi=dpi).save(str(p))
        pngs.append(p)
        log(job, f"Rendered page {i + 1}/{len(doc)}")
    return pngs


def omr_oemer(job: dict, exe: str, src: Path, out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    if src.suffix.lower() == ".pdf":
        if not have_module("fitz"):
            raise RuntimeError("oemer needs page images; install PyMuPDF (pip install pymupdf) to read PDFs.")
        images = pdf_to_pngs(job, src, out / "pages")
    else:
        images = [src]
    results = []
    for i, img in enumerate(images):
        set_state(job, stage=f"Reading page {i + 1} of {len(images)} with oemer (slow on CPU)…")
        rc = run_streaming(job, [exe, "-o", str(out), str(img)])
        xml = out / (img.stem + ".musicxml")
        if rc == 0 and xml.exists():
            results.append(xml)
        else:
            log(job, f"oemer failed on {img.name} (exit {rc}); skipping that page.")
    if not results:
        raise RuntimeError("oemer did not recognise any page.")
    return results


# --------------------------------------------------------------------------- #
# MusicXML -> MIDI
# --------------------------------------------------------------------------- #
def read_musicxml_text(path: Path) -> str:
    if path.suffix.lower() == ".mxl":
        with zipfile.ZipFile(path) as z:
            root = None
            if "META-INF/container.xml" in z.namelist():
                import xml.etree.ElementTree as ET
                c = ET.fromstring(z.read("META-INF/container.xml"))
                for el in c.iter():
                    if el.tag.endswith("rootfile") and el.get("full-path"):
                        root = el.get("full-path")
                        break
            if root is None:
                root = next(n for n in z.namelist()
                            if n.endswith((".xml", ".musicxml")) and not n.startswith("META-INF"))
            return z.read(root).decode("utf-8", errors="replace")
    return path.read_text(encoding="utf-8", errors="replace")


def count_notes(score) -> int:
    try:
        flat = score.stripTies(inPlace=False).flatten()
    except Exception:
        flat = score.flatten()
    return sum(len(n.pitches) for n in flat.notes)


def musicxml_to_midi(job: dict, files: list[Path], out: Path, expand_repeats: bool) -> tuple[bytes, list[str], dict]:
    import music21 as m21

    scores = []
    for f in files:
        log(job, f"Parsing {f.name}")
        s = m21.converter.parse(str(f))
        if expand_repeats:
            try:
                s = s.expandRepeats()
            except Exception as e:  # malformed repeats from OMR are common
                log(job, f"Could not expand repeats ({e}); playing as written.")
        scores.append(s)

    if len(scores) == 1:
        full = scores[0]
    else:
        # Join pages/movements end to end, part by part.
        full = m21.stream.Score()
        nparts = max(len(s.parts) for s in scores)
        parts = [m21.stream.Part() for _ in range(nparts)]
        offset = 0.0
        for s in scores:
            length = s.highestTime
            for i, p in enumerate(s.parts):
                for el in p.flatten().notesAndRests:
                    parts[i].insert(offset + el.getOffsetInHierarchy(s), el)
                for t in p.flatten().getElementsByClass(m21.tempo.MetronomeMark):
                    parts[i].insert(offset + t.getOffsetInHierarchy(s), t)
            offset += length
        for i, p in enumerate(parts):
            src_part = next((s.parts[i] for s in scores if len(s.parts) > i), None)
            p.partName = (src_part.partName if src_part is not None else None) or f"Part {i + 1}"
            full.insert(0, p)

    mid = out / "score.mid"
    full.write("midi", fp=str(mid))

    info = {
        "parts": [p.partName or f"Part {i + 1}" for i, p in enumerate(full.parts)],
        "notes": count_notes(full),
        "measures": sum(len(sc.parts[0].getElementsByClass(m21.stream.Measure)) for sc in scores if sc.parts),
    }
    try:
        k = full.analyze("key")
        info["key"] = f"{k.tonic.name.replace('-', '♭')} {k.mode}"
    except Exception:
        pass
    xmls = [read_musicxml_text(f) for f in files]
    return mid.read_bytes(), xmls, info


# --------------------------------------------------------------------------- #
# Job runner
# --------------------------------------------------------------------------- #
def run_job(job_id: str) -> None:
    job = JOBS[job_id]
    jdir = WORK / job_id
    src = Path(job["path"])
    try:
        ext = src.suffix.lower()
        if ext in (".mxl", ".musicxml", ".xml"):
            set_state(job, stage="MusicXML uploaded – skipping recognition")
            xml_files = [src]
        else:
            st = engine_status()
            engine = job.get("engine", "auto")
            use = None
            if engine in ("auto", "audiveris") and st["audiveris"]:
                use = "audiveris"
            elif engine in ("auto", "oemer") and st["oemer"]:
                use = "oemer"
            if use is None:
                raise RuntimeError(
                    "No music-recognition engine found. Install Audiveris "
                    "(https://github.com/Audiveris/audiveris/releases – the macOS .dmg) "
                    "or set the AUDIVERIS environment variable to its executable.")
            if use == "audiveris":
                set_state(job, stage="Reading the score with Audiveris (about 20–60 s per page)…")
                xml_files = omr_audiveris(job, st["audiveris"], src, jdir / "omr")
            else:
                xml_files = omr_oemer(job, st["oemer"], src, jdir / "omr")

        set_state(job, stage="Converting to MIDI…")
        midi, xmls, info = musicxml_to_midi(job, xml_files, jdir, job.get("repeats", True))
        set_state(job, state="done", stage="Ready",
                  result={"midi": base64.b64encode(midi).decode(), "musicxml": xmls, "info": info})
        log(job, f"Done: {info['notes']} notes, {len(info['parts'])} part(s).")
    except Exception as e:
        log(job, traceback.format_exc())
        set_state(job, state="error", stage="Failed", error=str(e))


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
class Handler(BaseHTTPRequestHandler):
    server_version = "ScorePlayer/1.0"

    def log_message(self, fmt, *args):  # quieter console
        if "/api/job/" not in (args[0] if args else ""):
            sys.stderr.write("  " + (fmt % args) + "\n")

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj).encode(), "application/json")

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            self._send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif u.path == "/api/status":
            self._json(engine_status())
        elif u.path.startswith("/api/job/"):
            jid = u.path.rsplit("/", 1)[-1]
            job = JOBS.get(jid)
            if not job:
                return self._json({"error": "unknown job"}, 404)
            since = int(parse_qs(u.query).get("since", ["0"])[0])
            with JOBS_LOCK:
                resp = {k: job.get(k) for k in ("state", "stage", "error")}
                resp["log"] = job["log"][since:]
                resp["logLen"] = len(job["log"])
                if job["state"] == "done":
                    resp["result"] = job["result"]
            self._json(resp)
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        u = urlparse(self.path)
        if u.path != "/api/convert":
            return self._send(404, b"not found", "text/plain")
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_UPLOAD:
            return self._json({"error": "Empty or too-large upload."}, 400)
        q = parse_qs(u.query)
        name = os.path.basename(unquote(q.get("name", ["upload.pdf"])[0])) or "upload.pdf"
        ext = Path(name).suffix.lower()
        if ext not in (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".mxl", ".musicxml", ".xml"):
            return self._json({"error": f"Unsupported file type {ext}"}, 400)
        jid = uuid.uuid4().hex[:12]
        jdir = WORK / jid
        jdir.mkdir(parents=True)
        safe = "".join(ch if ch.isalnum() or ch in "._- " else "_" for ch in Path(name).stem)[:80] or "score"
        path = jdir / (safe + ext)
        remaining = n
        with open(path, "wb") as f:
            while remaining:
                chunk = self.rfile.read(min(remaining, 1 << 20))
                if not chunk:
                    break
                f.write(chunk)
                remaining -= len(chunk)
        job = {"state": "running", "stage": "Queued", "log": [], "path": str(path),
               "engine": q.get("engine", ["auto"])[0],
               "repeats": q.get("repeats", ["1"])[0] == "1",
               "sheets": q.get("sheets", [""])[0].strip()}
        JOBS[jid] = job
        threading.Thread(target=run_job, args=(jid,), daemon=True).start()
        self._json({"job": jid})


def main():
    st = engine_status()
    print("Score Player")
    print(f"  Audiveris : {st['audiveris'] or 'not found'}")
    print(f"  oemer     : {st['oemer'] or 'not found'}")
    print(f"  music21   : {'ok' if st['music21'] else 'MISSING – pip install music21'}")
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = f"http://localhost:{PORT}"
    print(f"\n  Open {url}   (Ctrl+C to stop)\n")
    if "--no-browser" not in sys.argv:
        try:
            import webbrowser
            threading.Timer(0.8, lambda: webbrowser.open(url)).start()
        except Exception:
            pass
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
