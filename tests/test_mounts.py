"""Finding a camera card: a Windows drive letter through WSL's mount table, or a folder."""

import mounts

# Lines as WSL writes them (octal escapes for "\" and spaces)
MOUNTS = r"""drivers /usr/lib/wsl/drivers 9p ro,dirsync,nosuid,nodev,noatime,aname=drivers;fmask=222;dmask=222 0 0
C:\134 /mnt/c 9p rw,dirsync,noatime,aname=drvfs;path=C:\;uid=0;gid=0;symlinkroot=/mnt/,mmap 0 0
C:\134Program\040Files\134Docker /Docker/host 9p rw,aname=drvfs;path=C:\Program Files\Docker;symlinkroot=/mnt/ 0 0
D: /mnt/cdrom 9p rw,dirsync,relatime,aname=drvfs;path=D:;symlinkroot=/mnt/,mmap,access=client 0 0
E: /mnt/my\040card 9p rw,aname=drvfs;path=E:;symlinkroot=/mnt/ 0 0
"""


def test_resolves_a_drvfs_letter(tmp_path, monkeypatch):
    real_isdir = mounts.os.path.isdir
    monkeypatch.setattr(mounts.os.path, "isdir",
                        lambda p: p in ("/mnt/cdrom/DCIM", "/mnt/cdrom", "/mnt/my card", "/mnt/c/Program Files")
                        or real_isdir(p))
    assert mounts.resolve_source("D:\\DCIM", MOUNTS) == ("/mnt/cdrom/DCIM", None)
    assert mounts.resolve_source("d:/DCIM/", MOUNTS) == ("/mnt/cdrom/DCIM", None)
    assert mounts.resolve_source("D:", MOUNTS) == ("/mnt/cdrom", None)
    assert mounts.resolve_source("D:\\", MOUNTS) == ("/mnt/cdrom", None)
    assert mounts.resolve_source("E:\\", MOUNTS) == ("/mnt/my card", None)
    # a drive mounted only below its root (Docker's) isn't the drive: C: is /mnt/c
    assert mounts.resolve_source("C:\\Program Files", MOUNTS) == ("/mnt/c/Program Files", None)


def test_unmounted_letter_gives_the_mount_command():
    path, hint = mounts.resolve_source("F:\\DCIM", MOUNTS)
    assert path is None and hint == "sudo mkdir -p /mnt/f && sudo mount -t drvfs F: /mnt/f"
    path, hint = mounts.resolve_source("f:", "")
    assert path is None and "sudo mount -t drvfs F: /mnt/f" in hint


def test_posix_path(tmp_path):
    assert mounts.resolve_source(str(tmp_path), MOUNTS) == (str(tmp_path), None)
    assert mounts.resolve_source(str(tmp_path) + "/", MOUNTS) == (str(tmp_path), None)
    assert mounts.resolve_source(str(tmp_path / "nope"), MOUNTS) == (None, None)
    assert mounts.resolve_source("", MOUNTS) == (None, None)
    assert mounts.resolve_source("relative/dir", MOUNTS) == (None, None)


def test_card_root_prefers_dcim(tmp_path):
    assert mounts.card_root(str(tmp_path)) == str(tmp_path)
    (tmp_path / "dcim").mkdir()
    assert mounts.card_root(str(tmp_path)) == str(tmp_path / "dcim")       # any case
    (tmp_path / "dcim").rmdir()
    (tmp_path / "DCIM").mkdir()
    assert mounts.card_root(str(tmp_path)) == str(tmp_path / "DCIM")


def test_the_mount_table_is_read_from_proc(monkeypatch):
    monkeypatch.setattr(mounts, "mounts_text", lambda: MOUNTS)
    monkeypatch.setattr(mounts.os.path, "isdir", lambda p: p == "/mnt/cdrom")
    assert mounts.resolve_source("D:") == ("/mnt/cdrom", None)
