# ingest_card.sh

`ingest_card.sh` copies a camera card into a shoot in Create Project Folders' layout. Each file goes to the folder for its camera and type, every copy is checked against the card, nothing in the shoot is overwritten, and the card itself is never written to.

## Why This Script Exists

A card dump by hand means making the shoot's folders, sorting NEF from JPG from video, remembering which files an earlier dump already copied, and trusting that every copy is whole. This script does all of it in one pass, and its dry run (`-n`) shows the whole plan first.

## What The Script Does

1. **Finds the photos:** the card's `DCIM` folder (any case) and everything below it. With a `DCIM` folder, the files directly on the card are listed too, such as Nikon's `NIKON001.DSC`. Hidden and system folders (`System Volume Information`, `.Trashes`) are skipped.
2. **Reads the card's EXIF once** (one exiftool call; no file is hashed for the plan).
3. **Routes each file by camera.** The EXIF Model is matched to the config's equipment names, comparing without case, spaces, hyphens and the brand. "NIKON Z 9" → `Z9`, "NIKON D750" → `D750`, "X-T3" → `X-T3`. The category is the one that lists the equipment (`photo_cameras/Z9`).
   - A camera the config doesn't list goes to `photo_cameras/<model without the brand>` (Canon EOS R5 → `photo_cameras/EOSR5`), and the plan says so. `--camera "MODEL=category/equipment"` sends it elsewhere.
   - A file without a camera model (most videos) takes its folder's camera.
4. **Routes each file by type:**

   | Type | Goes to |
   |------|---------|
   | NEF, NRW, CR2, CR3, ARW, ORF, RAF, RW2, PEF, SRW, X3F | `photos/raw` |
   | DNG | `photos/dng` when the category has it, else `photos/raw` |
   | JPG, HEIC/HEIF/HIF, TIFF | `photos/jpg` |
   | MOV, MP4, M4V, NEV, MTS, M2TS, AVI, INSV (and files named like a video) | `videos/original` |
   | anything else | left on the card, listed |

5. **Names the shoot.** With `--library` and `--name`, the shoot is `<library>/<date> <name>`. The date is `--date`, or the earliest capture date on the card.

## Usage

```bash
# What would happen (nothing is copied or created)
ingest_card.sh /mnt/cdrom --library /photos --name "Winterthur" -n

# Into a new shoot dated by the card
ingest_card.sh /mnt/cdrom --library /photos --name "Winterthur"

# Into an existing shoot, with a camera the config doesn't list
ingest_card.sh /mnt/cdrom --shoot "/photos/2026-10-10 Winterthur" --camera "Canon EOS R5=photo_cameras/R5"
```

On WSL a card is a Windows drive letter mounted with drvfs: `sudo mkdir -p /mnt/d && sudo mount -t drvfs D: /mnt/d`. The web UI finds a mounted drive by its letter (`D:\`) wherever it is mounted.

## Options

| Option | Meaning |
|--------|---------|
| `--shoot DIR` | Add to this existing shoot |
| `--library DIR --name NAME` | Create the shoot `<date> <name>` in this folder |
| `--date YYYY-MM-DD` | The new shoot's date (default: the card's earliest capture date) |
| `--camera "MODEL=CATEGORY/EQUIPMENT"` | Where a camera's files go (repeatable) |
| `--config FILE` | Create Project Folders config (default `scripts/photofolders.config.sh`) |
| `-n`, `--dry-run` | Show the plan; copy nothing |

## Machine Lines

With `PHOTOSHELL_PROGRESS=1` (the web UI sets it) the plan is printed as one JSON line per card file, then a summary:

```
@@ingest {"src", "dest", "action": "copy"|"skip"|"clash"|"other", "camera", "equipment", "kind": "raw"|"jpg"|"dng"|"video"|"other", "size", "id"}
@@ingest-summary {"shoot", "date", "cameras": {model: {equipment, unknown, raw, jpg, video, skip, bytes}}, "copy", "skip", "other", "bytes", "free"}
```

`id` is the shot's identity as PhotoShell's run records keep it: capture time with sub-seconds, camera model and image size. A file without one (most videos) is known by its name and size.

## Exit Codes

`0` done, `1` usage error, `3` some files failed.
