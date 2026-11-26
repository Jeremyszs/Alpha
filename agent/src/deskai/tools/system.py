"""Rung 1: direct commands. Launch apps, open folders, manage files, run shell."""

from __future__ import annotations

import ctypes
import difflib
import errno
import fnmatch
import json
import ntpath
import os
import re
import shutil
import subprocess
import tarfile
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from ..config import TRASH_DIR, settings
from ..processes import registry as process_registry
from ..safety import (
    ensure_allowed,
    has_risky_extension,
    is_allowed,
    is_private_part,
    pop_undo,
    protect_approvals,
    push_undo,
    readable_text_path,
    resolve,
)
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

_INTERPRETERS = frozenset({
    "cmd", "powershell", "pwsh", "wt", "mshta", "wscript", "cscript", "regsvr32",
    "bash", "sh", "wsl", "python", "pythonw", "py", "node", "perl", "ruby",
    "windows terminal", "windows powershell", "powershell ise", "powershell_ise",
})

_apps: dict[str, str] | None = None


def _app_index() -> dict[str, str]:
    """Start menu entries (Win32 and Store apps) -> AppUserModelID, via Get-StartApps."""
    global _apps
    if _apps is None:
        try:
            out = subprocess.run(
                [_windows_exe("powershell.exe"), "-NoProfile", "-Command",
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


def _is_interpreter(target: str) -> bool:
    name = ntpath.basename(target.strip().strip('"')).rstrip(" .").casefold()
    return (name.removesuffix(".exe").removesuffix(".com") in _INTERPRETERS
            or name.startswith(("microsoft.windowsterminal_", "microsoft.powershell_",
                                "microsoft.windows.powershell", "microsoft.windows.commandprompt",
                                "windows powershell (")))


def _app_launch_q(args: dict) -> str | None:
    name = args["name"]
    key = name.lower().strip()
    alias = ALIASES.get(key)
    supplied = args.get("args", "")
    if (alias and _is_interpreter(alias)) or _is_interpreter(key):
        ignore = " Arguments will be ignored." if supplied and alias else ""
        details = f" with arguments {supplied!r}" if supplied and not alias else ""
        return f"Launch the shell or interpreter {name!r}{details}?{ignore}"
    if supplied:
        if alias and alias.endswith(":"):
            return f"Launch {name!r}? Arguments will be ignored."
        return f"Launch {name!r} with arguments {supplied!r}?"
    if not alias:
        hit = _match_app(name)
        if hit and any(_is_interpreter(part) for part in hit):
            return f"Launch the shell or interpreter {hit[0]!r}?"
        lookup = name.strip().strip('"')
        if not hit and (exe := shutil.which(lookup) or shutil.which(lookup + ".exe")):
            if _is_interpreter(exe) or _is_interpreter(str(Path(exe).resolve())):
                return f"Launch the shell or interpreter {exe!r}?"
    return None


def _split_app_args(args: str) -> list[str]:
    if not args:
        return []
    if "\0" in args:
        raise ValueError("App arguments cannot contain a NUL character.")
    # Let Windows parse the arguments, with a dummy argv[0] because it is parsed differently.
    argv_type = ctypes.POINTER(ctypes.c_wchar_p)
    split = ctypes.windll.shell32.CommandLineToArgvW
    split.argtypes = (ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int))
    split.restype = argv_type
    free = ctypes.windll.kernel32.LocalFree
    free.argtypes = (ctypes.c_void_p,)
    free.restype = ctypes.c_void_p
    count = ctypes.c_int()
    argv = split("deskai " + args, ctypes.byref(count))
    if not argv:
        raise ctypes.WinError()
    try:
        return argv[1:count.value]
    finally:
        free(argv)


def _windows_exe(name: str) -> str:
    root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    if name == "explorer.exe":
        return str(root / name)
    system32 = root / "System32"
    if name == "powershell.exe":
        return str(system32 / "WindowsPowerShell" / "v1.0" / name)
    return str(system32 / name)


def _launch_exe(exe: str, args: str, **options) -> None:
    # CreateProcess can dispatch batch files via cmd even when shell=False.
    if ntpath.splitext(exe.rstrip(" ."))[1].lower() not in {".exe", ".com"}:
        raise ValueError("Only native .exe and .com programs can be launched by open_app.")
    subprocess.Popen([exe, *_split_app_args(args)], executable=exe, shell=False, **options)


def _start_menu_app(app_id: str) -> None:
    explorer = _windows_exe("explorer.exe")
    subprocess.Popen([explorer, f"shell:AppsFolder\\{app_id}"], executable=explorer, shell=False)


@tool("open_app", "Launch an installed application by its everyday name (e.g. 'chrome', 'notepad', "
      "'spotify', 'vs code'). Optional args are passed to native apps, not shell aliases.",
      {"name": S("App name"), "args": S("Optional command-line arguments")}, ["name"],
      risk=_app_launch_q)
def open_app(name: str, args: str = "") -> str:
    key = name.lower().strip()
    if key in ALIASES:
        target = ALIASES[key]
        if target.endswith(":"):
            os.startfile(target)
            args = ""
        else:
            if _is_interpreter(target):
                args = ""
            # Windows Terminal is a Store app alias; the other programs are Windows built-ins.
            exe = shutil.which(target) if target == "wt.exe" else _windows_exe(target)
            if not exe:
                raise FileNotFoundError(f"No installed app matches '{name}'. Try list_apps.")
            options = {"creationflags": NO_WINDOW} if args else {}
            if target in {"cmd.exe", "powershell.exe"} and os.name == "nt":
                options["creationflags"] = subprocess.CREATE_NEW_CONSOLE
            _launch_exe(exe, args, **options)
        return f"Launched {name} {args}".rstrip() + "."
    hit = _match_app(name)
    if hit and not args:
        _start_menu_app(hit[1])
        return f"Launched {hit[0]}."
    lookup = name.strip().strip('"')
    exe = shutil.which(lookup) or shutil.which(lookup + ".exe")
    if hit and args and ntpath.isabs(hit[1]) and ntpath.splitext(hit[1])[1].lower() == ".exe":
        exe = hit[1]
    if exe and (not hit or ntpath.splitext(exe)[1].lower() in {".exe", ".com"}):
        _launch_exe(exe, args)
        return f"Launched {exe} {args}".strip()
    if hit:
        _start_menu_app(hit[1])
        return f"Launched {hit[0]} (arguments not supported for this app)."
    raise FileNotFoundError(f"No installed app matches '{name}'. Try list_apps.")


@tool("list_apps", "List installed apps whose names contain a word.", {"contains": S("Filter word")})
def list_apps(contains: str = "") -> str:
    names = sorted(n for n in _app_index() if contains.lower() in n)
    return ", ".join(names[:80]) or "No matches."


def _runnable_path(path: Path) -> bool:
    return has_risky_extension(path) or has_risky_extension(path.resolve())


def _open_path_q(args: dict) -> str | None:
    path = resolve(args["path"], canonical=False)
    if _runnable_path(path):
        return f"Open {path}? It may run code."
    return None


@tool("open_path", "Open a folder in File Explorer or a file in its default app. Accepts "
      "'downloads', 'desktop', '~/x' or full paths.", {"path": S("Folder or file")}, ["path"],
      risk=_open_path_q)
def open_path(path: str) -> str:
    p = resolve(path)
    if not p.exists():
        raise FileNotFoundError(f"{p} does not exist.")
    os.startfile(p)
    return f"Opened {p}."


def _url_target(url: str) -> tuple[str, str]:
    target = url.strip()
    if not target or any(ord(c) < 32 or ord(c) == 127 for c in target):
        raise ValueError("Enter a URL without control characters.")
    # A plain host or host:port is shorthand for HTTPS, not an OS protocol handler.
    parsed = urlsplit(target)
    if not parsed.scheme or re.match(r"(?:localhost|[a-z0-9.-]+\.[a-z0-9.-]+):[0-9]+(?:[/?#]|$)", target, re.I):
        target = "https:" + target if target.startswith("//") else "https://" + target
        parsed = urlsplit(target)
    if parsed.scheme in {"http", "https"} and (not parsed.hostname or "\\" in parsed.netloc):
        raise ValueError("An HTTP(S) URL needs a valid host.")
    return target, parsed.scheme


def _open_url_q(args: dict) -> str | None:
    target, scheme = _url_target(args["url"])
    if scheme not in {"http", "https"}:
        return f"Open {target!r} using the {scheme!r} protocol handler?"
    return None


@tool("open_url", "Open a URL in the default browser (use browser_* tools to control Chrome).",
      {"url": S("URL")}, ["url"], risk=_open_url_q, group="browser")
def open_url(url: str) -> str:
    target, _ = _url_target(url)
    os.startfile(target)
    return f"Opened {target}."


def _fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f}{unit}"
        n /= 1024
    return f"{n:.1f}TB"


@tool("list_dir", "List a folder, newest first. Use this to find 'that zip' or 'the latest file'.",
      {"path": S("Folder"), "pattern": S("Glob like *.zip"), "limit": S("Max entries", "integer")},
      ["path"], group="files")
def list_dir(path: str, pattern: str = "*", limit: int = 40) -> Result:
    raw = resolve(path, canonical=False)
    p = ensure_allowed(resolve(path))
    if _has_private_component(raw) or _has_private_component(p):
        raise PermissionError(f"Refusing to list private folder: {p}")
    pat = (pattern or "*").strip()
    if not pat or "/" in pat or "\\" in pat or ".." in pat:
        raise ValueError("Pattern must be a simple filename glob without path separators or '..'.")
    cap = max(1, min(int(limit or 40), 200))
    rows: list[tuple[float, str, int, bool]] = []
    for e in p.glob(pat):
        if _has_private_component(e) or not is_allowed(e):
            continue
        try:
            st = e.lstat()
            is_dir = e.is_dir()
        except OSError:
            continue
        rows.append((st.st_mtime, e.name, st.st_size, is_dir))
    rows.sort(key=lambda r: r[0], reverse=True)
    lines = []
    for mtime, name, size, is_dir in rows[:cap]:
        when = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
        kind = "dir " if is_dir else _fmt_size(size)
        lines.append(f"{when}  {kind:>7}  {name}")
    return Result(f"{p}\n" + ("\n".join(lines) or "(empty)"), untrusted=True)


_SKIP_DIRS = frozenset({"node_modules", "appdata", "__pycache__", ".git"})


def _has_private_component(p: Path) -> bool:
    parts = p.parts[1:] if p.anchor else p.parts
    return any(is_private_part(part) for part in parts)


@tool("find_files", "Search for files by substring or glob inside approved folders, newest first.",
      {"query": S("Part of the file name or glob like '*.pdf'"),
       "folder": S("Folder to search (defaults to all approved folders; accepts 'downloads', 'desktop', etc.)"),
       "modified_within_days": S("Only include files modified within the last N days", "integer"),
       "limit": S("Max results (default 20, max 50)", "integer")},
      ["query"], group="files")
def find_files(
    query: str,
    folder: str = "",
    modified_within_days: int | None = None,
    limit: int = 20,
) -> Result:
    q = query.strip()
    if not q:
        raise ValueError("Search query cannot be empty.")
    max_results = max(1, min(int(limit), 50))
    cutoff = time.time() - max(0, int(modified_within_days)) * 86400 if modified_within_days is not None else None

    if folder.strip():
        raw = resolve(folder, canonical=False)
        if _has_private_component(raw):
            raise PermissionError("Searching sensitive locations is not allowed.")
        root = ensure_allowed(raw.resolve(strict=True))
        if _has_private_component(root):
            raise PermissionError("Searching sensitive locations is not allowed.")
        if not root.is_dir():
            raise NotADirectoryError(f"{root} is not a folder.")
        roots = [root]
    else:
        seen_roots: list[Path] = []
        for candidate in settings.allowlist:
            try:
                resolved = candidate.resolve(strict=True)
            except OSError:
                continue
            if resolved.is_dir() and not _has_private_component(resolved) and resolved not in seen_roots:
                seen_roots.append(resolved)
        roots = seen_roots

    use_glob = any(ch in q for ch in "*?[")
    q_low = q.lower()
    hits: list[tuple[float, int, str]] = []
    seen_files: set[str] = set()

    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            dp = Path(dirpath)
            pruned: list[str] = []
            for d in dirnames:
                if d.startswith(".") or d.casefold() in _SKIP_DIRS or is_private_part(d):
                    continue
                sub = dp / d
                if sub.is_symlink():
                    continue
                pruned.append(d)
            dirnames[:] = pruned

            for f in filenames:
                if is_private_part(f):
                    continue
                f_low = f.lower()
                if use_glob:
                    if not fnmatch.fnmatch(f_low, q_low):
                        continue
                elif q_low not in f_low:
                    continue
                full = dp / f
                if full.is_symlink():
                    continue
                try:
                    resolved = full.resolve(strict=True)
                except OSError:
                    continue
                if not is_allowed(resolved) or _has_private_component(resolved):
                    continue
                key = str(resolved).casefold()
                if key in seen_files:
                    continue
                try:
                    st = resolved.stat()
                except OSError:
                    continue
                if cutoff is not None and st.st_mtime < cutoff:
                    continue
                seen_files.add(key)
                hits.append((st.st_mtime, st.st_size, str(resolved)))

    hits.sort(key=lambda item: item[0], reverse=True)
    lines = [
        f"{datetime.fromtimestamp(mtime).strftime('%Y-%m-%d %H:%M')}  {_fmt_size(size):>7}  {path}"
        for mtime, size, path in hits[:max_results]
    ]
    return Result("\n".join(lines) or "No matching files found.", untrusted=True)


# -- file changes (allowlisted, undoable) ------------------------------------

def _safe_members(names: list[str], dest: Path) -> None:
    for n in names:
        target = (dest / n).resolve()
        if dest.resolve() not in target.parents and target != dest.resolve():
            raise PermissionError(f"Archive entry escapes the folder: {n}")


@dataclass(frozen=True)
class _Transfer:
    source: Path
    target: Path
    target_exists: bool
    target_is_dir: bool


def _transfer_paths(src: str, dest: str, *, extract: bool = False) -> _Transfer:
    source = protect_approvals(ensure_allowed(resolve(src)), subtree=True)
    if extract and not dest:
        target = source.with_name(source.name.split(".", 1)[0])
    else:
        target = ensure_allowed(resolve(dest, canonical=False).resolve())
        if not extract and target.is_dir():
            target /= source.name
    # Reject an implicit child link rather than replacing it or writing through it.
    if target != target.resolve():
        raise PermissionError(f"Destination redirects: {target}")
    target = protect_approvals(ensure_allowed(target), subtree=True)
    if source == target or (not extract and source in target.parents):
        raise ValueError("The destination cannot be the source or inside it.")
    return _Transfer(source, target, target.exists(), target.is_dir())


def _transfer_q(args: dict, *, extract: bool = False) -> str | None:
    # The dispatcher carries this prepared target to the action after the user's answer.
    try:
        prepared = _transfer_paths(args["path" if extract else "src"], args.get("dest", ""), extract=extract)
    except Exception as exc:
        args["_transfer"] = exc  # The dispatcher may proceed after a failed risk callback.
        raise
    args["_transfer"] = prepared
    if prepared.target_exists:
        if extract:
            return f"Extract into {prepared.target}? Existing files may be overwritten."
        if not prepared.target_is_dir:
            return f"{prepared.target} already exists. Overwrite it?"
    return None


def _action_paths(src: str, dest: str, prepared: _Transfer | Exception | None, *,
                  extract: bool = False) -> _Transfer:
    if isinstance(prepared, Exception):
        raise prepared
    if prepared is None:
        prepared = _transfer_paths(src, dest, extract=extract)
    if not isinstance(prepared, _Transfer):
        raise PermissionError("The destination could not be prepared safely.")
    # ponytail: validate names again after confirmation; resisting concurrent local writers needs handle-based I/O.
    for p in (prepared.source, prepared.target):
        if p != p.resolve():
            raise PermissionError(f"Path changed before execution: {p}")
        ensure_allowed(p)
    if prepared.target_exists != prepared.target.exists() or prepared.target_is_dir != prepared.target.is_dir():
        raise FileExistsError(f"The destination changed before execution: {prepared.target}")
    return prepared


def _move_exact(source: Path, target: Path) -> None:
    if target.is_dir():
        raise FileExistsError(f"The destination directory already exists: {target}")
    try:
        os.replace(source, target)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        if source.is_dir():
            shutil.copytree(source, target, symlinks=True)
            shutil.rmtree(source)
        else:
            _copy_file_exact(source, target)
            source.unlink()


def _copy_file_exact(source: Path, target: Path) -> None:
    # Unlike copy2 and move, these operations do not reinterpret target as a parent directory.
    if os.name == "nt":
        # CopyFile2 preserves Windows attributes and alternate data streams like shutil.copy2.
        import _winapi

        try:
            _winapi.CopyFile2(str(source), str(target), _winapi.COPY_FILE_ALLOW_DECRYPTED_DESTINATION)
            return
        except OSError as exc:
            if exc.winerror != _winapi.ERROR_ACCESS_DENIED:
                raise
    shutil.copyfile(source, target)
    shutil.copystat(source, target)


@tool("extract_archive", "Extract a .zip, .tar, .tar.gz (or .7z/.rar if 7-Zip is installed). "
      "Default destination is a folder named after the archive next to it.",
      {"path": S("Archive file"), "dest": S("Destination folder")}, ["path"],
      risk=lambda args: _transfer_q(args, extract=True), group="files")
def extract_archive(path: str, dest: str = "", *, _transfer: _Transfer | Exception | None = None) -> str:
    transfer = _action_paths(path, dest, _transfer, extract=True)
    src, out = transfer.source, transfer.target
    created = not transfer.target_exists
    out.mkdir(parents=True, exist_ok=not created)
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
        listing = subprocess.run([seven, "l", "-slt", str(src)], check=True,
                                 capture_output=True, text=True, encoding="utf-8", errors="replace",
                                 creationflags=NO_WINDOW)
        members: list[str] = []
        in_entries = False
        for line in listing.stdout.splitlines():
            stripped = line.strip()
            if stripped == "----------":
                in_entries = True
                continue
            if not in_entries:
                continue
            if stripped.startswith("Path = "):
                members.append(stripped[len("Path = "):])
            elif stripped.startswith("Symbolic Link = ") and stripped[len("Symbolic Link = "):].strip():
                raise PermissionError("Archive contains a symbolic link.")
            elif stripped.startswith("Attributes = "):
                attrs = stripped[len("Attributes = "):]
                if "l" in attrs.lower():
                    raise PermissionError("Archive contains a symbolic link or reparse point.")
        _safe_members(members, out)
        subprocess.run([seven, "x", str(src), f"-o{out}", "-y", "-snl"], check=True,
                       capture_output=True, creationflags=NO_WINDOW)
    count = sum(1 for _ in out.rglob("*"))
    if created:
        push_undo(f"extract {src.name}", lambda: (shutil.rmtree(out, ignore_errors=True), "Removed the extracted folder.")[1])
    return f"Extracted {count} items to {out}."


def _overwrite_q(args: dict) -> str | None:
    return _transfer_q(args)


def _backup_existing(target: Path) -> Path | None:
    if not target.exists():
        return None
    backup = TRASH_DIR / f"overwrite-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}" / target.name
    backup.parent.mkdir(parents=True, exist_ok=True)
    if target.is_dir():
        shutil.copytree(target, backup)
    else:
        shutil.copy2(target, backup)
    return backup


@tool("move_path", "Move or rename a file or folder.", {"src": S("Source"), "dest": S("Destination")},
      ["src", "dest"], risk=_overwrite_q, group="files")
def move_path(src: str, dest: str, *, _transfer: _Transfer | Exception | None = None) -> str:
    transfer = _action_paths(src, dest, _transfer)
    s, d = transfer.source, transfer.target
    backup = _backup_existing(d) if transfer.target_exists else None
    _move_exact(s, d)

    def _undo_move() -> str:
        _move_exact(d, s)
        if backup is not None and backup.exists():
            shutil.move(str(backup), str(d))
            return f"Moved it back to {s} and restored previous {d.name}."
        return f"Moved it back to {s}."

    push_undo(f"move {s.name}", _undo_move)
    return f"Moved to {d}."


@tool("copy_path", "Copy a file or folder.", {"src": S("Source"), "dest": S("Destination")},
      ["src", "dest"], risk=_overwrite_q, group="files")
def copy_path(src: str, dest: str, *, _transfer: _Transfer | Exception | None = None) -> str:
    transfer = _action_paths(src, dest, _transfer)
    s, d = transfer.source, transfer.target
    backup = _backup_existing(d) if transfer.target_exists else None
    if s.is_dir():
        shutil.copytree(s, d, dirs_exist_ok=True)
    else:
        _copy_file_exact(s, d)

    def _undo_copy() -> str:
        if d.is_dir():
            shutil.rmtree(d)
        elif d.exists():
            d.unlink()
        if backup is not None and backup.exists():
            shutil.move(str(backup), str(d))
            return f"Removed the copy and restored previous {d.name}."
        return "Removed the copy."

    push_undo(f"copy {s.name}", _undo_copy)
    return f"Copied to {d}."


@tool("delete_paths", "Delete files or folders. They go to Alpha's trash and can be undone.",
      {"paths": S("Paths to delete", "array", items={"type": "string"})}, ["paths"],
      risk=lambda a: f"Delete {len(a['paths'])} item{'s' if len(a['paths']) != 1 else ''}"
                     f" ({', '.join(Path(p).name for p in a['paths'][:3])})?",
      group="files")
def delete_paths(paths: list[str]) -> str:
    batch = TRASH_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    moved: list[tuple[Path, Path]] = []

    def restore() -> str:
        for orig, t in moved:
            shutil.move(str(t), str(orig))
        return f"Restored {len(moved)} item(s)."

    try:
        for raw in paths:
            p = protect_approvals(ensure_allowed(resolve(raw)), subtree=True)
            target = batch / str(len(moved)) / p.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(target))
            moved.append((p, target))
    finally:
        if moved:
            push_undo(f"delete {len(moved)} item(s)", restore)
    return f"Deleted {len(moved)} item(s)."


@tool("create_folder", "Create a folder.", {"path": S("Folder")}, ["path"], group="files")
def create_folder(path: str) -> str:
    p = ensure_allowed(resolve(path))
    existed = p.exists()
    p.mkdir(parents=True, exist_ok=True)
    if not existed:
        push_undo(f"create {p.name}", lambda: (p.rmdir() if not any(p.iterdir()) else None, "Removed the folder if empty.")[1])
    return f"Created {p}."


_WINDOWS_DEVICE_RE = re.compile(r"^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?$", re.I)


def _has_reserved_device(p: Path) -> bool:
    parts = p.parts[1:] if p.anchor else p.parts
    return any(_WINDOWS_DEVICE_RE.match(part.rstrip(" .")) for part in parts if part != "..")


def _validate_write_path(raw_path: str) -> tuple[Path, Path]:
    raw = resolve(raw_path, canonical=False)
    if str(raw).startswith(("\\\\.\\", "\\\\?\\")):
        raise PermissionError(f"Windows device or extended path is not allowed: {raw}")
    tail = str(raw)[len(raw.drive):] if raw.drive else str(raw)
    if ":" in tail:
        raise PermissionError(f"Alternate data streams are not allowed: {raw}")
    if _has_reserved_device(raw):
        raise PermissionError(f"Reserved Windows device name is not allowed: {raw}")
    resolved = ensure_allowed(resolve(raw_path))
    if _has_private_component(raw) or _has_private_component(resolved):
        raise PermissionError(f"Refusing to write private path: {resolved}")
    if _has_reserved_device(resolved):
        raise PermissionError(f"Reserved Windows device name is not allowed: {resolved}")
    return raw, resolved


def _write_q(args: dict) -> str | None:
    raw = resolve(args["path"], canonical=False)
    resolved = resolve(args["path"])
    exists = resolved.exists()
    args["_write_exists"] = exists
    if _runnable_path(raw) or _runnable_path(resolved):
        action = "Overwrite" if exists else "Write to"
        return f"{action} {raw}? Windows may execute this file."
    return f"Overwrite {raw.name}?" if exists else None


@tool("write_text_file", "Create or overwrite a text file.",
      {"path": S("File"), "content": S("Text")}, ["path", "content"],
      risk=_write_q, group="files")
def write_text_file(path: str, content: str, *, _write_exists: bool | None = None) -> str:
    _, p = _validate_write_path(path)
    if p.is_dir():
        raise IsADirectoryError(f"Cannot write text to a folder: {p}")
    exists = p.exists()
    if _write_exists is not None and exists != _write_exists:
        raise FileExistsError(f"The destination changed before execution: {p}")
    before: bytes | None = None
    backup_path: Path | None = None
    if exists:
        if p.stat().st_size <= 5 * 1024 * 1024:
            before = p.read_bytes()
        else:
            backup_path = TRASH_DIR / f"write-backup-{time.strftime('%Y%m%d-%H%M%S')}-{p.name}"
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, backup_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")

    def _undo_write() -> str:
        if before is not None:
            p.write_bytes(before)
        elif backup_path is not None and backup_path.exists():
            shutil.move(str(backup_path), str(p))
        elif p.exists():
            p.unlink()
        return "Restored the file."

    push_undo(f"write {p.name}", _undo_write)
    return f"Wrote {len(content)} chars to {p}."


@tool("read_text_file", "Read a text file (first 8000 chars).", {"path": S("File")}, ["path"], group="files")
def read_text_file(path: str) -> Result:
    with readable_text_path(path).open(encoding="utf-8", errors="replace") as fh:
        return Result(fh.read(8000), untrusted=True)


@tool("undo_last", "Undo the most recent reversible file action (move, copy, delete, extract, write).")
def undo_last() -> str:
    return pop_undo()


def _terminate_popen(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        try:
            proc.wait(timeout=2.0)
            return
        except subprocess.TimeoutExpired:
            pass
        proc.kill()
    except OSError:
        pass


@tool("run_powershell", "Run a PowerShell command and return its output. Set background=true for long-running "
      "commands so they keep running in the Background Process Manager. Always needs the user's yes.",
      {"command": S("PowerShell command"),
       "background": S("Run in background and return immediately (default false)", "boolean")},
      ["command"],
      risk="Run this PowerShell command? {command}")
def run_powershell(command: str, background: bool = False) -> Result:
    if type(background) is not bool:
        raise ValueError("background must be a boolean.")
    proc = subprocess.Popen(
        [_windows_exe("powershell.exe"), "-NoProfile", "-Command", command],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=NO_WINDOW,
    )
    short_cmd = " ".join(command.split())
    label = f"PowerShell: {short_cmd[:70]}" + ("…" if len(short_cmd) > 70 else "")
    managed = process_registry.register(
        "shell",
        label,
        detail=short_cmd,
        pid=proc.pid,
        stop_fn=lambda p=proc: _terminate_popen(p),
    )

    if background:
        def _pump_bg() -> None:
            try:
                if proc.stdout is not None:
                    for line in proc.stdout:
                        process_registry.append_output(managed.id, line)
                rc = proc.wait()
                status = "completed" if rc == 0 else "failed"
                process_registry.finish(managed.id, status, returncode=rc, note=f"Exited with code {rc}.")
            except Exception as exc:  # noqa: BLE001
                process_registry.finish(managed.id, "failed", note=f"Error: {exc}")

        threading.Thread(target=_pump_bg, daemon=True, name=f"ps-{managed.id}").start()
        return Result(
            f"Started background PowerShell process (id={managed.id}, pid={proc.pid}). "
            "You can view live output or stop it in Settings -> Activity.",
            untrusted=False,
        )

    chunks: list[str] = []
    collected = 0

    def _read_fg() -> None:
        nonlocal collected
        if proc.stdout is None:
            return
        for line in proc.stdout:
            process_registry.append_output(managed.id, line)
            if collected < 6000:
                take = line[: 6000 - collected]
                chunks.append(take)
                collected += len(take)

    reader = threading.Thread(target=_read_fg, daemon=True, name=f"ps-read-{managed.id}")
    reader.start()
    try:
        rc = proc.wait(timeout=120)
        reader.join(timeout=2.0)
        status = "completed" if rc == 0 else "failed"
        process_registry.finish(managed.id, status, returncode=rc, note=f"Exited with code {rc}.")
    except subprocess.TimeoutExpired:
        _terminate_popen(proc)
        reader.join(timeout=1.0)
        process_registry.finish(managed.id, "failed", note="Timed out after 120s.")
        raise
    except BaseException:
        _terminate_popen(proc)
        process_registry.finish(managed.id, "stopped", note="Cancelled.")
        raise

    out = "".join(chunks).strip()[:6000]
    return Result(f"exit {rc}\n{out}", untrusted=True)


def _open_clipboard_retry(win32clipboard) -> None:
    for attempt in range(3):
        try:
            win32clipboard.OpenClipboard()
            return
        except Exception:  # noqa: BLE001
            if attempt == 2:
                raise
            time.sleep(0.02)


def _read_clipboard_text() -> str | None:
    import win32clipboard

    _open_clipboard_retry(win32clipboard)
    try:
        return str(win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT))
    except TypeError:
        return None
    finally:
        win32clipboard.CloseClipboard()


def _write_clipboard_text(text: str) -> None:
    import win32clipboard

    _open_clipboard_retry(win32clipboard)
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()


@tool("clipboard_read", "Read the current text on the clipboard.", group="core")
def clipboard_read() -> Result:
    return Result((_read_clipboard_text() or "")[:4000], untrusted=True)


@tool("clipboard_write", "Put text on the clipboard. Saves previous text to undo when possible.",
      {"text": S("Text to copy to the clipboard")}, ["text"], group="core")
def clipboard_write(text: str) -> str:
    previous: str | None = None
    try:
        previous = _read_clipboard_text()
    except Exception:  # noqa: BLE001
        previous = None
    _write_clipboard_text(text)
    if previous is not None:
        push_undo(
            "clipboard write",
            lambda prev=previous: (_write_clipboard_text(prev), "Restored previous clipboard text.")[1],
        )
    return "Copied to clipboard."
