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
import re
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
def expand_sheets(spec: str) -> list[int]:
    """'1 3-5' -> [1, 3, 4, 5]"""
    nums = []
    for tok in spec.replace(",", " ").split():
        if "-" in tok:
            a, b = tok.split("-", 1)
            nums += list(range(int(a), int(b) + 1))
        elif tok.isdigit():
            nums.append(int(tok))
    return nums


def find_musicxml(out: Path) -> list[Path]:
    files = sorted(glob.glob(str(out / "**" / "*.mxl"), recursive=True))
    files += sorted(glob.glob(str(out / "**" / "*.musicxml"), recursive=True))
    files += sorted(f for f in glob.glob(str(out / "**" / "*.xml"), recursive=True)
                    if not f.endswith("playlist.xml"))
    return [Path(f) for f in files]


def omr_audiveris(job: dict, exe: str, src: Path, out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)

    def run(sheets: list[int] | None) -> int:
        cmd = [exe, "-batch", "-export", "-output", str(out)]
        if sheets:
            cmd += ["-sheets"] + [str(n) for n in sheets]
        cmd += ["--", str(src)]
        return run_streaming(job, cmd)

    wanted = expand_sheets(job.get("sheets") or "")
    log_start = len(job["log"])
    rc = run(wanted or None)
    files = find_musicxml(out)
    if files:
        return files

    # Audiveris refuses to export a book if any page failed (title page, lyrics
    # page, blank page…). Find the pages it rejected and retry without them.
    text = "\n".join(job["log"][log_start:])
    total = max((int(n) for n in re.findall(r"\b(\d+) sheets? in ", text)), default=0)
    bad = sorted({int(n) for n in re.findall(r"#(\d+) flagged as invalid", text)})
    pages = wanted or list(range(1, total + 1))
    good = [n for n in pages if n not in bad]
    if bad and good:
        log(job, f"Page(s) {', '.join(map(str, bad))} contain no music Audiveris can read "
                 f"(title page, text or blank). Retrying with page(s) {', '.join(map(str, good))}…")
        set_state(job, stage=f"Skipping unreadable page(s) {', '.join(map(str, bad))} and retrying…")
        rc = run(good)
        files = find_musicxml(out)
        if files:
            job["skipped"] = bad
            return files

    hint = (f" Page(s) {', '.join(map(str, bad))} could not be read." if bad else "")
    raise RuntimeError(f"Audiveris finished (exit code {rc}) but produced no MusicXML.{hint} "
                       "Try listing only the music pages in the Pages box, or a cleaner/higher-resolution scan.")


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


def strip_repeats(score) -> int:
    """Turn repeat barlines into plain barlines and drop D.C./D.S./Coda/Segno/Fine
    marks and volta brackets, so the score plays straight through."""
    import music21 as m21
    n = 0
    for m in score.recurse().getElementsByClass(m21.stream.Measure):
        for side in ("leftBarline", "rightBarline"):
            b = getattr(m, side)
            if isinstance(b, m21.bar.Repeat):
                setattr(m, side, m21.bar.Barline("regular"))
                n += 1
    for el in list(score.recurse().getElementsByClass(m21.repeat.RepeatExpression)):
        site = el.activeSite
        if site is not None:
            site.remove(el)
            n += 1
    for sp in list(score.recurse().getElementsByClass(m21.spanner.RepeatBracket)):
        site = sp.activeSite
        if site is not None:
            site.remove(sp)
            n += 1
    return n


def count_repeat_marks(score) -> dict:
    import music21 as m21
    bars = sum(1 for m in score.recurse().getElementsByClass(m21.stream.Measure)
               for b in (m.leftBarline, m.rightBarline) if isinstance(b, m21.bar.Repeat))
    jumps = len(list(score.recurse().getElementsByClass(m21.repeat.RepeatExpression)))
    endings = len(list(score.recurse().getElementsByClass(m21.spanner.RepeatBracket)))
    return {"barlines": bars, "jumps": jumps, "endings": endings}


def fix_repeat_barlines(score) -> int:
    """Pair up repeat barlines the way a musician would read them: drop a start-repeat
    that is never closed or is followed by another start, and move start-repeats that
    OMR put on the right of a bar onto the next bar. Returns number of changes."""
    import music21 as m21
    changes = 0
    for part in score.parts:
        measures = list(part.getElementsByClass(m21.stream.Measure))
        for i, m in enumerate(measures):            # start-repeat on the right side → next bar
            rb = m.rightBarline
            if isinstance(rb, m21.bar.Repeat) and rb.direction == "start":
                m.rightBarline = m21.bar.Barline("regular")
                if i + 1 < len(measures):
                    measures[i + 1].leftBarline = m21.bar.Repeat(direction="start")
                changes += 1
        open_start = None
        for m in measures:
            lb, rb = m.leftBarline, m.rightBarline
            if isinstance(lb, m21.bar.Repeat):
                if lb.direction == "start":
                    if open_start is not None:     # two starts in a row: keep the later one
                        open_start.leftBarline = m21.bar.Barline("regular")
                        changes += 1
                    open_start = m
                else:
                    open_start = None
            if isinstance(rb, m21.bar.Repeat) and rb.direction == "end":
                open_start = None
        if open_start is not None:                  # a start that is never closed
            open_start.leftBarline = m21.bar.Barline("regular")
            changes += 1
    return changes


def add_implicit_starts(score) -> int:
    """An end-repeat with no start-repeat before it goes back to the previous
    end-repeat (or to the beginning). music21 always goes back to the beginning,
    so make the implied start-repeat explicit."""
    import music21 as m21
    changes = 0
    for part in score.parts:
        measures = list(part.getElementsByClass(m21.stream.Measure))
        open_start, last_end = False, None
        for i, m in enumerate(measures):
            lb, rb = m.leftBarline, m.rightBarline
            if isinstance(lb, m21.bar.Repeat) and lb.direction == "start":
                open_start = True
            if isinstance(rb, m21.bar.Repeat) and rb.direction == "end":
                if not open_start and last_end is not None and last_end + 1 <= i:
                    tgt = measures[last_end + 1]
                    if not isinstance(tgt.leftBarline, m21.bar.Repeat):
                        tgt.leftBarline = m21.bar.Repeat(direction="start")
                        changes += 1
                open_start, last_end = False, i
    return changes


def remove_jumps(score) -> int:
    import music21 as m21
    n = 0
    for el in list(score.recurse().getElementsByClass(m21.repeat.RepeatExpression)):
        if el.activeSite is not None:
            el.activeSite.remove(el)
            n += 1
    return n


def remove_endings(score) -> int:
    import music21 as m21
    n = 0
    for sp in list(score.recurse().getElementsByClass(m21.spanner.RepeatBracket)):
        if sp.activeSite is not None:
            sp.activeSite.remove(sp)
            n += 1
    return n


def expand_with_repair(job: dict, score):
    """Unfold repeats; if OMR left them inconsistent, repair step by step.
    Returns (score, how) where how describes what was played."""
    import copy

    def attempt(fixes):
        s = copy.deepcopy(score)
        changed = sum(f(s) for f in fixes)
        return s.expandRepeats(), changed

    base = [fix_repeat_barlines, add_implicit_starts]
    steps = [
        ("expanded", base),
        ("nojumps", base + [remove_jumps]),
        ("noendings", base + [remove_jumps, remove_endings]),
    ]
    first_error = None
    for how, fixes in steps:
        try:
            out, changed = attempt(fixes)
            if how == "expanded" and fix_repeat_barlines(copy.deepcopy(score)):
                how = "fixed"
            msg = {
                "expanded": "Repeats unfolded.",
                "fixed": "Some repeat signs were misread; repaired them and unfolded the repeats.",
                "nojumps": "Repeat signs unfolded, but D.S./D.C./Coda/Fine marks were inconsistent and are ignored.",
                "noendings": "Repeat signs unfolded, but 1st/2nd endings and D.S./D.C. marks were inconsistent and are ignored.",
            }[how]
            log(job, msg if not first_error else f"{msg} (music21: {first_error})")
            return out, how
        except Exception as e:
            first_error = first_error or str(e)
    log(job, f"Could not make sense of the repeat signs ({first_error}); playing straight through.")
    return score, "ignored"


def musicxml_to_midi(job: dict, files: list[Path], out: Path, expand_repeats: bool) -> tuple[bytes, list[str], dict]:
    import music21 as m21

    scores = []
    labels: list[str] = []      # printed bar number for every source measure, in order
    file_of: list[int] = []     # which uploaded/recognised file each source measure is in
    for fi, f in enumerate(files):
        log(job, f"Parsing {f.name}")
        s = m21.converter.parse(str(f))
        # Tag every measure with its position (0..N-1 across all files) so it can be
        # traced after repeats are unfolded; keep the printed numbers as labels.
        base = len(labels)
        for pi, part in enumerate(s.parts):
            for i, m in enumerate(part.getElementsByClass(m21.stream.Measure)):
                if pi == 0:
                    labels.append("pickup" if (m.number == 0 and i == 0) else str(m.measureNumberWithSuffix() if m.number is not None else i + 1))
                    file_of.append(fi)
                m.editorial.srcIdx = base + i        # survives copying and repeat unfolding
        n_src = len(labels) - base
        marks = count_repeat_marks(s)
        if not any(marks.values()):
            job.setdefault("repeatNotes", []).append("none")
            log(job, "No repeat signs were recognised in this score.")
        elif expand_repeats:
            s, how = expand_with_repair(job, s)
            job.setdefault("repeatNotes", []).append(how)
        else:
            job.setdefault("repeatNotes", []).append("off")
            log(job, "Repeats turned off – playing straight through.")
        # music21's MIDI writer always tries to unfold repeats itself, so remove any
        # that are left (unwanted, or beyond repair) before exporting.
        strip_repeats(s)
        scores.append(s)
        log(job, f"{n_src} bars in {f.name}")

    # Timeline of bars as they will be played: [start (quarter notes), source index]
    bars = []
    offset = 0.0
    for s in scores:
        if s.parts:
            for m in s.parts[0].getElementsByClass(m21.stream.Measure):
                idx = getattr(m.editorial, "srcIdx", None)
                if idx is not None:
                    bars.append([round(offset + float(m.getOffsetInHierarchy(s)), 4), int(idx)])
        offset += float(s.highestTime)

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
        "measures": len(labels),
        "bars": bars,
        "barLabels": labels,
        "barFile": file_of,
    }
    order = ["ignored", "noendings", "nojumps", "fixed", "expanded", "off", "none"]
    rn = job.get("repeatNotes") or []
    info["repeats"] = min(rn, key=order.index) if rn else "none"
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
def count_midi_notes(midi_path: Path, fallback) -> int:
    try:
        from music21 import midi as m21midi
        mf = m21midi.MidiFile()
        mf.open(str(midi_path))
        mf.read()
        mf.close()
        return sum(1 for t in mf.tracks for e in t.events
                   if e.type == m21midi.ChannelVoiceMessages.NOTE_ON and (e.velocity or 0) > 0)
    except Exception:
        return fallback()


def midi_to_result(job: dict, midi_path: Path) -> tuple[bytes, list[str], dict]:
    """A MIDI file is played as it is (exact timing, velocities, tempo); music21
    turns it into notation only so the score, bar counter and highlight can be shown."""
    import music21 as m21
    from music21.musicxml.m21ToXml import GeneralObjectExporter

    set_state(job, stage="Turning the MIDI file into notation…")
    log(job, f"Parsing MIDI {midi_path.name}")
    s = m21.converter.parse(str(midi_path), quantizePost=True)
    for p in s.parts:                                   # keep empty tracks out of the score
        if not p.flatten().notes:
            s.remove(p)
    if not s.parts:
        raise RuntimeError("This MIDI file has no notes.")
    s.metadata = s.metadata or m21.metadata.Metadata()
    if not s.metadata.title:
        s.metadata.title = job.get("displayName") or midi_path.stem
    xml = GeneralObjectExporter(s).parse().decode("utf-8", errors="replace")

    labels, bars = [], []
    for i, m in enumerate(s.parts[0].getElementsByClass(m21.stream.Measure)):
        labels.append("pickup" if (m.number == 0 and i == 0) else str(m.number if m.number is not None else i + 1))
        bars.append([round(float(m.getOffsetInHierarchy(s)), 4), i])
    info = {
        "parts": [p.partName or f"Track {i + 1}" for i, p in enumerate(s.parts)],
        "notes": count_midi_notes(midi_path, fallback=lambda: count_notes(s)),
        "measures": len(labels),
        "bars": bars, "barLabels": labels, "barFile": [0] * len(labels),
        "repeats": "midi",
    }
    try:
        k = s.analyze("key")
        info["key"] = f"{k.tonic.name.replace('-', '♭')} {k.mode}"
    except Exception:
        pass
    log(job, f"{info['measures']} bars, {info['notes']} notes in {len(info['parts'])} part(s); "
             "playing the original MIDI file.")
    return midi_path.read_bytes(), [xml], info


# --------------------------------------------------------------------------- #
# Library of saved results (Recent scores)
# --------------------------------------------------------------------------- #
LIB = Path(os.environ.get("SCORE_PLAYER_LIBRARY", str(HERE / "library")))
LIB.mkdir(exist_ok=True)
LIB_LOCK = threading.Lock()


def file_hash(path: Path) -> str:
    import hashlib
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def lib_entries() -> list[dict]:
    out = []
    for d in LIB.iterdir():
        meta = d / "meta.json"
        if d.is_dir() and not d.name.startswith(".") and meta.exists():
            try:
                m = json.loads(meta.read_text())
                m["id"] = d.name
                out.append(m)
            except Exception:
                pass
    out.sort(key=lambda m: m.get("opened") or m.get("created") or "", reverse=True)
    return out


def lib_get(entry_id: str) -> dict | None:
    if not entry_id or "/" in entry_id or entry_id.startswith("."):
        return None
    meta = LIB / entry_id / "meta.json"
    if not meta.exists():
        return None
    m = json.loads(meta.read_text())
    m["id"] = entry_id
    return m


def lib_write(entry_id: str, meta: dict) -> None:
    meta = {k: v for k, v in meta.items() if k != "id"}
    (LIB / entry_id / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))


def lib_find(src_hash: str, sheets: str) -> dict | None:
    for m in lib_entries():
        if m.get("hash") == src_hash and (m.get("sheets") or "") == (sheets or ""):
            if all((LIB / m["id"] / f).exists() for f in m.get("files", [])) and m.get("files"):
                return m
    return None


def lib_xml_paths(meta: dict) -> list[Path]:
    return [LIB / meta["id"] / f for f in meta.get("files", [])]


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def lib_save(job: dict, src: Path, xml_texts: list[str], info: dict) -> str:
    """Store the MusicXML (plus the original upload and Audiveris' .omr project)."""
    with LIB_LOCK:
        stem = "".join(ch if ch.isalnum() or ch in "-_ " else "_" for ch in src.stem).strip()[:50] or "score"
        entry_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"
        d = LIB / entry_id
        d.mkdir()
    files = []
    for i, text in enumerate(xml_texts):
        name = f"score-{i + 1}.musicxml" if len(xml_texts) > 1 else "score.musicxml"
        (d / name).write_text(text, encoding="utf-8")
        files.append(name)
    try:
        shutil.copy2(src, d / ("original" + src.suffix.lower()))
    except Exception:
        pass
    for omr in glob.glob(str(Path(job.get("omrDir", "/nonexistent")) / "**" / "*.omr"), recursive=True):
        try:
            shutil.copy2(omr, d / "audiveris-project.omr")
            break
        except Exception:
            pass
    meta = {
        "name": job.get("displayName") or stem, "source": src.name, "hash": job.get("hash"),
        "sheets": job.get("sheets") or "", "engine": job.get("engineUsed") or "musicxml",
        "created": now_iso(), "opened": now_iso(), "files": files,
        "measures": info.get("measures"), "notes": info.get("notes"),
        "parts": info.get("parts"), "skipped": job.get("skipped"),
    }
    if src.suffix.lower() in (".mid", ".midi"):
        meta["midi"] = "original" + src.suffix.lower()
        meta["engine"] = "midi"
    lib_write(entry_id, meta)
    return entry_id


def lib_touch(entry_id: str) -> None:
    m = lib_get(entry_id)
    if m:
        m["opened"] = now_iso()
        lib_write(entry_id, m)


# --------------------------------------------------------------------------- #
# Job runner
# --------------------------------------------------------------------------- #
def run_job(job_id: str) -> None:
    job = JOBS[job_id]
    jdir = WORK / job_id
    try:
        entry_id = job.get("libId")
        if entry_id:                                   # reopening a saved score
            meta = lib_get(entry_id)
            if not meta:
                raise RuntimeError("That saved score no longer exists.")
            set_state(job, stage=f"Opening saved score “{meta['name']}”…")
            xml_files = lib_xml_paths(meta)
            src = None
            midi_src = LIB / entry_id / meta["midi"] if meta.get("midi") else None
        else:
            src = Path(job["path"])
            ext = src.suffix.lower()
            midi_src = None
            job["hash"] = file_hash(src)
            cached = lib_find(job["hash"], job.get("sheets", "")) if job.get("useSaved", True) else None
            if cached:
                entry_id = cached["id"]
                log(job, f"This file was read before ({cached.get('created', '')[:16].replace('T', ' ')}) – "
                         "using the saved result. Untick “Use saved result” to read it again.")
                set_state(job, stage="Using saved result")
                xml_files = lib_xml_paths(cached)
                job["skipped"] = cached.get("skipped")
                if cached.get("midi"):
                    midi_src = LIB / entry_id / cached["midi"]
            elif ext in (".mid", ".midi"):
                midi_src, xml_files = src, []
            elif ext in (".mxl", ".musicxml", ".xml"):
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
                job["engineUsed"] = use
                job["omrDir"] = str(jdir / "omr")
                if use == "audiveris":
                    set_state(job, stage="Reading the score with Audiveris (about 20–60 s per page)…")
                    xml_files = omr_audiveris(job, st["audiveris"], src, jdir / "omr")
                else:
                    xml_files = omr_oemer(job, st["oemer"], src, jdir / "omr")

        set_state(job, stage="Converting to MIDI…")
        if midi_src is not None:
            midi, xmls, info = midi_to_result(job, Path(midi_src))
        else:
            midi, xmls, info = musicxml_to_midi(job, xml_files, jdir, job.get("repeats", True))
        if job.get("skipped"):
            info["skipped"] = job["skipped"]

        if entry_id:
            lib_touch(entry_id)
        else:
            try:
                entry_id = lib_save(job, src, xmls, info)
                log(job, f"Saved to Recent scores ({entry_id}).")
            except Exception as e:
                log(job, f"Could not save to Recent scores: {e}")
        meta = lib_get(entry_id) if entry_id else None
        info["libId"] = entry_id
        info["name"] = meta["name"] if meta else None
        set_state(job, state="done", stage="Ready",
                  result={"midi": base64.b64encode(midi).decode(), "musicxml": xmls, "info": info})
        log(job, f"Done: {info['notes']} notes, {len(info['parts'])} part(s).")
    except Exception as e:
        log(job, traceback.format_exc())
        set_state(job, state="error", stage="Failed", error=str(e))


def start_job(job: dict) -> str:
    jid = uuid.uuid4().hex[:12]
    (WORK / jid).mkdir(parents=True, exist_ok=True)
    job.update({"state": "running", "stage": "Queued", "log": []})
    JOBS[jid] = job
    threading.Thread(target=run_job, args=(jid,), daemon=True).start()
    return jid


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
class Handler(BaseHTTPRequestHandler):
    server_version = "ScorePlayer/1.1"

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

    def _body(self, limit: int = 1 << 16) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(min(n, limit)) if n > 0 else b""

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            self._send(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif u.path == "/api/status":
            self._json(engine_status())
        elif u.path == "/api/library":
            items = [{k: m.get(k) for k in ("id", "name", "source", "created", "opened",
                                             "measures", "notes", "sheets", "engine")}
                     for m in lib_entries()]
            self._json({"items": items, "folder": str(LIB)})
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
        q = parse_qs(u.query)
        if u.path == "/api/convert":
            return self._convert(q)
        parts = u.path.strip("/").split("/")          # api/library/<id>/<action>
        if len(parts) == 4 and parts[:2] == ["api", "library"]:
            entry_id, action = parts[2], parts[3]
            meta = lib_get(entry_id)
            if not meta:
                return self._json({"error": "not found"}, 404)
            if action == "open":
                jid = start_job({"libId": entry_id, "repeats": q.get("repeats", ["1"])[0] == "1"})
                return self._json({"job": jid})
            if action == "rename":
                try:
                    name = json.loads(self._body() or b"{}").get("name", "").strip()[:120]
                except Exception:
                    name = ""
                if not name:
                    return self._json({"error": "empty name"}, 400)
                meta["name"] = name
                lib_write(entry_id, meta)
                return self._json({"ok": True})
            if action == "remove":
                # Not deleted: moved to library/.removed so it can be recovered.
                trash = LIB / ".removed"
                trash.mkdir(exist_ok=True)
                shutil.move(str(LIB / entry_id), str(trash / entry_id))
                return self._json({"ok": True})
            if action == "reveal":
                target = LIB / entry_id
                if sys.platform == "darwin":
                    subprocess.Popen(["open", str(target)])
                elif sys.platform.startswith("win"):
                    os.startfile(str(target))  # type: ignore[attr-defined]
                else:
                    subprocess.Popen(["xdg-open", str(target)])
                return self._json({"ok": True})
        self._send(404, b"not found", "text/plain")

    def _convert(self, q):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_UPLOAD:
            return self._json({"error": "Empty or too-large upload."}, 400)
        name = os.path.basename(unquote(q.get("name", ["upload.pdf"])[0])) or "upload.pdf"
        ext = Path(name).suffix.lower()
        if ext not in (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".mxl", ".musicxml", ".xml", ".mid", ".midi"):
            return self._json({"error": f"Unsupported file type {ext}"}, 400)
        jid_dir = uuid.uuid4().hex[:12]
        jdir = WORK / ("up-" + jid_dir)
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
        jid = start_job({"path": str(path), "displayName": Path(name).stem,
                         "engine": q.get("engine", ["auto"])[0],
                         "repeats": q.get("repeats", ["1"])[0] == "1",
                         "useSaved": q.get("useSaved", ["1"])[0] == "1",
                         "sheets": q.get("sheets", [""])[0].strip()})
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
