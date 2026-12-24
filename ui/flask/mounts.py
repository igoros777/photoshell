"""Finding a camera card.

Under WSL a removable drive is a Windows drive letter mounted with drvfs
wherever the user chose (``sudo mount -t drvfs D: /mnt/cdrom``), so ``D:\\``
is looked up in the mount table instead of assuming ``/mnt/d``. A plain
folder path is taken as it is.
"""

import os
import re

_DRIVE = re.compile(r"^([A-Za-z]):(?:[\\/](.*))?$")
_OCTAL = re.compile(r"\\([0-7]{3})")


def mounts_text():
    """The mount table (empty when it can't be read)."""
    try:
        with open("/proc/mounts", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _unescape(field):
    return _OCTAL.sub(lambda m: chr(int(m.group(1), 8)), field)


def drive_mounts(text):
    """{drive letter: mount point} for whole Windows drives mounted with drvfs."""
    out = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        options = parts[3]
        if "aname=drvfs" not in options:
            continue
        found = re.search(r"(?:^|[,;])path=([A-Za-z]):\\?(?:[;,]|$)", options)
        if found:
            out.setdefault(found.group(1).upper(), _unescape(parts[1]))
    return out


def resolve_source(raw, mounts_text_value=None):
    """``(folder, hint)`` for what the user typed as the card.

    A Windows path (``D:\\DCIM``, ``d:/``) is resolved through the drvfs
    mounts; an unmounted drive gives ``(None, the command that mounts it)``.
    A POSIX path is itself when it is a folder. Anything else: ``(None, None)``.
    """
    raw = (raw or "").strip()
    if not raw:
        return None, None
    drive = _DRIVE.match(raw)
    if drive:
        letter = drive.group(1).upper()
        rest = (drive.group(2) or "").replace("\\", "/").strip("/")
        table = drive_mounts(mounts_text() if mounts_text_value is None else mounts_text_value)
        if letter not in table:
            point = "/mnt/" + letter.lower()
            return None, "sudo mkdir -p %s && sudo mount -t drvfs %s: %s" % (point, letter, point)
        path = os.path.join(table[letter], rest) if rest else table[letter]
        return (path, None) if os.path.isdir(path) else (None, None)
    if not os.path.isabs(raw):
        return None, None
    path = os.path.normpath(raw)
    return (path, None) if os.path.isdir(path) else (None, None)


def card_root(path):
    """Where a card's photos are: its ``DCIM`` folder (any case) if it has one, else ``path``."""
    try:
        with os.scandir(path) as it:
            for entry in it:
                if entry.name.upper() == "DCIM" and entry.is_dir():
                    return os.path.join(path, entry.name)
    except OSError:
        pass
    return path
