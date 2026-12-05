"""The status app. status.html in the queue folder (what's running, waiting, done, skipped and failed) is a static
page the queue rewrites at every event; the browser reloads it every 30 seconds. `e2a serve` serves it with the
controls, and renders History, Scanner, Settings and Help on request."""
import json
import os
from datetime import datetime
from html import escape
from urllib.parse import quote
from pathlib import Path

from e2a import power
from e2a.voice import CLEAN

BOOKS = {".epub", ".pdf"}
OUTCOMES = {"installed", "skipped", "failed", "crashed", "waiting", "aligned", "align failed"}
ORDER = "order.txt"   # the Waiting order after Move up

CSS = """
:root { --bg: #fbfaf7; --fg: #1f1d1a; --muted: #6d675e; --line: #e4dfd6; --ok: #2f7a4a; --warn: #9a6a00;
        --bad: #b3261e; --card: #ffffff; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #171614; --fg: #ece8e1; --muted: #a39d92; --line: #34312c; --ok: #6cc28c; --warn: #e0b54a;
          --bad: #f08a80; --card: #201f1c; } }
body { margin: 0; background: var(--bg); color: var(--fg); font: 15px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width: 860px; margin: 0 auto; padding: 24px 16px 48px; }
h1 { font-size: 20px; margin: 0 0 4px; } h2 { font-size: 15px; margin: 28px 0 8px; color: var(--muted);
  text-transform: uppercase; letter-spacing: .04em; }
.meta { color: var(--muted); font-size: 13px; }
.now { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; }
.now b { font-size: 16px; } .idle { color: var(--muted); }
ul { list-style: none; margin: 0; padding: 0; border-top: 1px solid var(--line); }
li { padding: 8px 2px; border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
li small { display: block; color: var(--muted); }
.ok { color: var(--ok); } .warn { color: var(--warn); } .bad { color: var(--bad); }
form { margin: 10px 0 0; } button { font: inherit; padding: 6px 16px; border-radius: 8px; border: 1px solid var(--line);
  background: var(--card); color: var(--fg); cursor: pointer; } .paused { opacity: .6; }
pre { background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 10px 12px;
  font: 12px/1.5 ui-monospace, Consolas, monospace; white-space: pre-wrap; overflow-wrap: anywhere; margin: 0; }
nav { display: flex; gap: 16px; margin: 0 0 18px; flex-wrap: wrap; } nav a { color: var(--muted); text-decoration: none; }
nav a[aria-current] { color: var(--fg); font-weight: 600; } a { color: inherit; }
form.inline { display: inline; margin: 0; } .controls { margin: 10px 0 0; } .controls form { margin-right: 6px; }
li button { padding: 2px 10px; font-size: 13px; margin-left: 8px; }
.seg { margin: 10px 0 0; } .seg button { margin-left: 4px; } .seg button.on { border-color: var(--fg); font-weight: 600; }
table { border-collapse: collapse; width: 100%; font-size: 14px; } th, td { text-align: left; padding: 6px 8px;
  border-bottom: 1px solid var(--line); vertical-align: top; overflow-wrap: anywhere; } th { color: var(--muted); }
input[type=search], textarea, input[type=email] { box-sizing: border-box; width: 100%; font: inherit; padding: 6px 8px;
  border: 1px solid var(--line); border-radius: 8px; background: var(--card); color: var(--fg); }
input[type=search] { margin: 12px 0; } input[type=number] { width: 5em; font: inherit; }
.settings label { display: block; margin: 0 0 14px; } .settings textarea { margin-top: 4px; }
fieldset { border: 1px solid var(--line); border-radius: 8px; margin: 0 0 14px; } fieldset label { display: inline-block; margin-right: 18px; }
.file input { font-size: 13px; } .file { margin-left: 8px; font-size: 13px; }
td:nth-child(1), td:nth-child(3), td:nth-child(4), th { white-space: nowrap; } td:nth-child(2) { min-width: 14em; }
@media (max-width: 600px) { td:nth-child(5), th:nth-child(5) { display: none; } }
"""


def _events(log: Path) -> list[tuple[str, str, str, str]]:
    """(time, event, file, detail) per queue.log line."""
    out = []
    if log.exists():
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split("  ", 3)
            out.append(tuple(parts + [""] * (4 - len(parts))))
    return out


def _items(folder: Path, events, outcome: set[str], css: str) -> str:
    when = {f: (t, e, d) for t, e, f, d in events if e in outcome}
    files = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in BOOKS),
                   key=lambda p: p.stat().st_mtime, reverse=True) if folder.exists() else []
    if not files:
        return '<p class="idle">None.</p>'
    rows = []
    for p in files[:50]:
        t, _, d = when.get(p.name, ("", "", ""))
        note = p.with_name(p.name + ".txt")
        reason = note.read_text(encoding="utf-8", errors="replace").splitlines()[0] if note.exists() else d
        retry = " " + _button("/retry", "Retry", {"from": folder.name, "name": p.name}) if folder.name != "done" else ""
        rows.append(f'<li><span class="{css}">{escape(p.name)}</span>{retry}<small>{escape(t.replace("T", " "))}'
                    f'{" · " if t and reason else ""}{escape(reason)}</small></li>')
    return "<ul>" + "".join(rows) + "</ul>"


BUSY = ' onsubmit="this.querySelector(&#39;button&#39;).textContent=&#39;Fetching... up to a minute&#39;"'


def _voices(root: Path, mode: str) -> str:
    """Books in the inbox waiting on the owner's ear: the clip, where it came from, and Approve / Try next / George."""
    cards = []
    for wd in sorted(p for p in (root / "work").glob("*") if p.is_dir()) if (root / "work").exists() else []:
        try:
            v = json.loads((wd / "voice.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not (root / "inbox" / v.get("file", "")).is_file():
            continue   # moved, deleted or already rendered
        state, n = v.get("state"), quote(wd.name)
        if state in ("pending", "none"):
            src = (v["candidates"][v["index"]] if v.get("source") == "search" and v["index"] < len(v.get("candidates", []))
                   else None)
            where = (f'<small><a href="{escape(src["url"])}">{escape(src["title"])}</a> · {escape(src["channel"])}</small>'
                     if src else "<small>your own clip</small>" if state == "pending" else "")
            player = f'<audio controls src="work/{n}/voice.wav?v={escape(v.get("clip") or "")}"></audio>' if state == "pending" else ""
            note = f'<small class="warn">{escape(v["error"])}</small>' if v.get("error") else ""
            q = v.get("quality") if state == "pending" else None
            if q is not None:   # the same CLEAN line the lookup uses to pass over noisy recordings
                note += (f'<small>clip quality {q:.0f} dB: clean</small>' if q >= CLEAN else
                         f'<small class="warn">clip quality {q:.0f} dB: music or noise in the pauses</small>')
            buttons = "".join(f'<form method="post" action="/voice/{n}/{a}" style="display:inline"{BUSY}><button>{label}</button></form> '
                              for a, label in (("approve", "Approve"), ("next", "Try next"), ("george", "Use George"))
                              if state == "pending" or a == "george")
            link = (f'<form method="post" action="/voice/{n}/link"{BUSY}><input name="url" type="url" required '
                    f'placeholder="Paste a YouTube link of the author speaking" style="width:70%"> <button>Use this video</button></form>')
            body = f"{where}{note}{player}<div>{buttons}</div>{link}"
        else:
            continue
        cards.append(f'<li>{escape(v["file"])}<small>voice of {escape(v.get("author") or "unknown author")}</small>{body}</li>')
    return "<ul>" + "".join(cards) + "</ul>" if cards else '<p class="idle">Nothing to listen to.</p>'


def _born(p: Path) -> float:
    st = p.stat()
    return getattr(st, "st_birthtime", st.st_ctime)   # a copy keeps the old mtime; creation time is when it landed


def waiting(root: Path) -> list[Path]:
    """Inbox books in the order the queue takes them: the owner's Move up order, then oldest dropped first."""
    inbox = Path(root) / "inbox"
    if not inbox.exists():
        return []
    try:
        rank = {n: i for i, n in enumerate((Path(root) / ORDER).read_text(encoding="utf-8").splitlines())}
    except OSError:
        rank = {}
    books = [p for p in inbox.iterdir() if p.is_file() and p.suffix.lower() in BOOKS]
    return sorted(books, key=lambda p: (rank.get(p.name, len(rank)), _born(p)))


def current(root: Path, events=None) -> list[str] | None:
    """[file, started, last chapter line] of the book a live run is on, or None."""
    cur = None
    for t, e, f, d in events if events is not None else _events(Path(root) / "queue.log"):
        if e == "picked up":
            cur = [f, t, ""]
        elif cur and f == cur[0] and e == "chapter":
            cur[2] = d
        elif cur and f == cur[0] and (e in OUTCOMES or e == "setup problem"):
            cur = None
    return cur if cur and (Path(root) / "queue.lock").exists() else None   # no lock: that run is gone


NAV = (("/", "Queue"), ("/history", "History"), ("/scanner", "Scanner"), ("/settings", "Settings"), ("/help", "Help"))


def page(title: str, body: str, here: str, refresh: bool = False) -> str:
    nav = " ".join(f'<a href="{h}"{" aria-current=page" if h == here else ""}>{n}</a>' for h, n in NAV)
    meta = '<meta http-equiv="refresh" content="30">' if refresh else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
{meta}<title>{escape(title)}</title><style>{CSS}</style></head>
<body><main><nav>{nav}</nav>
{body}
</main></body></html>
"""


def _button(action: str, label: str, fields: dict | None = None, confirm: str | None = None) -> str:
    hidden = "".join(f'<input type="hidden" name="{k}" value="{escape(v)}">' for k, v in (fields or {}).items())
    ask = f' onsubmit="return confirm({escape(json.dumps(confirm))})"' if confirm else ""   # JS string, then HTML
    return f'<form method="post" action="{action}" class="inline"{ask}>{hidden}<button>{label}</button></form>'


def _speed(mode: str) -> str:
    s, until = power.speed(datetime.now())
    label = {"full": f"Full speed until {until:%H:%M}" if until else "", "gentle":
             f"Gentle until {until:%H:%M}" if until else ""}.get(s, f"Auto: {mode} mode now")
    buttons = "".join(f'<button name="speed" value="{v}"{" class=on" if v == s else ""}>{n}</button>'
                      for v, n in (("auto", "Auto"), ("full", "Full speed"), ("gentle", "Gentle")))
    return f'<form method="post" action="/speed" class="seg">Speed {buttons} <span class="meta">{escape(label)}</span></form>'


def write_status(root: Path, mode: str) -> None:
    root = Path(root)
    events = _events(root / "queue.log")
    books = waiting(root)
    cur = current(root, events)
    paused = (root / "paused").exists()
    if cur:
        now = (f'<div class="now"><b>{escape(cur[0])}</b><br>{escape(cur[2] or "Preparing")}'
               f'<div class="meta">started {escape(cur[1].replace("T", " "))} · {escape(mode)} mode</div></div>')
    else:
        now = f'<div class="now idle">Idle · {escape(mode)} mode · the next check runs within 15 minutes</div>'
    rest = [p for p in books if not (cur and p.name == cur[0])]
    queued = ("<ul>" + "".join(f'<li>{escape(p.name)}{"" if i == 0 else " " + _button("/up", "Move up", {"name": p.name})}'
                               f'<small>{p.stat().st_size / 2**20:.1f} MB</small></li>' for i, p in enumerate(rest))
              + "</ul>" if rest else '<p class="idle">Inbox empty.</p>')
    if paused:
        now = now.replace('class="now', 'class="now paused', 1)
        controls = ('<form method="post" action="/resume" class="inline"><button>Resume</button></form> '
                    f'<span class="warn">Paused since {escape((root / "paused").read_text(encoding="utf-8").replace("T", " "))}'
                    '; nothing new starts and any running book is suspended</span>')
    else:
        controls = _button("/pause", "Pause")
    if cur:
        controls += " " + _button("/skip", "Skip this book", {"name": cur[0]},
                                  confirm=f"Skip {cur[0]}? Retry brings it back later.")
    elif not paused:
        controls += " " + _button("/run", "Run now")
    recent = "\n".join("  ".join(x for x in ev if x) for ev in events[-30:])

    body = f"""<h1>Audiobook queue</h1><div class="meta">{escape(str(root))} · refreshes every 30 seconds</div>
<h2>Now</h2>{now}<div class="controls">{controls}</div>{_speed(mode)}
<h2>Needs your ear</h2>{_voices(root, mode)}
<h2>Waiting</h2>{queued}
<h2>Done</h2>{_items(root / "done", events, {"installed"}, "ok")}
<h2>Skipped</h2>{_items(root / "skipped", events, {"skipped"}, "warn")}
<h2>Failed</h2>{_items(root / "failed", events, {"failed", "crashed"}, "bad")}
<h2>Recent activity</h2><pre>{escape(recent) or "Nothing yet."}</pre>"""
    tmp = root / "status.html.tmp"
    tmp.write_text(page("Audiobook Queue", body, "/", refresh=True), encoding="utf-8")
    os.replace(tmp, root / "status.html")   # never a half-written page in the browser


FINAL = {"installed", "skipped", "failed", "crashed", "aligned", "align failed"}


def _took(a: str | None, b: str) -> str:
    try:
        m = int((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() // 60)
    except (TypeError, ValueError):
        return ""
    return f"{m // 60}h {m % 60}m" if m >= 60 else f"{m}m"


def history_page(root: Path) -> str:
    started, rows = {}, []
    for t, e, f, d in _events(Path(root) / "queue.log"):
        if e == "picked up":
            started[f] = t
        elif e in FINAL:
            rows.append((t, f, e, _took(started.pop(f, None), t), d))
    css = {"installed": "ok", "aligned": "ok", "skipped": "warn"}
    body = "".join(f'<tr><td>{escape(t[:16].replace("T", " "))}</td><td>{escape(f)}</td>'
                   f'<td class="{css.get(e, "bad")}">{escape(e)}</td><td>{took}</td><td>{escape(d)}</td></tr>'
                   for t, f, e, took, d in reversed(rows))
    table = (f'<input type="search" placeholder="Filter: a title, installed, failed, a date..." oninput="'
             "for (const r of document.querySelectorAll('tbody tr')) r.hidden = !r.textContent.toLowerCase()"
             '.includes(this.value.toLowerCase())">'
             f'<table><thead><tr><th>Finished</th><th>Book</th><th>Result</th><th>Took</th><th>Details</th></tr></thead>'
             f'<tbody>{body}</tbody></table>' if rows else '<p class="idle">Nothing has finished yet.</p>')
    return page("Queue History", f'<h1>History</h1><div class="meta">{len(rows)} finished runs, newest first. '
                f'The raw log is <a href="/queue.log">queue.log</a>.</div>{table}', "/history")


HELP = """<h1>Help</h1>
<h2>How the queue works</h2>
<p>Drop an EPUB or PDF in the <b>inbox</b> folder (or a drop folder from Settings). Every 15 minutes the queue takes the
next book, checks the library for a copy read by a real narrator (if there is one, the book is skipped and that
recording is never touched), finds a voice, narrates it, builds the m4b and installs it with a read-along EPUB.</p>
<h2>Queue page</h2>
<ul><li><b>Pause</b> stops anything new from starting and suspends the running book where it is, helpers included.
<b>Resume</b> carries on.</li>
<li><b>Run now</b> starts the next book instead of waiting for the 15-minute check.</li>
<li><b>Skip this book</b> stops the running book and moves it to Skipped. The narration done so far is kept, so
<b>Retry</b> later carries on from where it stopped.</li>
<li><b>Retry</b> puts a skipped or failed book back in the inbox. A book skipped for a real narrator is skipped again.</li>
<li><b>Move up</b> changes the order of the Waiting list.</li></ul>
<h2>Speed</h2>
<p><b>Auto</b> follows the schedule in Settings: full speed at night, gentle by day so the PC stays responsive.
<b>Full speed</b> runs flat out now, for when you know you won't be using the PC. <b>Gentle</b> keeps it quiet at
night. Either one lasts until the next scheduled switch, then Auto takes over again. It takes effect within a few
seconds, even in the middle of a book.</p>
<h2>Scanner</h2>
<p>Lists every audiobook in the library folders. <b>Has read-along</b>: done. <b>Has an EPUB</b>: click Align and
the queue aligns the EPUB to the recording (a few minutes per book, before the next book in the inbox).
<b>Needs an EPUB</b>: upload one and it is aligned. Alignment never changes the audio; the folder's plain EPUB is
replaced by the read-along one (the plain one is kept beside it as .epub.orig). Read-along plays in Absorb. The read-along EPUB carries its own copy of the
recording, so each aligned book takes about twice its audio size in the library, and aligning needs that much free
space on the queue drive while it runs.</p>
<h2>Settings</h2>
<p><b>Library folders</b>: the first gets new audiobooks; every one is checked for real narrators and scanned.
<b>Drop folders</b>: books saved there are moved into the inbox (a file whose name is already in the inbox waits).
Night hours and thread counts set the speed schedule. The status page port and the queue folder are set when the
scheduled tasks are installed (<code>scripts/install-queue-task.ps1</code>).</p>
<h2>Files</h2>
<p>The queue folder holds <code>inbox</code>, <code>done</code>, <code>skipped</code>, <code>failed</code> (each with
a note saying why), <code>work</code> (narration in progress), <code>queue.log</code> and <code>settings.json</code>.</p>"""


def help_page() -> str:
    return page("Queue Help", HELP, "/help")


def settings_page(s: dict, errors: list[str] = (), saved: bool = False) -> str:
    v = lambda x: escape(str(x))
    note = ('<p class="ok">Saved. The queue uses it from its next book; the speed schedule applies within a chunk.</p>'
            if saved else "")
    if errors:
        note = '<ul class="bad">' + "".join(f"<li>{escape(e)}</li>" for e in errors) + "</ul><p>Nothing was saved.</p>"
    body = f"""<h1>Settings</h1>{note}
<form method="post" action="/settings" class="settings">
<label>Library folders, one per line. The first one gets new audiobooks.
<textarea name="libraries" rows="3">{v(chr(10).join(s["libraries"]))}</textarea></label>
<label>Drop folders, one per line. EPUBs and PDFs saved there are moved into the inbox.
<textarea name="watch" rows="3">{v(chr(10).join(s["watch"]))}</textarea></label>
<fieldset><legend>Night: full speed</legend>
<label>Starts at hour <input name="night_start" type="number" min="0" max="23" value="{v(s["night"][0])}"></label>
<label>Ends at hour <input name="night_end" type="number" min="0" max="23" value="{v(s["night"][1])}"></label>
<label>Threads at night <input name="threads_night" type="number" min="1" value="{v(s["threads"]["night"])}"></label>
<label>Threads by day <input name="threads_day" type="number" min="1" value="{v(s["threads"]["day"])}"></label>
</fieldset>
<label>Email summaries to <input name="email" type="email" value="{v(s["email"])}"></label>
<button>Save</button></form>"""
    return page("Queue Settings", body, "/settings")


UPLOAD_JS = """<script>
async function upload(id, input) {
  const f = input.files[0]; if (!f) return;
  input.disabled = true; input.nextElementSibling.textContent = "Uploading...";
  const r = await fetch("/upload?id=" + id, {method: "POST", body: f});
  if (r.ok) location.reload(); else { input.disabled = false; input.nextElementSibling.textContent = await r.text(); }
}
</script>"""


def scanner_page(root: Path, books: list[dict]) -> str:
    events = _events(Path(root) / "queue.log")
    last = {f: (e, d) for t, e, f, d in events if e in ("aligned", "align failed")}

    def row(b):
        e, d = last.get(b["label"], ("", ""))
        why = f'<small class="bad">last try: {escape(d)}</small>' if e == "align failed" and b["state"] != "done" else ""
        if b["queued"]:
            act = '<span class="meta">Queued</span>'
        elif b["state"] == "ready":
            act = _button("/align", "Align", {"id": b["id"]})
        elif b["state"] == "needs":
            act = (f'<label class="file">Upload EPUB <input type="file" accept=".epub" '
                   f'onchange="upload(&#39;{b["id"]}&#39;, this)"><span class="meta"></span></label>')
        else:
            act = ""
        clone = b["ai"].partition("clone of ")[2].rstrip(")")
        voice = (f" · voice: {escape(clone)} (AI clone)" if clone else
                 ' · <span class="warn">AI George: needs a cloned voice</span>' if b["ai"] else "")
        return (f'<li>{escape(b["title"])} {act}<small>{escape(b["author"] or "")} · {b["mb"]:.0f} MB'
                f'{voice}</small>{why}</li>')

    groups = [("done", "Has read-along"), ("ready", "Has an EPUB"), ("needs", "Needs an EPUB")]
    counts = " · ".join(f"{sum(b['state'] == k for b in books)} {n.lower()}" for k, n in groups)
    body = [f'<h1>Scanner</h1><div class="meta">{len(books)} audiobooks · {counts}</div>']
    if any(b["state"] == "ready" and not b["queued"] for b in books):
        body.append(_button("/align-all", "Align every book that has an EPUB"))
    for k, n in groups:
        rows = [row(b) for b in books if b["state"] == k]
        body.append(f'<h2>{n} ({len(rows)})</h2>' + ("<ul>" + "".join(rows) + "</ul>" if rows else
                                                       '<p class="idle">None.</p>'))
    return page("Library Scanner", "".join(body) + UPLOAD_JS, "/scanner")
