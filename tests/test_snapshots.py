"""Metadata snapshot, diff and conflict-safe undo."""

import os
import shutil
import subprocess

import pytest

import snapshots
from script_helpers import make_jpeg, needs_tools, read_tag, write_tags

pytestmark = needs_tools("convert", "exiftool")


def _snap(paths):
    data, skipped = snapshots.snapshot([str(p) for p in paths])
    assert skipped == []
    return data


def _run_and_diff(files, change, renames=(), final=None):
    """Snapshot, apply ``change`` (a callable), snapshot again, diff.

    ``final`` maps a file to where the change left it (default: one hop of ``renames``).
    """
    before = _snap(files)
    change()
    mapping = dict((str(a), str(b)) for a, b in (final.items() if final else renames))
    after_paths = [mapping.get(str(f), str(f)) for f in files]
    after = _snap(after_paths)
    return before, snapshots.diff(before, after, [(str(a), str(b)) for a, b in renames])


def test_snapshot_excludes_derived_tags(tmp_path):
    thumb = make_jpeg(tmp_path / "t.jpg", size="16x12")
    jpg = make_jpeg(tmp_path / "a.jpg", {"IPTC:Headline": "x", "EXIF:Artist": "y"})
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-ThumbnailImage<=%s" % thumb, str(jpg)], check=True)
    tags = _snap([jpg])[str(jpg)]
    assert tags["IPTC:Headline"] == "x" and tags["IFD0:Artist"] == "y"
    assert not [t for t in tags if t.endswith(("Offset", "Offsets", "Length", "ByteCounts"))]
    assert not [t for t in tags if t.split(":")[0] in ("MakerNotes", "Composite", "File", "System")]
    assert "SourceFile" not in tags and "IFD1:ThumbnailImage" not in tags
    assert not [v for v in tags.values() if isinstance(v, str) and v.startswith("(Binary data")]


def test_diff_and_undo_roundtrip(tmp_path):
    jpg = make_jpeg(tmp_path / "a.jpg", {"EXIF:ImageDescription": "old description", "IPTC:Keywords": ["k"]})
    other = make_jpeg(tmp_path / "untouched.jpg")
    original = _snap([jpg, other])

    def change():
        write_tags(jpg, {"IPTC:Caption-Abstract": "Café übersicht", "IPTC:Keywords": ["a", "b"],
                         "EXIF:Artist": "Jane", "GPSLatitude": "40.5", "GPSLatitudeRef": "N",
                         "EXIF:ImageDescription": ""})

    before, changes = _run_and_diff([jpg, other], change)
    assert [c["path"] for c in changes] == [str(jpg)]
    tags = changes[0]["tags"]
    assert tags["IFD0:Artist"] == [None, "Jane"]
    assert tags["IPTC:Keywords"] == ["k", ["a", "b"]]     # exiftool reports one keyword as a plain value
    assert tags["IFD0:ImageDescription"] == ["old description", None]
    result = snapshots.undo_changes(changes)
    assert result["skipped"] == []
    assert result["restored_tags"] == len(tags)
    assert _snap([jpg, other]) == original


def test_undo_skips_changed_since(tmp_path):
    jpg = make_jpeg(tmp_path / "a.jpg", {"EXIF:Artist": "Before", "IPTC:Headline": "old"})
    _, changes = _run_and_diff([jpg], lambda: write_tags(jpg, {"EXIF:Artist": "Run", "IPTC:Headline": "new"}))
    write_tags(jpg, {"EXIF:Artist": "Hand edit"})
    result = snapshots.undo_changes(changes)
    assert result["skipped"] == [{"path": str(jpg), "what": "IFD0:Artist", "reason": "changed since"}]
    assert read_tag(jpg, "EXIF:Artist") == "Hand edit"
    assert read_tag(jpg, "IPTC:Headline") == "old"


def test_undo_reverses_rename_chain(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg", {"IPTC:Headline": "old"})
    b, c = tmp_path / "b.jpg", tmp_path / "c.jpg"

    def change():
        os.rename(a, b)
        write_tags(b, {"IPTC:Headline": "new"})
        os.rename(b, c)

    _, changes = _run_and_diff([a], change, renames=[(a, b), (b, c)], final={a: c})
    assert changes[0]["path"] == str(a) and changes[0]["new_path"] == str(c)
    result = snapshots.undo_changes(changes)
    assert result["renamed_back"] == 1 and result["skipped"] == []
    assert a.exists() and not c.exists()
    assert read_tag(a, "IPTC:Headline") == "old"


def test_undo_rename_target_taken_skips(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg", {"IPTC:Headline": "old"})
    b = tmp_path / "b.jpg"

    def change():
        os.rename(a, b)
        write_tags(b, {"IPTC:Headline": "new"})

    _, changes = _run_and_diff([a], change, renames=[(a, b)])
    make_jpeg(a)                              # someone made a new a.jpg since
    result = snapshots.undo_changes(changes)
    assert {"path": str(b), "what": "rename", "reason": "name taken: a.jpg"} in result["skipped"]
    assert b.exists()
    assert read_tag(b, "IPTC:Headline") == "old"   # tags still restored where the file is


def test_undo_missing_file_skipped(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg", {"IPTC:Headline": "old"})
    b = make_jpeg(tmp_path / "b.jpg", {"IPTC:Headline": "old"})
    _, changes = _run_and_diff([a, b], lambda: [write_tags(p, {"IPTC:Headline": "new"}) for p in (a, b)])
    os.remove(a)
    result = snapshots.undo_changes(changes)
    assert result["skipped"] == [{"path": str(a), "what": "file", "reason": "missing"}]
    assert read_tag(b, "IPTC:Headline") == "old"


def test_undo_case_only_rename(tmp_path):
    upper = make_jpeg(tmp_path / "IMG_1.JPG", {"IPTC:Headline": "old"})
    lower = tmp_path / "img_1.jpg"
    _, changes = _run_and_diff([upper], lambda: os.rename(upper, lower), renames=[(upper, lower)])
    result = snapshots.undo_changes(changes)
    assert result["renamed_back"] == 1 and result["skipped"] == []
    assert sorted(os.listdir(tmp_path)) == ["IMG_1.JPG"]


def test_undo_case_only_rename_on_case_insensitive_disk(tmp_path, monkeypatch):
    # Simulate Windows/macOS: the old name "exists" because it is the same file.
    upper = make_jpeg(tmp_path / "IMG_2.JPG")
    lower = tmp_path / "img_2.jpg"
    _, changes = _run_and_diff([upper], lambda: os.rename(upper, lower), renames=[(upper, lower)])
    real_lexists, real_samefile = os.path.lexists, os.path.samefile

    def lexists(p):
        return real_lexists(p) or str(p).lower() == str(lower).lower() and real_lexists(lower)

    def samefile(x, y):
        if {str(x).lower(), str(y).lower()} == {str(lower).lower()}:
            return True
        return real_samefile(x, y)

    monkeypatch.setattr(snapshots.os.path, "lexists", lexists)
    monkeypatch.setattr(snapshots.os.path, "samefile", samefile)
    result = snapshots.undo_changes(changes)
    monkeypatch.undo()
    assert result["renamed_back"] == 1 and result["skipped"] == []
    assert sorted(os.listdir(tmp_path)) == ["IMG_2.JPG"]


def test_undo_restores_kept_file(tmp_path):
    photos, kept = tmp_path / "photos", tmp_path / "run" / "replaced"
    jpg = make_jpeg(photos / "a.jpg", {"IPTC:Headline": "export"})
    original_bytes = jpg.read_bytes()

    def sync_like():
        kept.mkdir(parents=True)
        shutil.copy2(jpg, tmp_path / "new.jpg")
        os.replace(jpg, kept / "a.jpg")
        os.replace(tmp_path / "new.jpg", jpg)
        write_tags(jpg, {"IPTC:Headline": "from raw", "EXIF:Artist": "Cam"})

    _, changes = _run_and_diff([jpg], sync_like)
    changes[0]["kept"], changes[0]["kept_rel"] = True, "a.jpg"
    result = snapshots.undo_changes(changes, kept_dir=str(kept))
    assert result["restored_files"] == 1 and result["skipped"] == []
    assert jpg.read_bytes() == original_bytes


def test_undo_kept_file_changed_since_skipped(tmp_path):
    photos, kept = tmp_path / "photos", tmp_path / "run" / "replaced"
    jpg = make_jpeg(photos / "a.jpg")

    def sync_like():
        kept.mkdir(parents=True)
        shutil.copy2(jpg, kept / "a.jpg")
        write_tags(jpg, {"IPTC:Headline": "from raw"})

    _, changes = _run_and_diff([jpg], sync_like)
    changes[0]["kept"], changes[0]["kept_rel"] = True, "a.jpg"
    write_tags(jpg, {"IPTC:Headline": "hand edit"})
    result = snapshots.undo_changes(changes, kept_dir=str(kept))
    assert result["skipped"] == [{"path": str(jpg), "what": "file", "reason": "changed since"}]
    assert read_tag(jpg, "IPTC:Headline") == "hand edit"


def test_snapshot_batches_large_list(tmp_path):
    first = make_jpeg(tmp_path / "f0.jpg", {"IPTC:Headline": "h"})
    files = [first] + [shutil.copy(first, tmp_path / ("f%d.jpg" % i)) for i in range(1, 450)]
    calls = []
    data, skipped = snapshots.snapshot([str(f) for f in files], progress=lambda i, n: calls.append((i, n)),
                                       batch=200)
    assert len(data) == 450 and skipped == []
    assert calls == [(200, 450), (400, 450), (450, 450)]


def test_snapshot_handles_newline_names(tmp_path):
    ok = make_jpeg(tmp_path / "ok.jpg", {"IPTC:Headline": "a"})
    odd = tmp_path / "bad\nname.jpg"
    shutil.copy(ok, odd)
    data, skipped = snapshots.snapshot([str(ok), str(odd)])
    assert skipped == [] and data[str(odd)]["IPTC:Headline"] == "a"
    _, changes = _run_and_diff([odd], lambda: write_tags(odd, {"IPTC:Headline": "b"}))
    snapshots.undo_changes(changes)
    assert read_tag(odd, "IPTC:Headline") == "a"


def test_changes_file_round_trip(tmp_path):
    changes = [{"path": "/x/é.jpg", "new_path": None, "tags": {"IPTC:Keywords": [None, ["a"]]},
                "state": {"size": 1, "mtime_ns": 2}, "kept": False}]
    path = tmp_path / "changes.json.gz"
    snapshots.write_changes(str(path), changes)
    assert snapshots.read_changes(str(path)) == changes


def test_undo_keeps_fields_exiftool_drops_with_a_record(tmp_path):
    # A photo whose IPTC application record holds only its version number:
    # deleting the field a run added empties the record, and exiftool then
    # drops the version too. Undo must put it back.
    jpg = make_jpeg(tmp_path / "a.jpg")
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-IPTC:ApplicationRecordVersion=0", str(jpg)],
                   check=True)
    original = _snap([jpg])
    assert original[str(jpg)].get("IPTC:ApplicationRecordVersion") == "0"
    _, changes = _run_and_diff([jpg], lambda: write_tags(jpg, {"IPTC:Credit": "X"}))
    result = snapshots.undo_changes(changes)
    assert result["skipped"] == []
    assert _snap([jpg]) == original


def test_undo_iptc_record_without_envelope(tmp_path):
    # Some apps write an IPTC application record with no envelope record.
    # A run adds a field (exiftool adds EnvelopeRecordVersion with it); undo
    # must leave exactly the original record: version kept, no envelope.
    jpg = make_jpeg(tmp_path / "a.jpg")
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-n", "-IPTC:ApplicationRecordVersion=0",
                    str(jpg)], check=True)
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-IPTC:EnvelopeRecordVersion=", str(jpg)], check=True)
    original = _snap([jpg])
    assert "IPTC:EnvelopeRecordVersion" not in original[str(jpg)]
    assert original[str(jpg)].get("IPTC:ApplicationRecordVersion") == "0"
    # Like the scripts' UTF-8 IPTC writes: setting the character set creates the envelope
    _, changes = _run_and_diff([jpg], lambda: write_tags(jpg, {"IPTC:Credit": "Ж"}))
    assert "IPTC:EnvelopeRecordVersion" in changes[0]["tags"]
    snapshots.undo_changes(changes)
    assert _snap([jpg]) == original



def _raw(path, tag):
    return subprocess.run(["exiftool", "-s3", "-" + tag, str(path)], capture_output=True, text=True).stdout.strip()


def test_undo_keeps_numeric_looking_text_exact(tmp_path):
    jpg = make_jpeg(tmp_path / "a.jpg", {"IPTC:Headline": "1.50", "IPTC:ObjectName": "-0",
                                         "IPTC:Keywords": ["5.10", "1e3", "007"], "XMP-dc:Rights": "2024.10"})
    raw_before = {t: _raw(jpg, t) for t in ("IPTC:Headline", "IPTC:ObjectName", "IPTC:Keywords", "XMP-dc:Rights")}
    assert raw_before["IPTC:Headline"] == "1.50" and raw_before["IPTC:ObjectName"] == "-0"
    _, changes = _run_and_diff([jpg], lambda: write_tags(jpg, {"IPTC:Headline": "x", "IPTC:ObjectName": "x",
                                                               "IPTC:Keywords": ["x"], "XMP-dc:Rights": "x"}))
    result = snapshots.undo_changes(changes)
    assert result["skipped"] == []
    assert {t: _raw(jpg, t) for t in raw_before} == raw_before


def test_diff_records_renames_of_files_without_snapshot(tmp_path):
    clip = tmp_path / "GH010137.MP4"
    clip.write_bytes(b"not a photo")
    renamed = tmp_path / "20240501-GH010137.MP4"
    clip.rename(renamed)
    changes = snapshots.diff({}, {}, [(str(clip), str(renamed))])
    assert changes == [{"path": str(clip), "new_path": str(renamed), "tags": {}, "state": None, "kept": False,
                        "seq": 0}]
    result = snapshots.undo_changes(changes)
    assert result["renamed_back"] == 1 and clip.exists() and not renamed.exists()


def test_undo_reports_lost_thumbnail_and_leaves_ifd1_alone(tmp_path):
    thumb = make_jpeg(tmp_path / "t.jpg", size="16x12")
    jpg = make_jpeg(tmp_path / "a.jpg", {"EXIF:Artist": "Jane"})
    subprocess.run(["exiftool", "-q", "-overwrite_original", "-ThumbnailImage<=%s" % thumb, str(jpg)], check=True)
    _, changes = _run_and_diff([jpg], lambda: subprocess.run(
        ["exiftool", "-q", "-overwrite_original", "-EXIF:all=", str(jpg)], check=True))
    result = snapshots.undo_changes(changes)
    assert {"path": str(jpg), "what": "embedded thumbnail", "reason": "can't be restored"} in result["skipped"]
    assert read_tag(jpg, "EXIF:Artist") == "Jane"
    validate = subprocess.run(["exiftool", "-validate", "-warning", "-a", str(jpg)], capture_output=True, text=True)
    assert "IFD1" not in validate.stdout, validate.stdout


def test_undo_never_touches_files_outside_its_folder(tmp_path):
    inside, outside = tmp_path / "run_folder", tmp_path / "elsewhere"
    jpg = make_jpeg(outside / "a.jpg", {"IPTC:Headline": "old"})
    _, changes = _run_and_diff([jpg], lambda: write_tags(jpg, {"IPTC:Headline": "new"}))
    inside.mkdir()
    result = snapshots.undo_changes(changes, folder=str(inside))
    assert result["skipped"] == [{"path": str(jpg), "what": "file", "reason": "outside this folder"}]
    assert read_tag(jpg, "IPTC:Headline") == "new"
