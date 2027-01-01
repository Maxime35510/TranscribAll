"""Local ZIP destinations. No shell commands, network shares or replacement writes."""
import ctypes
import errno
import logging
import os
import re
import shutil
import stat
import threading
import uuid
from pathlib import Path

from fastapi import HTTPException

from .config import data_dir
from .export import build_zip
from .filenames import sanitize

log = logging.getLogger(__name__)
_dialog = threading.Lock()
# An export needs room for its ZIP and no more. The larger reserve in Settings is for temporary audio.
SPARE_BYTES = 10 * 1024 ** 2
CREATE_ATTEMPTS = 3


def pick_folder():
    if not _dialog.acquire(blocking=False):
        raise HTTPException(409, "A folder picker is already open.")
    try:
        import tkinter
        from tkinter import filedialog

        root = tkinter.Tk()
        try:
            root.withdraw()
            root.attributes("-topmost", True)
            chosen = filedialog.askdirectory(parent=root, mustexist=True, title="Choose a ZIP folder")
            return {"folder": str(Path(chosen)) if chosen else ""}
        finally:
            root.destroy()
    except Exception:
        raise HTTPException(400, "Cannot open the folder picker. Enter the folder path instead.") from None
    finally:
        _dialog.release()


def create_file(folder: Path, suffix: str, flags: int = 0) -> tuple[Path, int]:
    """Create a new, uniquely named file of our own, and give up when the folder refuses.

    Not ``tempfile``: on Windows it takes "access denied" for a name already used and tries again
    some two billion times."""
    for attempt in range(CREATE_ATTEMPTS):
        path = folder / f"transcriball-{uuid.uuid4().hex}{suffix}"
        try:
            return path, os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR | getattr(os, "O_BINARY", 0) | flags, 0o600)
        except FileExistsError:
            if attempt == CREATE_ATTEMPTS - 1:
                raise


def _space(folder: Path):
    """Called before writing, and again with the ZIP on the drive, so its size is counted."""
    if shutil.disk_usage(folder).free < SPARE_BYTES:
        raise HTTPException(400, "Not enough free space in the export folder. Choose another drive or free up space.")


def clean(value: str) -> str:
    """A path as typed or pasted: Explorer's "Copy as path" puts it in double quotes."""
    value = value.strip()
    if len(value) > 1 and value[0] == value[-1] == '"':
        value = value[1:-1].strip()
    return value


def folder_path(value: str) -> Path:
    value = clean(value)
    folder = Path(value)
    if not folder.is_absolute() or ".." in folder.parts or "\0" in value:
        raise HTTPException(400, "Enter the full path to an existing local folder without '..'.")
    if os.name == "nt":
        if (not re.fullmatch("[A-Za-z]:", folder.drive)
                or any(re.search(r'[<>:"|?*\x00-\x1f]', part) or part.endswith((" ", "."))
                       or Path(part).is_reserved() for part in folder.parts[1:])
                or ctypes.windll.kernel32.GetDriveTypeW(folder.anchor) not in (2, 3)):
            raise HTTPException(400, "Choose a folder on a local or removable drive.")
    try:
        for part in (*reversed(folder.parents), folder):
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise HTTPException(400, "Choose the actual folder instead of a link or junction.")
        resolved = folder.resolve(strict=True)
        if not resolved.is_dir():
            raise HTTPException(400, "Choose a folder instead of a file.")
        if resolved.is_relative_to(data_dir().resolve()):
            raise HTTPException(400, "Choose a folder outside TranscribAll’s private data directory.")
        return resolved
    except (ValueError, OSError):
        raise HTTPException(400, "Folder not found or inaccessible. Check the path and permissions.") from None


def validate_folder(value: str) -> Path:
    folder = folder_path(value)
    try:
        _space(folder)
        temporary = getattr(os, "O_TEMPORARY", 0)  # Windows removes the probe itself, even after a crash
        path, descriptor = create_file(folder, ".tmp", temporary)
        os.close(descriptor)
        if not temporary:
            path.unlink()
        return folder
    except OSError:
        raise HTTPException(400, "Cannot write to this folder. Check permissions or choose another folder.") from None


def open_folder(value: str):
    folder = folder_path(value)
    try:
        os.startfile(str(folder), "explore")
    except (OSError, AttributeError):
        raise HTTPException(400, "Cannot open this folder in Windows Explorer.") from None
    return {"ok": True}


def save_zip(value: str, name: str, rows, **kwargs):
    folder = validate_folder(value)
    stem = sanitize(name, "batch")
    try:
        temporary, descriptor = create_file(folder, ".part")
        try:
            with os.fdopen(descriptor, "w+b") as handle:
                build_zip(handle, rows, **kwargs)
                handle.flush()
                os.fsync(handle.fileno())
            _space(folder)
            for number in range(1, 10001):
                suffix = "" if number == 1 else f" ({number})"
                target = folder / f"{stem}{suffix}.zip"
                try:
                    # Both operations atomically fail if another writer took this name.
                    if os.name == "nt":
                        temporary.rename(target)
                        temporary = None
                    else:
                        os.link(temporary, target)
                    return {"path": str(target), "folder": str(folder)}
                except FileExistsError:
                    continue
            raise HTTPException(409, "Too many copies of this ZIP. Choose another name.")
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:  # the drive or permission went away; keep the first error
                    log.warning("Could not remove an unfinished export file")
    except OSError as exc:
        if exc.errno == errno.ENOSPC:
            raise HTTPException(400, "The drive ran out of space while saving the ZIP.") from None
        raise HTTPException(400, "Could not save the ZIP. Check the folder, permissions and free space.") from None
