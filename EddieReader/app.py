#!/usr/bin/env python3
"""Eddie Reader: local PDF/EPUB reader using macOS `say`."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urlparse, parse_qs
import zipfile, xml.etree.ElementTree as ET
import tempfile, subprocess, signal, os, json, re, posixpath
from urllib.parse import unquote

HOST, PORT = "127.0.0.1", 8765
TEMP = Path(tempfile.gettempdir()) / "eddie-reader"
TEMP.mkdir(exist_ok=True)
text_file = TEMP / "current.txt"
speech = None
SAY = "/usr/bin/say"  # absolute path: works even if the shell's PATH is broken

HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Eddie Reader</title>
<style>
:root{color-scheme:light dark;font:16px -apple-system,BlinkMacSystemFont,sans-serif}
*{box-sizing:border-box}
html,body{height:100%;margin:0}
body{display:flex;flex-direction:column;padding:16px 28px;background:Canvas;color:CanvasText}
header{display:flex;align-items:baseline;gap:14px;flex-wrap:wrap}
h1{font-size:1.5rem;margin:0}.sub{color:GrayText;margin:0}
.layout{flex:1;min-height:0;display:grid;grid-template-columns:minmax(300px,380px) 1fr;gap:20px;margin:14px 0}
.side{overflow-y:auto;display:flex;flex-direction:column;gap:14px}
.panel{border:1px solid color-mix(in srgb,CanvasText 20%,transparent);border-radius:16px;padding:16px}
.panel h2{font-size:.8rem;text-transform:uppercase;letter-spacing:.06em;color:GrayText;margin:0 0 8px}
.drop{border:2px dashed #888;border-radius:12px;padding:20px;text-align:center;cursor:pointer}
button,select,input{font:inherit;padding:9px 13px;border-radius:9px}
button{cursor:pointer;margin:0}.primary{background:#2563eb;color:white;border:0}
.buttons{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:6px}.buttons .primary{flex:1 1 100%;font-size:1.05rem;padding:11px}
.buttons button:not(.primary){flex:1}
label{display:block;margin-top:12px}
.side select,.side input[type=range]{width:100%;margin:5px 0 0}
#status{color:GrayText;min-height:1.5em;margin:6px 0 0;font-size:.92rem}#filename{font-weight:600;margin:10px 0 0;overflow-wrap:anywhere}
.stage{min-height:0;display:flex;flex-direction:column}
#reader{flex:1;min-height:0;overflow-y:auto;border:1px solid color-mix(in srgb,CanvasText 20%,transparent);border-radius:16px;padding:24px 32px;line-height:1.75;font-size:1.2rem;white-space:pre-wrap}
#reader .ctx{color:GrayText;font-size:.9em}
#rnow{margin:14px 0;padding:12px 16px;border-left:4px solid #2563eb;background:color-mix(in srgb,#2563eb 9%,transparent);border-radius:6px}
footer{font-size:.85rem}
@media(max-width:900px){html,body{height:auto}.layout{grid-template-columns:1fr}.side{overflow:visible}#reader{min-height:55vh}}
</style></head><body>
<header><h1>🎧 Eddie Reader</h1><p class="sub">Your books, read aloud by your Mac.</p></header>
<main class="layout">
<aside class="side">
<section class="panel">
<div class="drop" id="drop"><strong>Drop a PDF or EPUB here</strong><br><span class="sub">or click to choose a file</span>
<input id="file" type="file" accept=".pdf,.epub" hidden></div>
<p id="filename">No book loaded yet</p><p id="status">Ready when you are.</p>
</section>
<section class="panel">
<h2>Playback</h2>
<div class="buttons">
<button class="primary" id="play">▶ Read</button>
<button id="pause">Ⅱ Pause</button>
<button id="resume">▶ Resume</button>
<button id="stop">■ Stop</button>
</div>
<label>Voice <select id="voice"></select></label>
<label>Speaking speed: <span id="rateval">180</span> words per minute
<input id="rate" type="range" min="110" max="260" value="180"></label>
</section>
<section class="panel">
<h2>Go to</h2>
<label id="chapterrow" style="display:none;margin-top:0">Chapter <select id="chapter"></select></label>
<label style="margin-top:0">Position: <span id="posval">load a book first</span>
<input id="pos" type="range" min="0" max="0" value="0"></label>
</section>
</aside>
<section class="stage">
<div id="reader"><div id="rprev" class="ctx"></div><div id="rnow">Load a book to see its text here.</div><div id="rnext" class="ctx"></div></div>
</section>
</main>
<footer class="sub">Runs locally on this Mac. Your book is not uploaded to the internet.</footer>
<script>
const $=id=>document.getElementById(id);
let loaded=false,playing=false,total=0,dragging=false,chapters=[];
async function api(path, data) {
  const r=await fetch(path,{method:data?'POST':'GET',headers:data?{'Content-Type':'application/json'}:{},body:data?JSON.stringify(data):undefined});
  const j=await r.json(); if(!r.ok) throw new Error(j.error||'Something went wrong'); return j;
}
async function loadFile(file){
  if(!file)return;
  $('status').textContent='Extracting text…';
  const fd=new FormData();fd.append('book',file);
  try{
    const r=await fetch('/upload',{method:'POST',body:fd});const j=await r.json();
    if(!r.ok)throw new Error(j.error);
    loaded=true;$('filename').textContent=file.name;
    $('status').textContent=`Loaded ${j.words.toLocaleString()} words. Starts: \u201c${j.preview.replace(/\s+/g,' ')}\u2026\u201d`;initBook(j);
  }catch(e){$('status').textContent=e.message;}
}
$('drop').onclick=()=>$('file').click();
$('file').onchange=e=>loadFile(e.target.files[0]);
$('drop').ondragover=e=>{e.preventDefault();$('drop').style.borderColor='#2563eb'};
$('drop').ondragleave=()=> $('drop').style.borderColor='';
$('drop').ondrop=e=>{e.preventDefault();$('drop').style.borderColor='';loadFile(e.dataTransfer.files[0])};
function getPref(k){try{return localStorage.getItem(k)}catch(e){return null}}
function setPref(k,v){try{localStorage.setItem(k,v)}catch(e){}}
{const r=+getPref('eddie-rate');if(r>=110&&r<=260){$('rate').value=r;$('rateval').textContent=r}}
$('rate').oninput=()=>$('rateval').textContent=$('rate').value;
$('rate').addEventListener('change',()=>setPref('eddie-rate',$('rate').value));
$('voice').addEventListener('change',()=>setPref('eddie-voice',$('voice').value));
$('play').onclick=startPlay;
$('pause').onclick=async()=>{try{await api('/pause',{});$('status').textContent='Paused.'}catch(e){$('status').textContent=e.message}};
$('resume').onclick=async()=>{try{await api('/resume',{});$('status').textContent='Reading aloud…'}catch(e){$('status').textContent=e.message}};
$('stop').onclick=async()=>{playing=false;await api('/stop',{});$('status').textContent='Stopped.'};
(async()=>{try{const j=await api('/voices');const saved=getPref('eddie-voice');const pick=j.voices.find(v=>v===saved)||j.voices.find(v=>v==='Eddie (English (US))')||j.voices.find(v=>v.startsWith('Eddie'));j.voices.forEach(v=>{const o=document.createElement('option');o.value=v;o.textContent=v;if(v===pick)o.selected=true;$('voice').append(o)});if(!pick)$('status').textContent='Eddie voice not found; choose an available voice.'}catch(e){$('status').textContent=e.message}})();

async function startPlay(){
  if(!loaded){$('status').textContent='Choose a PDF or EPUB first.';return}
  try{const r=await api('/play',{voice:$('voice').value,rate:+$('rate').value,start:+$('pos').value});
      playing=true;$('status').textContent='Reading aloud with '+r.voice+'\u2026'}
  catch(e){playing=false;$('status').textContent=e.message}
}
function saveKey(){return 'eddie-pos:'+$('filename').textContent+':'+total}
function savePos(i){try{localStorage.setItem(saveKey(),i)}catch(e){}}
function setPos(i){
  i=Math.max(0,Math.min(total-1,i));$('pos').value=i;
  $('posval').textContent=`part ${i+1} of ${total} (${Math.round(100*i/Math.max(1,total-1))}%)`;
  let c=0;chapters.forEach((ch,k)=>{if(ch.start<=i)c=k});
  if(chapters.length)$('chapter').value=c;
}
let shownIdx=-1;
async function showSnippet(i,force){
  if(i===shownIdx&&!force)return;
  try{const j=await api('/preview?i='+i);shownIdx=i;
    $('rprev').textContent=j.prev?'\u2026'+j.prev.slice(-600):'';
    $('rnow').textContent=j.text;
    $('rnext').textContent=j.next?j.next.slice(0,600)+'\u2026':'';
    $('reader').scrollTop=0;
  }catch(e){}
}
function jump(i){setPos(i);savePos(i);showSnippet(i);if(playing)startPlay()}
function initBook(j){
  playing=false;total=j.parts;chapters=j.chapters||[];
  $('pos').max=Math.max(0,total-1);
  const sel=$('chapter');sel.innerHTML='';
  chapters.forEach((ch,k)=>{const o=document.createElement('option');o.value=k;o.textContent=ch.label;sel.append(o)});
  $('chapterrow').style.display=chapters.length?'':'none';
  let saved=0;try{saved=+localStorage.getItem(saveKey())||0}catch(e){}
  setPos(saved);showSnippet(saved,true);
  if(saved>0)$('status').textContent+=` Resuming from part ${saved+1} of ${total}.`;
}
$('chapter').onchange=()=>jump(chapters[+$('chapter').value].start);
$('pos').oninput=()=>{dragging=true;setPos(+$('pos').value)};
$('pos').onchange=()=>{dragging=false;jump(+$('pos').value)};
setInterval(async()=>{
  if(!loaded)return;
  try{const j=await api('/progress');
    if(j.active){if(!dragging){setPos(j.index);savePos(j.index);showSnippet(j.index)}}
    else if(playing){playing=false;$('status').textContent=j.error||'Finished.'}
  }catch(e){}
},1000);
</script></body></html>"""

class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts=[]; self.skip=0
    def handle_starttag(self, tag, attrs):
        if tag in ("script","style","head"): self.skip+=1
        if tag in ("p","div","br","h1","h2","h3","li"): self.parts.append("\n")
    def handle_endtag(self, tag):
        if tag in ("script","style","head") and self.skip: self.skip-=1
        if tag in ("p","div","br","h1","h2","h3","li"): self.parts.append("\n")
    def handle_data(self, data):
        if not self.skip: self.parts.append(data)
    def text(self):
        lines=[" ".join(l.split()) for l in "".join(self.parts).splitlines()]
        return "\n".join(l for l in lines if l)

def epub_text(path):
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        if "META-INF/encryption.xml" in names:
            enc = z.read("META-INF/encryption.xml").decode("utf-8", errors="replace")
            # Font obfuscation is harmless; anything else means DRM-protected content.
            if "idpf.org/2008/embedding" not in enc and "ns.adobe.com/pdf/enc#RC" not in enc:
                raise ValueError("This EPUB is DRM-protected, so its text can't be read. Use a DRM-free copy.")
        container = ET.fromstring(z.read("META-INF/container.xml"))
        rootfile = container.find(".//{*}rootfile").attrib["full-path"]
        opf = ET.fromstring(z.read(rootfile))
        manifest = {i.attrib["id"]: unquote(i.attrib["href"]) for i in opf.findall(".//{*}manifest/{*}item")}
        chunks, skipped = [], []
        for ref in opf.findall(".//{*}spine/{*}itemref"):
            href = manifest.get(ref.attrib["idref"])
            if not href: continue
            member = posixpath.normpath(posixpath.join(posixpath.dirname(rootfile), href.split("#")[0]))
            if member not in names:
                skipped.append(member); continue
            try:
                parser = TextExtractor()
                parser.feed(z.read(member).decode("utf-8-sig", errors="replace"))
                chunks.append(parser.text())
            except Exception as e:
                skipped.append(f"{member} ({e})")
        if skipped: print("Skipped EPUB parts:", skipped, flush=True)
        return [(x.splitlines()[0][:60], x) for x in chunks if x]

def extract(path):
    """Returns a list of (label, text) sections: chapters for EPUB, outline entries or 10-page blocks for PDF."""
    suffix=path.suffix.lower()
    if suffix==".pdf":
        import fitz
        with fitz.open(path) as doc:
            pages=[p.get_text() for p in doc]
            toc=[t for t in doc.get_toc() if t[0]<=2 and 1<=t[2]<=len(pages)]
        starts={}
        for _,title,pg in toc: starts.setdefault(pg-1,(title.strip()[:60] or f"Page {pg}"))
        if not starts: starts={i:f"Pages {i+1}-{min(i+10,len(pages))}" for i in range(0,len(pages),10)}
        if 0 not in starts: starts[0]="Start"
        keys=sorted(starts); out=[]
        for n,k in enumerate(keys):
            end=keys[n+1] if n+1<len(keys) else len(pages)
            out.append((starts[k],"\n\n".join(pages[k:end])))
        return out
    if suffix==".epub": return epub_text(path)
    raise ValueError("Please choose a PDF or EPUB file.")

VOICE_RE = re.compile(r"^(.+?)\s+([A-Za-z]{2,3}[_-][A-Za-z0-9]+)\s+#")
def list_voices():
    """Full voice names as `say -v` expects them, e.g. 'Eddie (English (US))'."""
    out=subprocess.run([SAY,"-v","?"],capture_output=True,text=True).stdout
    names=[]
    for line in out.splitlines():
        m=VOICE_RE.match(line)
        if m and m.group(1) not in names: names.append(m.group(1))
    return sorted(names)

import threading, time

CHUNK_CHARS = 1500           # feed `say` small pieces; a whole book at once can hang or fail
chunks = []                  # the loaded book, split into speakable pieces
state = {"active": False, "gen": 0, "proc": None, "voice": None, "error": None, "index": 0}
running = threading.Event(); running.set()   # cleared while paused

def split_chunks(text, limit=CHUNK_CHARS):
    pieces = []
    for line in text.splitlines():
        line = line.strip()
        if not line: continue
        parts = [line] if len(line) <= limit else re.split(r"(?<=[.!?;:])\s+", line)
        for p in parts:
            while len(p) > limit:                       # no punctuation: cut at a space
                cut = p.rfind(" ", 0, limit); cut = cut if cut > 0 else limit
                pieces.append(p[:cut]); p = p[cut:].lstrip()
            if p: pieces.append(p)
    out, buf = [], ""
    for p in pieces:
        if buf and len(buf) + len(p) + 1 > limit: out.append(buf); buf = p
        else: buf = (buf + "\n" + p) if buf else p
    if buf: out.append(buf)
    return out

def stop_speech():
    """Stop playback. A paused (SIGSTOP) process must be resumed before it can exit."""
    state["gen"] += 1
    state["active"] = False
    running.set()
    proc = state["proc"]
    if proc and proc.poll() is None:
        try: os.kill(proc.pid, signal.SIGCONT)
        except ProcessLookupError: pass
        proc.terminate()
    state["proc"] = None

def speak_chunk(text, voice, rate):
    cmd = [SAY] + (["-v", voice] if voice else []) + ["-r", str(rate)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    state["proc"] = proc
    _, err = proc.communicate(text)
    return proc.returncode, (err or "").strip()

def _play(gen, start, voice, rate):
    short = voice.split(" (")[0]
    candidates = [voice] + ([short] if short != voice else []) + [None]
    chosen, found = None, False
    for i in range(start, len(chunks)):
        running.wait()
        if gen != state["gen"]: return
        state["index"] = i
        last = ""
        for v in ([chosen] if found else candidates):
            state["voice"] = v or "system default"
            print(f"[{i+1}/{len(chunks)}] say -v {v!r} -r {rate}", flush=True)
            rc, err = speak_chunk(chunks[i], v, rate)
            if gen != state["gen"]: return
            if rc == 0: chosen, found = v, True; break
            last = err or f"say exited with code {rc}"
            print("say failed:", last, flush=True)
        else:
            state["error"] = "say failed: " + last
            return

def player(gen, start, voice, rate):
    try: _play(gen, start, voice, rate)
    finally:
        if gen == state["gen"]: state["active"] = False

def build_book(sections):
    """Split sections into speakable chunks; return (chunks, chapter menu with chunk start indexes)."""
    new_chunks, menu = [], []
    for label, t in sections:
        start = len(new_chunks)
        new_chunks.extend(split_chunks(t))
        if len(t) >= 300: menu.append({"label": f"{len(menu)+1}. {label}", "start": start})
    return new_chunks, (menu if len(menu) >= 2 else [])

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def send_json(self, obj, code=200):
        data=json.dumps(obj).encode()
        self.send_response(code);self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data)
    def do_GET(self):
        if self.path=="/":
            data=HTML.encode();self.send_response(200);self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data);return
        if self.path=="/voices":
            self.send_json({"voices":list_voices()});return
        if self.path=="/progress":
            self.send_json({"index":state["index"],"total":len(chunks),"active":state["active"],"error":state["error"]});return
        if self.path.startswith("/preview"):
            q=parse_qs(urlparse(self.path).query)
            try: i=int((q.get("i") or ["0"])[0])
            except ValueError: i=0
            n=len(chunks)
            if n: i=max(0,min(n-1,i))
            self.send_json({"prev":chunks[i-1] if n and i>0 else "",
                            "text":chunks[i] if n else "",
                            "next":chunks[i+1] if n and i+1<n else ""});return
        self.send_json({"error":"Not found"},404)
    def do_POST(self):
        global speech
        if self.path=="/upload":
            try:
                from email.parser import BytesParser
                from email.policy import default
                body=self.rfile.read(int(self.headers.get("Content-Length","0")))
                message=BytesParser(policy=default).parsebytes(
                    b"Content-Type: "+self.headers.get("Content-Type","").encode()+b"\r\nMIME-Version: 1.0\r\n\r\n"+body
                )
                item=next((part for part in message.iter_parts() if part.get_filename()),None)
                if item is None: raise ValueError("No file was received.")
                name=Path(item.get_filename() or "book").name
                suffix=Path(name).suffix.lower()
                if suffix not in (".pdf",".epub"): raise ValueError("Only PDF and EPUB files are supported.")
                uploaded=TEMP/("upload"+suffix)
                uploaded.write_bytes(item.get_payload(decode=True))
                sections=[(l,t.strip()) for l,t in extract(uploaded) if t.strip()]
                if not sections: raise ValueError("No selectable text found. Scanned PDFs need OCR first.")
                stop_speech()
                new_chunks, menu = build_book(sections)
                chunks[:] = new_chunks
                state["index"] = 0
                words = sum(len(t.split()) for _, t in sections)
                print("Extracted", words, "words in", len(chunks), "parts. Preview:", repr(sections[0][1][:200]), flush=True)
                self.send_json({"words":words,"preview":sections[0][1][:120],"parts":len(chunks),"chapters":menu})
            except Exception as e: self.send_json({"error":str(e)},400)
            return
        if self.path in ("/play","/pause","/resume","/stop"):
            try:
                length=int(self.headers.get("Content-Length","0")); data=json.loads(self.rfile.read(length) or b"{}")
                if self.path=="/play":
                    if not chunks: raise ValueError("Load a book first.")
                    stop_speech()
                    state["error"] = None
                    voice=data.get("voice","")
                    rate=max(110,min(260,int(data.get("rate",180))))
                    start=max(0,min(len(chunks)-1,int(data.get("start",0))))
                    gen=state["gen"]; state["index"]=start; state["active"]=True
                    threading.Thread(target=player,args=(gen,start,voice,rate),daemon=True).start()
                    for _ in range(12):                 # watch the first second for an immediate failure
                        time.sleep(0.1)
                        if state["error"]: raise ValueError(state["error"])
                    self.send_json({"ok":True,"voice":state["voice"],"parts":len(chunks)}); return
                elif self.path=="/pause":
                    proc=state["proc"]
                    if not proc or proc.poll() is not None: raise ValueError("Nothing is currently playing.")
                    running.clear(); os.kill(proc.pid,signal.SIGSTOP)
                elif self.path=="/resume":
                    proc=state["proc"]
                    running.set()
                    if proc and proc.poll() is None: os.kill(proc.pid,signal.SIGCONT)
                else:
                    stop_speech()
                self.send_json({"ok":True})
            except Exception as e: self.send_json({"error":str(e)},400)
            return
        self.send_json({"error":"Not found"},404)

if __name__=="__main__":
    print(f"Eddie Reader is running at http://{HOST}:{PORT}")
    print("Press Control-C here to quit.")
    ThreadingHTTPServer((HOST,PORT),Handler).serve_forever()
