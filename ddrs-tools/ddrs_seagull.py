# Copyright 2024-2025 NetCracker Technology Corporation
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Seagull process adapter: the only place where the runner depends on the operating system.

Linux (containers): Seagull runs with stdin on /dev/null and no console, as before.

Windows (developer machines, ddrs.pyz): Seagull reads its keyboard setup from a real console. Started
with a redirected stdin it stops with "Fatal: Keyboard saved configuration failure", and the usage is
then reported as broken. The process therefore inherits the stdin of its parent, which is the console
window the tool was started from (cmd or PowerShell). No new console is created: one window serves
every row. Seagull's output goes to console.log, not to the window.

Checked on Windows 10 with a probe process: a child that inherits stdin from a console gets a console
stdin; stdin=DEVNULL does not. The earlier version created a new console per session (one window per
row); that was replaced by inheritance. Seagull itself has not been run on Windows here.

Inheritance only works when the parent's stdin is a real console. Under Git Bash (mintty), IDE terminals
and pipes it is a pipe, and Seagull dies with Fatal: Keyboard. In that case Seagull is started through
cmd.exe in its own console without a window (CREATE_NO_WINDOW); cmd redirects the output to console.log.
SEAGULL_CONSOLE=inherit|hidden|window forces a mode ("window" shows a console window per session).
Cygwin paths (/cygdrive/c/... and /c/...) are converted to Windows paths. Both are unverified against
a real Seagull install.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CYGWIN_PATH = re.compile(r"^/(?:cygdrive/)?([A-Za-z])(/.*)?$")
WORK_FOLDER = "ddrs-work"


def windows_path(value):
    """/cygdrive/c/x/y and /c/x/y (Cygwin and Git Bash spellings) -> c:\\x\\y. Other values are unchanged."""
    match = CYGWIN_PATH.match(value)
    if not match:
        return value
    rest = (match.group(2) or "/").replace("/", "\\")
    return f"{match.group(1).upper()}:{rest}"


def _extensions():
    return [ext for ext in os.environ.get("PATHEXT", ".EXE;.BAT;.CMD;.COM").split(";") if ext]


def resolve_binary(value=None):
    """Full path of the Seagull executable, or None.

    value is SEAGULL_BINARY or --seagull: a command name (looked up on PATH) or a path. On Windows a
    Cygwin path is converted first, and a path without extension is tried with PATHEXT (seagull -> seagull.exe).
    """
    name = (value or "").strip() or "seagull"
    if os.name == "nt":
        name = windows_path(name)
    if os.path.dirname(name) or os.path.isabs(name):
        candidates = [name]
        if os.name == "nt":
            candidates += [name + ext for ext in _extensions()]
        for candidate in candidates:
            if os.path.isfile(candidate):
                return os.path.abspath(candidate)
        return None
    found = shutil.which(name)
    return os.path.abspath(found) if found else None


def diagnose_binary(value=None, source="default"):
    """Human-readable explanation of why resolve_binary(value) found nothing (one line per fact)."""
    raw = value or ""
    name = raw.strip() or "seagull"
    lines = [
        f"value ({source}): {raw!r}" if raw else "value: not set, looking for 'seagull' on PATH",
        f"platform: os.name={os.name}, python {sys.version.split()[0]}",
    ]
    if raw != raw.strip() or raw.strip()[:1] in "'\"" or raw.strip()[-1:] in "'\"":
        lines.append("  hint: the value has surrounding spaces or quotes; they are part of the path")
    if os.name == "nt":
        converted = windows_path(name)
        if converted != name:
            lines.append(f"cygwin path converted to: {converted}")
            name = converted
    elif re.match(r"^[A-Za-z]:[\\/]", name):
        lines.append(
            "  hint: this is a Windows path but Python runs on a non-Windows system "
            "(WSL/Linux?); run ddrs.pyz with Windows Python, or pass a /mnt/c/... path to a Linux Seagull"
        )
    if not (os.path.dirname(name) or os.path.isabs(name)):
        lines.append(f"'{name}' is a bare command name: searched on PATH, not found")
        path = os.environ.get("PATH", "")
        lines.append(
            f"PATH has {len([p for p in path.split(os.pathsep) if p])} entries; "
            "pass --seagull FULL_PATH or set SEAGULL_BINARY"
        )
        return lines
    tried = [name] + (
        [name + ext for ext in _extensions()] if os.name == "nt" and not os.path.splitext(name)[1] else []
    )
    lines.append("tried: " + ", ".join(tried))
    path = Path(name)
    if path.is_dir():
        found = sorted(p.name for p in path.iterdir() if "seagull" in p.name.lower())
        lines.append(
            "  the path is a folder, not an executable; point to the file inside it"
            + (f" (found: {', '.join(found)})" if found else "")
        )
        return lines
    # first existing ancestor shows where the path breaks (typo in a folder or file name)
    existing = path
    while not existing.exists() and existing != existing.parent:
        existing = existing.parent
    if existing == path:
        return lines
    lines.append(
        f"path breaks here: '{existing}' exists, but '{path.relative_to(existing).parts[0]}' does not inside it"
    )
    try:
        entries = sorted(existing.iterdir(), key=lambda p: p.name.lower())
    except OSError as error:
        lines.append(f"  cannot list '{existing}': {error}")
        return lines
    wanted = path.relative_to(existing).parts[0].lower()
    near = [p for p in entries if wanted[:4] in p.name.lower() or p.name.lower()[:4] in wanted]
    shown = near or entries
    label = "similar names" if near else "contents"
    lines.append(
        f"  {label} in '{existing}': "
        + ", ".join(
            p.name + ("\\" if p.is_dir() and os.name == "nt" else "/" if p.is_dir() else "") for p in shown[:20]
        )
        + (" ..." if len(shown) > 20 else "")
    )
    return lines


def scratch_root(binary=None):
    """Folder that holds the scratch directories of one run.

    On Windows it is ddrs-work inside the Seagull root (the folder of the executable), so the session
    files sit in the same tree as Seagull. When that folder cannot be created, or elsewhere, the system
    temp folder is used.
    """
    if os.name == "nt" and binary:
        root = Path(binary).resolve().parent / WORK_FOLDER
        try:
            root.mkdir(parents=True, exist_ok=True)
            return root
        except OSError:
            pass
    return Path(tempfile.gettempdir())


def has_console_stdin():
    """True when stdin of this process is a real Windows console (cmd, PowerShell, Windows Terminal).

    False under Git Bash/mintty, IDE terminals, pipes and redirects: stdin is a pipe there, and a child
    that inherits it fails with "Fatal: Keyboard".
    """
    if os.name != "nt":
        return False
    import ctypes

    kernel32 = ctypes.windll.kernel32
    kernel32.GetStdHandle.restype = ctypes.c_void_p
    kernel32.GetConsoleMode.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    mode = ctypes.c_uint32()
    return bool(kernel32.GetConsoleMode(kernel32.GetStdHandle(-10), ctypes.byref(mode)))


def console_mode():
    """How Seagull gets its console on Windows: 'inherit', 'hidden' or 'window'.

    SEAGULL_CONSOLE forces one of them. By default the parent's console is inherited when it is a real
    one, otherwise Seagull gets its own console without a window.
    """
    forced = os.environ.get("SEAGULL_CONSOLE", "").strip().lower()
    if forced in ("inherit", "hidden", "window"):
        return forced
    return "inherit" if has_console_stdin() else "hidden"


def _windows_launch(command, cwd, console_log, mode):
    """Seagull in its own console (hidden or visible). The output is redirected by cmd inside that console,
    so Seagull's stdin is the console and not a pipe inherited from the parent."""
    flags = subprocess.CREATE_NEW_CONSOLE if mode == "window" else subprocess.CREATE_NO_WINDOW
    line = (
        f'cmd.exe /d /s /c ""{command[0]}"'
        + "".join(" " + subprocess.list2cmdline([arg]) for arg in command[1:])
        + f' > "{console_log}" 2>&1"'
    )
    return subprocess.Popen(line, cwd=cwd, creationflags=flags)


def _kill(process):
    if os.name == "nt":  # the tree: cmd.exe is only the wrapper of seagull.exe
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    process.kill()


def launch(command, cwd, console_log, timeout):
    """Run one Seagull session with its console output written to console_log. Returns the exit code.

    Raises subprocess.TimeoutExpired after the process has been killed. A process still running when
    the call leaves (for example on Ctrl+C) is killed as well.
    """
    # Linux: no terminal is attached, so stdin is /dev/null.
    # Windows: see console_mode(); stdin must be a console, never a pipe.
    mode = console_mode() if os.name == "nt" else None
    if mode in ("hidden", "window"):
        process = _windows_launch(command, cwd, Path(console_log).resolve(), mode)
        output = None
    else:
        options = {} if os.name == "nt" else {"stdin": subprocess.DEVNULL}
        output = None
        try:
            output = console_log.open("wb")  # pylint: disable=consider-using-with
            process = subprocess.Popen(  # pylint: disable=consider-using-with
                command, cwd=cwd, stdout=output, stderr=subprocess.STDOUT, **options
            )
        except BaseException:
            # If Popen raises (a bad --seagull path, a bad cwd), the already opened console log
            # handle must not leak; on success the finally below closes it after the wait.
            if output is not None:
                output.close()
            raise
    try:
        try:
            return process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill(process)
            raise
    finally:
        if process.poll() is None:
            _kill(process)
            process.wait()
        if output:
            output.close()
