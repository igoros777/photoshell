# edit_metadata.sh

Set a photo's headline, caption, keywords and star rating in place. The web UI's viewer runs it as its hidden **Edit metadata** step, so every edit is a recorded run that can be undone.

## Fields

Each field is written to its IPTC and XMP twins, so Lightroom, Bridge and PhotoShell agree. Only the fields you give are touched; an empty value removes the field.

| Option | Tags written |
|---|---|
| `--headline TEXT` | `IPTC:Headline`, `XMP-photoshop:Headline` |
| `--caption TEXT` | `IPTC:Caption-Abstract`, `XMP-dc:Description` (never `EXIF:ImageDescription`, which holds the technical summary) |
| `--keywords "a, b"` | `IPTC:Keywords`, `XMP-dc:Subject` (the list is replaced) |
| `--rating N` | `XMP-xmp:Rating`: 1–5 stars, 0 none, −1 rejected (as Lightroom does) |

## Options

- `-n`, `--dry-run`: show what would change; write nothing.
- `--files-from LIST`: edit the files listed in LIST (one path per line).

After writing, each file is read back. A field its format can't hold (WebP and GIF take XMP but not IPTC) is reported as "not stored" and counts as a failure (exit 3).

RAW files are written in place, like PhotoShell's other steps. Lightroom and Bridge read stars on proprietary RAW files (NEF, CR2, ARW…) only from `.xmp` sidecars, which PhotoShell doesn't write yet.

## Examples

```bash
scripts/edit_metadata.sh --rating 4 IMG_0001.jpg IMG_0002.jpg
scripts/edit_metadata.sh --headline "Sunrise" --keywords "beach, sunrise" DSCF1397.jpg
scripts/edit_metadata.sh --caption "" IMG_0003.jpg        # remove the caption
```

Exit status: 0 all edited, 1 usage error, 3 some files failed.

## From the web UI

The viewer's fields and the star and flag keys (`0`–`5`, `X`, `U`; and `P`, which is a catalog change, not this script) run this script as the hidden **Edit metadata** step through the normal run path: the folder's lock, a before/after record and an entry in the Runs tab, so each edit can be undone. Edits are sent one at a time, in order; an edit made while a run holds the folder waits for it. The page never adds this step to the visible pipeline.
