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

The position is read back as a signed number and must match within 0.000001°. Set GPS Location writes positions the same way (`ps_write_gps` in `scripts/lib/common.sh`).

## Options

- `-n`, `--dry-run`: show what would change; write nothing.
- `--files-from LIST`: edit the files listed in LIST (one path per line).
- `--values-from FILE`: give each photo its own values instead of the field options (which it can't be combined with). FILE holds one JSON object per line: `{"file": PATH, "headline": …, "caption": …, "keywords": [ … ], "rating": N, "gps": [lat, lon] or null}`, each field optional. The photos edited are the ones listed (`FILE…` or `--files-from`; a listed photo without an entry is skipped), or else the entries' own files. Every entry is checked before anything is written. The web UI's inbox approvals and map placements use this, so approving many photos is one run and one undo.

After writing, each file is read back. A field its format can't hold (WebP and GIF take XMP but not IPTC) is reported as "not stored" and counts as a failure (exit 3).

RAW files are written in place, like PhotoShell's other steps. Lightroom and Bridge read stars on proprietary RAW files (NEF, CR2, ARW…) only from `.xmp` sidecars, which PhotoShell doesn't write yet.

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

The viewer's fields and the star and flag keys (`0`–`5`, `X`, `U`; and `P`, which is a catalog change, not this script) run this script as the hidden **Edit metadata** step through the normal run path: the folder's lock, a before/after record and an entry in the Runs tab, so each edit can be undone. Edits are sent one at a time, in order; an edit made while a run holds the folder waits for it. The page never adds this step to the visible pipeline. The map's placements use it too (`edit_fields.gps`: `[latitude, longitude]`, or `null` to remove the position). An `edit_values` request (`[{"file": …, "fields": {…}}]`, instead of `edit_fields` and `files`) gives each photo its own fields in one run; the values are kept with the run as `values.jsonl`.
