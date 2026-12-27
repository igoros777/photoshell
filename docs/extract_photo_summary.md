# extract_photo_summary.sh

`extract_photo_summary.sh` reads EXIF data from one image, builds a concise human-readable technical summary, and writes that summary into common comment/description metadata fields.

![](../images/1scfw87n3m0zain63cj2bkd07o1.jpg)

## Why This Script Exists

Photo files often contain rich EXIF data, but it is spread across many tags and not easy to scan quickly inside DAM tools or file viewers.

This script creates a single compact summary string so each file carries a quick "what/when/where/how shot" description directly in metadata.

It is useful for:

- faster browsing and filtering in catalog tools,
- consistent captions for archival workflows,
- improving portability of key metadata across apps.

## What The Script Does

Given one input image file, it:

1. Validates input file existence.
2. Extracts camera/lens/exposure/image/date/GPS metadata using `exiftool`.
3. Converts capture time into a human-friendly phrase (for example: `Feb 5, 2026, late Wed afternoon`).
4. Reverse-geocodes GPS coordinates through geocod.io.
5. Builds a single summary line.
6. Writes that summary into the EXIF fields only:
   - `EXIF:ImageDescription`
   - `EXIF:UserComment`

   The script does NOT write to IPTC fields. `IPTC:Caption-Abstract` is reserved for the AI-generated description (written by `annotate_photos_with_ollama.sh`). This separation ensures the technical summary and the AI description never overwrite each other.

   On files with multi-segment EXIF (e.g. Nikon Z exports) where direct EXIF writes fail, the script falls back to writing `XMP:Description` and `XMP:UserComment` so the data is preserved outside the EXIF APP1 segments.

## Summary Format

The script outputs and writes a line in this shape:

```text
<Model> | <Lens> | ISO: <ISO> | <Aperture> | <Shutter> | <Focal Length> | WB: <White Balance> | Metering: <Metering> | Flash: <Flash> | ExpComp: <Exposure Compensation> | <Resolution> | <Human Date> | <Location>
```

Missing metadata is replaced with `N/A` when possible.

### Example:

~~~bash
iPhone 14 Pro Max | iPhone 14 Pro Max back triple camera 9mm f/2.8 | ISO: 32 | f/2.8 | 1/215 | 9.0 mm | WB: Auto | Metering: Multi-segment | Flash: Off, Did not fire | ExpComp: 0 EV | 4032x3024 | Oct 31, 2024, late Thu afternoon | 1684 Hyner View Rd, Renovo, PA 17764
~~~

![](https://github.com/igoros777/photoshell/raw/main/images/HBIYw6OWwAARoDK.jpg)

## Requirements

- Bash
- `exiftool`
- `curl`
- `jq`
- Internet access for reverse geocoding
- Valid geocod.io API key configured in the script or as an environmental variable.

## Usage

Summarise the JPEGs in a folder (default: the current folder), or specific files:

```bash
./scripts/extract_photo_summary.sh /photos/2026-06
./scripts/extract_photo_summary.sh /path/to/photo.jpg
./scripts/extract_photo_summary.sh -n --location "Lewes, DE" /photos/2026-06   # preview only
```

## Geocoding Behavior

- Reads `GPSLatitude,GPSLongitude` from EXIF.
- Calls geocod.io reverse endpoint (`/reverse`) for formatted address.
- If first lookup fails, retries with slightly reduced coordinate precision.
- Without GPS, without `GEOCODIO_API_KEY`, or when the lookup fails, the location is your `--location` value or `Unknown Location`.
- Lookups are cached in `~/.cache/photoshell/` (`PHOTOSHELL_CACHE_DIR`), so nearby photos and re-runs do not spend your API quota.

## Safety Notes

- Metadata writes use `exiftool -overwrite_original` (original file is replaced).
- Test on copied files first if you need a reversible workflow.

## Known Limitations

- Requires network for accurate location text.
- Reverse geocoding result quality depends on GPS precision and geocod.io coverage.
- Writing multiple caption/comment tags may overwrite existing descriptive text.

## Common options and exit status

This script follows the shared PhotoShell conventions (see the README, "Script conventions").

- `FOLDER` or `FILE...`: what to summarise (default: the current folder).
- `-r`, `--recursive`: include subfolders. `-t`, `--types`: file types (default `jpg,jpeg`).
- `-n`, `--dry-run`: print each summary without writing it.
- `--files-from FILE`: process only the files listed in FILE (one per line, relative to the list's folder; blank lines and `#` comments ignored). Missing entries count as failures.
- Exit status: `0` every file succeeded, `1` usage or fatal error, `3` finished but some files failed (the web UI shows that step in yellow with a warning).


## Protect RAW originals

The summary lives in EXIF fields (`ImageDescription`, `UserComment`) a RAW's sidecar can't hold, so with Protect RAW originals on a protected camera file is skipped with a line ("the summary lives in EXIF fields a sidecar can't hold").
