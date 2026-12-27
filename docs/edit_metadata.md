# edit_metadata.sh

Set a photo's headline, caption, keywords, star rating and GPS position in place. The web UI's viewer runs it as its hidden **Edit metadata** step, so every edit is a recorded run that can be undone.

## Fields

Each field is written to its IPTC and XMP twins, so Lightroom, Bridge and PhotoShell agree. Only the fields you give are touched; an empty value removes the field.

| Option | Tags written |
|---|---|
| `--headline TEXT` | `IPTC:Headline`, `XMP-photoshop:Headline` |
| `--caption TEXT` | `IPTC:Caption-Abstract`, `XMP-dc:Description` (never `EXIF:ImageDescription`, which holds the technical summary) |
| `--keywords "a, b"` | `IPTC:Keywords`, `XMP-dc:Subject` (the list is replaced) |
| `--rating N` | `XMP-xmp:Rating`: 1–5 stars, 0 none, −1 rejected (as Lightroom does) |
| `--gps LAT,LON` | EXIF `GPSLatitude`/`GPSLongitude` with their N/S/E/W references (any XMP copy is removed), in signed decimal degrees (south and west negative) rounded to 6 decimals. Where a file's EXIF can't be written (multi-segment EXIF) the position goes to `XMP:GPSLatitude`/`XMP:GPSLongitude`, which carry their own sign, and the log says so |
| `--clear-gps` | removes the position (EXIF and XMP) |

The position is read back as a signed number and must match within 0.000001°. Set GPS Location writes positions the same way (`ps_write_gps` in `scripts/lib/common.sh`). Where EXIF can't be written and the file already held an older EXIF position, that copy is removed so the two can't disagree; if it can't be removed either, the file is reported as failed ("GPS in XMP; the file's EXIF still holds an older position", exit 3), and the run can still be undone.

## RAW files: XMP sidecars

For a proprietary camera RAW (NEF, NRW, CR2, CR3, ARW, ORF, RAF, RW2, PEF, SRW, X3F; not DNG) the edit may go to its XMP sidecar, `<name>.xmp` beside it, which is where Lightroom and Bridge read a RAW's metadata (`ps_edit_target` in `scripts/lib/common.sh`):

1. The RAW **has a sidecar**: the edit goes into it, merged (everything else there, Lightroom's develop settings included, is kept).
2. The RAW **came in through `ingest_card.sh`** (its shoot's `.photoshell/ingested.jsonl` names the shot) and `PHOTOSHELL_RAW_EDITS` isn't `inside`: a new sidecar is made from the RAW's own XMP, then edited.
3. Otherwise the RAW itself is written, as for any other file.

A sidecar gets each field's XMP twin only (`XMP-photoshop:Headline`, `XMP-dc:Description`, `XMP-dc:Subject`, `XMP-xmp:Rating`) and the position as signed `XMP-exif:GPSLatitude`/`GPSLongitude`. The log names it: `OK    DSC_0001.NEF (in DSC_0001.xmp)`. A dry run names the sidecar it would use without making it.

Clearing a field (an empty value, `--clear-gps`) through a sidecar also removes it from the RAW file itself when the RAW holds it, since PhotoShell shows the RAW's own value wherever its sidecar has none: `OK    DSC_0001.NEF (in DSC_0001.xmp; cleared in the RAW file too)`.

## Protect RAW originals

With Protect RAW originals on (`PHOTOSHELL_RAW_PROTECT=1`, else the web UI's setting in `settings.json`, else on), a camera file's bytes never change (`scripts/lib/raw_protect.py`):

- A RAW's edit goes to its sidecar: an existing one, or a new one for a RAW PhotoShell ingested or whose shoot allows sidecars. An older RAW without one, and a DNG (unless its shoot allows edits inside DNGs), is refused before anything is written: a `REFUSED name: reason` line, an `@@refused` line, exit 4.
- Clearing a value the RAW itself holds **hides it in PhotoShell** instead of clearing it in the RAW: `OK    DSC_0001.NEF (in DSC_0001.xmp; hidden in PhotoShell: caption)`. The marker goes in `<folder>/.photoshell/hidden.json`, journaled around the sidecar write (a failed write leaves the markers as they were). A set replaces a marker.
- `--restore FIELD`: the camera file's own value shows again (the marker goes).
- `--conflict FIELD keep|use`: a value another app wrote into the sidecar after the field was hidden: keep it hidden, or use the new value.

Fields: `caption`, `headline`, `keywords`, `rating`, `gps`, `city`, `state`, `country`, `copyright`, `creator`, `credit`, `title`, `source`, `creator_contact`, `alt_text`, `sublocation`.

## Options

- `-n`, `--dry-run`: show what would change; write nothing.
- `--files-from LIST`: edit the files listed in LIST (one path per line).
- `--values-from FILE`: give each photo its own values instead of the field options (which it can't be combined with). FILE holds one JSON object per line: `{"file": PATH, "headline": …, "caption": …, "keywords": [ … ], "rating": N, "gps": [lat, lon] or null}`, each field optional. The photos edited are the ones listed (`FILE…` or `--files-from`; a listed photo without an entry is skipped), or else the entries' own files. Every entry is checked before anything is written. The web UI's inbox approvals and map placements use this, so approving many photos is one run and one undo.

After writing, each file is read back. A field its format can't hold (WebP and GIF take XMP but not IPTC) is reported as "not stored" and counts as a failure (exit 3).

A proprietary RAW file (NEF, CR2, ARW…) may be written through its XMP sidecar instead: see [RAW files: XMP sidecars](#raw-files-xmp-sidecars). Lightroom and Bridge read stars on those files only from `.xmp` sidecars.

## Examples

```bash
scripts/edit_metadata.sh --rating 4 IMG_0001.jpg IMG_0002.jpg
scripts/edit_metadata.sh --headline "Sunrise" --keywords "beach, sunrise" DSCF1397.jpg
scripts/edit_metadata.sh --caption "" IMG_0003.jpg        # remove the caption
scripts/edit_metadata.sh --gps -38.7745,-75.1393 IMG_0004.jpg
scripts/edit_metadata.sh --values-from approvals.jsonl  # each photo its own caption
```

Exit status: 0 all edited, 1 usage error, 3 some files failed.

## From the web UI

The viewer's fields and the star and flag keys (`0`–`5`, `X`, `U`; and `P`, which is a catalog change, not this script) run this script as the hidden **Edit metadata** step through the normal run path: the folder's lock, a before/after record and an entry in the Runs tab, so each edit can be undone. Edits are sent one at a time, in order; an edit made while a run holds the folder waits for it. The page never adds this step to the visible pipeline. The map's placements use it too (`edit_fields.gps`: `[latitude, longitude]`, or `null` to remove the position). An `edit_values` request (`[{"file": …, "fields": {…}}]`, instead of `edit_fields` and `files`) gives each photo its own fields in one run; the values are kept with the run as `values.jsonl`. An entry's `expect` (`{field: value}`, what the page showed) leaves out a field whose value changed since; the reply's `changed_since` names them, and a request left with nothing to write starts no run (`job_id: null`). The web UI's setting **Settings › RAW edits** sets `PHOTOSHELL_RAW_EDITS`; an edit run also records each RAW's sidecar, so undo removes a sidecar the edit made (if it's unchanged since) or puts an existing one's fields back.
