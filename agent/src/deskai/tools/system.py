"""Rung 1: direct commands. Launch apps, open folders, manage files, run shell."""

from __future__ import annotations

import difflib
import json
import os
import shutil
import subprocess
import tarfile
import time
import zipfile
from datetime import datetime
from pathlib import Path

from ..config import TRASH_DIR
from ..safety import ensure_allowed, pop_undo, push_undo, resolve
from .base import Result, S, tool

NO_WINDOW = subprocess.CREATE_NO_WINDOW

# -- app index ---------------------------------------------------------------

ALIASES = {
    "file explorer": "explorer.exe", "explorer": "explorer.exe", "files": "explorer.exe",
    "notepad": "notepad.exe", "calculator": "calc.exe", "calc": "calc.exe",
    "paint": "mspaint.exe", "cmd": "cmd.exe", "command prompt": "cmd.exe",
    "powershell": "powershell.exe", "terminal": "wt.exe", "task manager": "taskmgr.exe",
    "settings": "ms-settings:", "control panel": "control.exe",
}

_apps: dict[str, str] | None = None


def _app_index() -> dict[str, str]:
    """Start menu entries (Win32 and Store apps) -> AppUserModelID, via Get-StartApps."""
    global _apps
    if _apps is None:
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"],
                capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW).stdout
            rows = json.loads(out or "[]")
            _apps = {r["Name"].lower(): r["AppID"] for r in (rows if isinstance(rows, list) else [rows])}
        except Exception:  # noqa: BLE001
            _apps = {}
    return _apps


def warm_app_index() -> None:
    _app_index()


def _match_app(name: str) -> tuple[str, str] | None:
    apps = _app_index()
    key = name.lower().strip()
    if key in apps:
        return key, apps[key]
    starts = [n for n in apps if n.startswith(key) or key in n.split()]
    if starts:
        best = min(starts, key=len)
        return best, apps[best]
    close = difflib.get_close_matches(key, apps.keys(), n=1, cutoff=0.6)
    return (close[0], apps[close[0]]) if close else None


@tool("open_app", "Launch an installed application by its everyday name (e.g. 'chrome', 'notepad', "
      "'spotify', 'vs code'). Optional args are passed on the command line.",
      {"name": S("App name"), "args": S("Optional command-line arguments")}, ["name"])
def open_app(name: str, args: str = "") -> str:
    key = name.lower().strip()
    if key in ALIASES and not args:
        os.startfile(ALIASES[key])
        return f"Launched {name}."
    if key in ALIASES:
        subprocess.Popen(f'"{ALIASES[key]}" {args}', creationflags=NO_WINDOW)
        return f"Launched {name} {args}."
    hit = _match_app(name)
    if hit and not args:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{hit[1]}"])
        return f"Launched {hit[0]}."
    exe = shutil.which(key) or shutil.which(key + ".exe")
    if hit and args and Path(hit[1]).suffix.lower() == ".exe":
        exe = hit[1]
    if exe:
        subprocess.Popen(f'"{exe}" {args}'.strip())
        return f"Launched {exe} {args}".strip()
    if hit:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{hit[1]}"])
        return f"Launched {hit[0]} (arguments not supported for this app)."
    raise FileNotFoundError(f"No installed app matches '{name}'. Try list_apps.")


@tool("list_apps", "List installed apps whose names contain a word.", {"contains": S("Filter word")})
def list_apps(contains: str = "") -> str:
    names = sorted(n for n in _app_index() if contains.lower() in n)
    return ", ".join(names[:80]) or "No matches."


@tool("open_path", "Open a folder in File Explorer or a file in its default app. Accepts "
      "'downloads', 'desktop', '~/x' or full paths.", {"path": S("Folder or file")}, ["path"])
def open_path(path: str) -> str:
    p = resolve(path)
    if not p.exists():
        raise FileNotFoundError(f"{p} does not exist.")
    os.startfile(p)
    return f"Opened {p}."


@tool("open_url", "Open a URL in the default browser (use browser_* tools to control Chrome).",
      {"url": S("URL")}, ["url"])
def open_url(url: str) -> str:
    if "://" not in url:
        url = "https://" + url
    os.startfile(url)
    return f"Opened {url}."


def _fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f}{unit}"
        n /= 1024
    return f"{n:.1f}TB"


@tool("list_dir", "List a folder, newest first. Use this to find 'that zip' or 'the latest file'.",
      {"path": S("Folder"), "pattern": S("Glob like *.zip"), "limit": S("Max entries", "integer")},
      ["path"])
def list_dir(path: str, pattern: str = "*", limit: int = 40) -> str:
    p = resolve(path)
    entries = sorted(p.glob(pattern), key=lambda e: e.stat().st_mtime, reverse=True)[:limit]
    lines = []
    for e in entries:
        st = e.stat()
        when = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
        kind = "dir " if e.is_dir() else _fmt_size(st.st_size)
        lines.append(f"{when}  {kind:>7}  {e.name}")
    return f"{p}\n" + ("\n".join(lines) or "(empty)")


@tool("find_files", "Search for files by name under a folder (recursive).",
      {"query": S("Part of the file name"), "folder": S("Where to search, default home")}, ["query"])
def find_files(query: str, folder: str = "home") -> str:
    root = resolve(folder)
    hits: list[str] = []
    q = query.lower()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in {"node_modules", "AppData"}]
        for f in filenames:
            if q in f.lower():
                hits.append(os.path.join(dirpath, f))
                if len(hits) >= 30:
                    return "\n".join(hits)
    return "\n".join(hits) or "No files found."


# -- file changes (allowlisted, undoable) ------------------------------------

def _safe_members(names: list[str], dest: Path) -> None:
    for n in names:
        target = (dest / n).resolve()
        if dest.resolve() not in target.parents and target != dest.resolve():
            raise PermissionError(f"Archive entry escapes the folder: {n}")


@tool("extract_archive", "Extract a .zip, .tar, .tar.gz (or .7z/.rar if 7-Zip is installed). "
      "Default destination is a folder named after the archive next to it.",
      {"path": S("Archive file"), "dest": S("Destination folder")}, ["path"])
def extract_archive(path: str, dest: str = "") -> str:
    src = ensure_allowed(resolve(path))
    out = ensure_allowed(resolve(dest)) if dest else src.with_name(src.name.split(".")[0])
    created = not out.exists()
    out.mkdir(parents=True, exist_ok=True)
    name = src.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(src) as z:
            _safe_members(z.namelist(), out)
            z.extractall(out)
    elif ".tar" in name or name.endswith((".tgz", ".tbz2")):
        with tarfile.open(src) as t:
            t.extractall(out, filter="data")
    else:
        seven = shutil.which("7z") or r"C:\Program Files\7-Zip\7z.exe"
        if not Path(seven).exists():
            raise RuntimeError("This archive type needs 7-Zip, which is not installed.")
        subprocess.run([seven, "x", str(src), f"-o{out}", "-y"], check=True,
                       capture_output=True, creationflags=NO_WINDOW)
    count = sum(1 for _ in out.rglob("*"))
    if created:
        push_undo(f"extract {src.name}", lambda: (shutil.rmtree(out, ignore_errors=True), "Removed the extracted folder.")[1])
    return f"Extracted {count} items to {out}."


def _overwrite_q(args: dict) -> str | None:
    dst = resolve(args.get("dest", ""))
    return f"{dst.name} already exists. Overwrite it?" if dst.exists() and dst.is_file() else None


@tool("move_path", "Move or rename a file or folder.", {"src": S("Source"), "dest": S("Destination")},
      ["src", "dest"], risk=_overwrite_q)
def move_path(src: str, dest: str) -> str:
    s, d = ensure_allowed(resolve(src)), ensure_allowed(resolve(dest))
    if d.is_dir():
        d = d / s.name
    shutil.move(str(s), str(d))
    push_undo(f"move {s.name}", lambda: (shutil.move(str(d), str(s)), f"Moved it back to {s}.")[1])
    return f"Moved to {d}."


@tool("copy_path", "Copy a file or folder.", {"src": S("Source"), "dest": S("Destination")},
      ["src", "dest"], risk=_overwrite_q)
def copy_path(src: str, dest: str) -> str:
    s, d = ensure_allowed(resolve(src)), ensure_allowed(resolve(dest))
    if d.is_dir():
        d = d / s.name
    shutil.copytree(s, d) if s.is_dir() else shutil.copy2(s, d)
    push_undo(f"copy {s.name}", lambda: (shutil.rmtree(d) if d.is_dir() else d.unlink(), "Removed the copy.")[1])
    return f"Copied to {d}."


@tool("delete_paths", "Delete files or folders. They go to Deskai's trash and can be undone.",
      {"paths": S("Paths to delete", "array", items={"type": "string"})}, ["paths"],
      risk=lambda a: f"Delete {len(a['paths'])} item{'s' if len(a['paths']) != 1 else ''}"
                     f" ({', '.join(Path(p).name for p in a['paths'][:3])})?")
def delete_paths(paths: list[str]) -> str:
    batch = TRASH_DIR / time.strftime("%Y%m%d-%H%M%S")
    moved: list[tuple[Path, Path]] = []
    for raw in paths:
        p = ensure_allowed(resolve(raw))
        target = batch / str(len(moved)) / p.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), str(target))
        moved.append((p, target))

    def restore() -> str:
        for orig, t in moved:
            shutil.move(str(t), str(orig))
        return f"Restored {len(moved)} item(s)."
    push_undo(f"delete {len(moved)} item(s)", restore)
    return f"Deleted {len(moved)} item(s)."


@tool("create_folder", "Create a folder.", {"path": S("Folder")}, ["path"])
def create_folder(path: str) -> str:
    p = ensure_allowed(resolve(path))
    p.mkdir(parents=True, exist_ok=True)
    push_undo(f"create {p.name}", lambda: (p.rmdir() if not any(p.iterdir()) else None, "Removed the folder if empty.")[1])
    return f"Created {p}."


@tool("write_text_file", "Create or overwrite a text file.",
      {"path": S("File"), "content": S("Text")}, ["path", "content"],
      risk=lambda a: f"Overwrite {resolve(a['path']).name}?" if resolve(a["path"]).exists() else None)
def write_text_file(path: str, content: str) -> str:
    p = ensure_allowed(resolve(path))
    before = p.read_bytes() if p.exists() else None
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    push_undo(f"write {p.name}", lambda: (p.write_bytes(before) if before is not None else p.unlink(), "Restored the file.")[1])
    return f"Wrote {len(content)} chars to {p}."


@tool("read_text_file", "Read a text file (first 8000 chars).", {"path": S("File")}, ["path"])
def read_text_file(path: str) -> Result:
    p = resolve(path)
    return Result(p.read_text(encoding="utf-8", errors="replace")[:8000], untrusted=True)


@tool("undo_last", "Undo the most recent reversible file action (move, copy, delete, extract, write).")
def undo_last() -> str:
    return pop_undo()


@tool("run_powershell", "Run a PowerShell command and return its output. Use only when no other "
      "tool fits. Always needs the user's yes.", {"command": S("PowerShell command")}, ["command"],
      risk="Run this PowerShell command? {command}")
def run_powershell(command: str) -> Result:
    proc = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True,
                          text=True, timeout=120, creationflags=NO_WINDOW)
    out = (proc.stdout + proc.stderr).strip()[:6000]
    return Result(f"exit {proc.returncode}\n{out}", untrusted=True)


@tool("get_clipboard", "Read the clipboard text.")
def get_clipboard() -> Result:
    import win32clipboard
    win32clipboard.OpenClipboard()
    try:
        data = win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT)
    except TypeError:
        data = ""
    finally:
        win32clipboard.CloseClipboard()
    return Result(str(data)[:8000], untrusted=True)


@tool("set_clipboard", "Put text on the clipboard.", {"text": S("Text")}, ["text"])
def set_clipboard(text: str) -> str:
    import win32clipboard
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()
    return "Copied to clipboard."
