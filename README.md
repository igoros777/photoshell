# PhotoShell
PhotoShell is a practical Bash toolkit for photographers who need fast, repeatable metadata workflows on local files.

It focuses on common archive-cleanup tasks such as repairing missing GPS tags, generating standardized metadata summaries, and renaming photos/videos into searchable, context-rich filenames.

![](./images/fjgstzwvekzs316k0a3q5pdlu2c.jpg)

The scripts are designed for batch processing in a working directory and are built around `exiftool` and a small set of standard CLI utilities.

**New here?** See the [Quick Start Guide](QSG.md) to get up and running in 10 minutes.

And in case you like photography, here are some of mine: https://fieldexposure.com/

![](https://github.com/igoros777/photoshell/blob/main/images/aaqduotbsealmsv3j3poxesw0uf.jpg?raw=true)

## Example Workflow: Back From A Trip (Mixed GPS + Non-GPS Cameras)
Scenario:
- Cameras used: iPhone + DJI drone + GoPro (GPS-capable), Fujifilm X-T3 + Nikon D750 (limited/no GPS).
- Goal: keep untouched originals, build a working set, fill GPS gaps, cull, annotate, rename, and prepare exports.

```bash
# repo checkout location
PHOTOSHELL="$HOME/src/photoshell"

# project location
PROJECT="2026-02_iceland_ring_road"
ROOT="$HOME/Pictures/Photography"
PROJECT_DIR="$ROOT/$PROJECT"
```

1. Create the project folder tree.
```bash
bash "$PHOTOSHELL/scripts/photofolders.sh" "$PROJECT" --root "$ROOT"
# Windows alternative:
# scripts\photofolders.bat "%PROJECT%" --root "D:\Photos"
```

2. Ingest cards into `originals/...` folders (example copy targets).
```bash
rsync -av /media/cards/FUJI/ "$PROJECT_DIR/originals/photo_cameras/X-T3/photos/raw/"
rsync -av /media/cards/NIKON/ "$PROJECT_DIR/originals/photo_cameras/D750/photos/raw/"
rsync -av /media/phone/DCIM/ "$PROJECT_DIR/originals/cell_phones/iPhone/photos/jpg/"
rsync -av /media/dji/DCIM/ "$PROJECT_DIR/originals/drones/DJI/photos/jpg/"
rsync -av /media/gopro/DCIM/ "$PROJECT_DIR/originals/video_cameras/GoPro/videos/original/"
```

3. Build one JPEG working timeline across cameras (so GPS-capable files can donate coordinates).
```bash
mkdir -p "$PROJECT_DIR/processed/photos/working/all_cameras_jpg"
rsync -av "$PROJECT_DIR/originals/photo_cameras/X-T3/photos/jpg/" "$PROJECT_DIR/processed/photos/working/all_cameras_jpg/"
rsync -av "$PROJECT_DIR/originals/photo_cameras/D750/photos/jpg/" "$PROJECT_DIR/processed/photos/working/all_cameras_jpg/"
rsync -av "$PROJECT_DIR/originals/cell_phones/iPhone/photos/jpg/" "$PROJECT_DIR/processed/photos/working/all_cameras_jpg/"
rsync -av "$PROJECT_DIR/originals/drones/DJI/photos/jpg/" "$PROJECT_DIR/processed/photos/working/all_cameras_jpg/"
```

4. Fill missing GPS from nearest-in-time donor photos.
```bash
cd "$PROJECT_DIR/processed/photos/working/all_cameras_jpg"
bash "$PHOTOSHELL/scripts/gps_gap_fill.sh" --dry-run
bash "$PHOTOSHELL/scripts/gps_gap_fill.sh"
```

5. Cull blur and keep the sharpest frame per scene.
```bash
bash "$PHOTOSHELL/scripts/detect_blurry_photos.sh" \
  --mode all \
  --input "$PROJECT_DIR/processed/photos/working/all_cameras_jpg" \
  --analyzed-dir "$PROJECT_DIR/processed/photos/working/blur_analyzed" \
  --scenes-dir "$PROJECT_DIR/processed/photos/working/scenes" \
  --selected-dir "$PROJECT_DIR/processed/photos/working/selected" \
  --time-gap 8 \
  --visual-threshold 0.12 \
  --clean
```

6. Write concise EXIF/IPTC summaries, then enrich with Ollama (description and optional keywords workflows).
```bash
export GEOCODIO_API_KEY="YOUR_GEOCODIO_API_KEY"
find "$PROJECT_DIR/processed/photos/working/selected" -maxdepth 1 -type f \( -iname "*.jpg" -o -iname "*.jpeg" \) -print0 | \
  xargs -0 -I{} bash "$PHOTOSHELL/scripts/extract_photo_summary.sh" "{}"

bash "$PHOTOSHELL/scripts/annotate_photos_with_ollama.sh" \
  -r \
  --prompt-id 1 \
  -m gemma3:27b \
  "$PROJECT_DIR/processed/photos/working/selected"

# Optional: populate IPTC Keywords only where empty.
bash "$PHOTOSHELL/scripts/annotate_photos_with_ollama.sh" \
  --keywords \
  -r \
  --prompt-id 1 \
  -m gemma3:27b \
  "$PROJECT_DIR/processed/photos/working/selected"
```

7. Generate a proof sheet and search metadata text.
```bash
bash "$PHOTOSHELL/scripts/contact_sheet.sh" \
  -s "$PROJECT_DIR/processed/photos/working/selected" \
  -t 320 \
  --theme dark \
  -o "$PROJECT_DIR/processed/photos/exports/web/contact_sheet_trip.jpg"

bash "$PHOTOSHELL/scripts/search_exif_iptc.sh" \
  -q "waterfall" \
  -f "Caption-Abstract,UserComment,Keywords" \
  -m image \
  "$PROJECT_DIR/processed/photos/working/selected"

# Optional fuzzy matching with fzf:
bash "$PHOTOSHELL/scripts/search_exif_iptc.sh" \
  -q "watrfal" \
  --fzf \
  --fzf-cutoff 3 \
  "$PROJECT_DIR/processed/photos/working/selected"
```

8. Rename photos and GoPro videos with timestamp/location-rich names.
```bash
cd "$PROJECT_DIR/processed/photos/working/selected"
bash "$PHOTOSHELL/scripts/geo_rename_photos.sh" --structure daily --dry-run
bash "$PHOTOSHELL/scripts/geo_rename_photos.sh" --structure daily

cd "$PROJECT_DIR/originals/video_cameras/GoPro/videos/original"
bash "$PHOTOSHELL/scripts/gopro_geo_rename.sh"
```

9. After editing exports, sync metadata from originals and rename exports to source-aligned names.
```bash
bash "$PHOTOSHELL/scripts/sync_exif_and_rename.sh" \
  "$PROJECT_DIR/processed/photos/exports/full" \
  --orig-dir "$PROJECT_DIR/originals/photo_cameras/X-T3/photos/raw" \
  --dry-run

bash "$PHOTOSHELL/scripts/sync_exif_and_rename.sh" \
  "$PROJECT_DIR/processed/photos/exports/full" \
  --orig-dir "$PROJECT_DIR/originals/photo_cameras/X-T3/photos/raw"
```

```mermaid
flowchart TD
    A[photofolders.sh / photofolders.bat<br/>Create project tree] --> B[Copy cards into originals/...]
    B --> C[Build combined JPG working set]
    C --> D[gps_gap_fill.sh<br/>Fill missing GPS]
    D --> E[detect_blurry_photos.sh<br/>Analyze + scene select]
    E --> F[extract_photo_summary.sh<br/>Write technical summary]
    F --> G[annotate_photos_with_ollama.sh<br/>Description mode: replace captions<br/>Keywords mode: fill empty IPTC Keywords]
    G --> H[contact_sheet.sh<br/>Build proof sheet]
    G --> I[search_exif_iptc.sh<br/>Find images by metadata text]
    G --> J[geo_rename_photos.sh<br/>Date/camera/location filenames]
    B --> K[gopro_geo_rename.sh<br/>Geo-rename MP4 clips]
    J --> L[External editing exports]
    L --> M[sync_exif_and_rename.sh<br/>Restore original metadata + names]
```

## Web UI

PhotoShell includes an optional Flask-based web interface: a photo-centric workspace where you look through a shoot (or search all of them), pick photos, and run steps on exactly those — with a preview first and undo afterwards.

### Quick Start

```bash
cd ui/flask
pip install -r requirements.txt
python3 app.py
# Open http://localhost:5050
```

Use `--host` and `--port` to customize the bind address (e.g., `python3 app.py --port 8080`).

The server listens on `127.0.0.1` only. Under WSL, a browser on the same Windows PC normally reaches it at `http://localhost:5050` (WSL forwards localhost); if it doesn't, start the server with `--host 0.0.0.0`. To use it from another machine, start it with `--host 0.0.0.0`: anyone who can reach the port can read and change your photos, so only do this on a trusted network. Extra host names used to reach the server go in `PHOTOSHELL_ALLOWED_HOSTS` (comma-separated). `--debug` turns on the Werkzeug debugger (localhost only).

### The workspace

One screen: the photos fill the middle, the steps are on the left (Run and Preview always in view), the clicked photo or step is on the right, and Runs / Log / Preview sit in a panel at the bottom. The header shows the open folder (click it for recent folders), its photo count, GPS share and dates, the library catalog's state and Settings. The last folder, recent folders, library, view, search and layout are remembered between visits.

- **Photos and subfolders** — the grid shows the folder's photos and every photo below it, each with its subfolder; "This level only" shows just the folder. Hidden folders, Blur's output folders and the Cull's `_rejects` folders are never listed (open one to see it). A shoot's **reference originals** (a folder named `originals` beside `processed`, as Create Project Folders makes) are left out of the grid, counts, searches, the map, the inbox and whole-folder runs; **Show originals (N)** brings them back for the open folder. Badges: picked, rejected (the photo is dimmed) or its stars, GPS, caption, keyword count, RAW, video, Blur score, stock-check results.
- **Viewer** — **Space** (or a double-click, or **Open** in the inspector) shows the photo full size: ←/→ step through the grid's photos, Home/End jump, Esc returns to the grid. Beside it, every tag grouped (Camera, Exposure, GPS, IPTC, XMP, File, Other) with a filter box, and the photo's headline, caption, keywords, stars and flags to edit in place: Enter (or leaving the field) saves, Esc reverts, **Ctrl/Cmd+Z** undoes the last change made there.
- **Stars, reject and pick** — as in Lightroom: `0`–`5` set the stars, `X` rejects, `P` picks, `U` clears the flags — on the photo in the viewer, or on the selected photos in the grid (one run for all of them). Stars and reject are written into the photo (`XMP:Rating`, −1 for rejected); picks are kept in the library catalog (XMP has no pick flag), so they need the library set in Settings. Every change is a recorded run, so the Runs tab can undo it; consecutive edits fold into one "Edits · N photos" row there.
- **Selection** — click, Shift-click (range), Ctrl/Cmd-click or Ctrl/Cmd+Space (toggle), Ctrl/Cmd-A (every matching photo), Esc (none), All / None / Invert. **Run and Preview act on the selected photos** — in one folder, or across subfolders and shoots (one undoable record per folder); with nothing selected, on every photo-holding folder below the open one. The Run button says what will happen ("Run 2 steps on 3 photos").
- **Coverage chips** — GPS 13/21 · Caption 0/21 · Keywords 2/21 · Headline 0/21 · Rated 3/21. A chip shows the photos missing that field (Rated: the photos with stars); "▸ Annotate" / "▸ Fill GPS" ticks the step that fills it in and selects those photos.
- **Pipeline** — the steps that will run, as a numbered list in the left column. **+ Add step** lists every step by group and puts it at its recommended place; drag a row (or its ↑/↓ buttons, or Alt+↑/↓) to reorder, × removes it, and its name opens its settings. Steps run in the order shown, and the order warning still flags risky orders. Presets save the list and its order.
- **Copy selected to…** — copies the selected photos into another folder, never overwriting ("a (2).jpg").
- **Cull** — a tab beside the grid for the first pass after a card dump, before Lightroom. A RAW and its JPG are one shot; shots are grouped in **scenes** (no more than 5 s apart and alike) or, with **Group: by similarity**, in near-duplicate groups across the folder; the sharpest of each is marked **best**. ←/→ move within a scene, ↑/↓ between scenes; `0`–`5`, `X`, `P`, `U` act on both files of the shot; **Space** opens the viewer, **Z** a 100% crop at the camera's focus point, **Shift+X** rejects the rest of the scene. **Pick suggested best** picks every scene's best (5 stars without a library). **Move N rejects…** moves every rejected shot, NEF, JPG and sidecar together, to `<shoot>/_rejects/` (outside `originals/`, so Lightroom doesn't import them), in one run Runs › Undo moves back. Scores are kept in the folder's `.photoshell/cull.json`; a photo's near-duplicates are also listed under **Similar** in the viewer.
- **Map** — the photos the grid shows, by position, coloured by camera. The **No GPS** tray lists the ones without a position: drag one (or a selection) onto the map, drag a marker to move a photo, or **Place selected photos…** and click a point (Enter: the centre). Each placement is an undoable edit.
- **AI inbox** — Annotate's text waits in the **Inbox** tab (and under the viewer's fields) instead of being written: edit it, **Approve** (one photo, or **Approve all** in one run) or **Discard**. A full export's copies (same-named Instagram versions under `processed/`) get what you approve or place on the map.
- **Ingest from card** — in the folder menu: pick the card (a drive letter like `D:\` is found wherever WSL mounted it) and a new shoot (date from the card, name) or an existing one; **Preview** lists per camera what's new, what the shoot already has and what stays on the card, then **Start** copies into the shoot's `originals/<category>/<camera>/photos/raw|jpg` or `videos/original` (Create Project Folders' layout), checking every copy (SHA-256), never overwriting and never writing the card. **Open for culling** opens the photos folder on the Cull tab.
- **RAW files and XMP sidecars** — stars, captions, keywords and GPS set on a NEF (or CR3, ARW…) go to its sidecar (`DSC_0001.xmp`) when it has one, or to a new one when PhotoShell ingested it; RAWs of older shoots are edited in the file as before (**Settings › RAW edits**). A sidecar's values win everywhere PhotoShell shows or searches the RAW, renames carry it along, and Lightroom reads it on import.
- **Offline places** — **Settings › Places** downloads the world's towns (GeoNames, about 10 MB, CC BY 4.0) once; Geo Rename, Set GPS Location, Photo Summary and GoPro rename then work without a Geocod.io key, without a network and outside the US and Canada.
- **Inspector** — the clicked photo's preview, one-line camera summary (`X-T3 · XF16-55 @ 23mm · f/8 · 1/250 · ISO 160 · 2021-07-04 06:08 · Lewes, DE`), headline, caption, keywords and GPS; or the clicked step's settings.

### Search

One search bar: **This folder** (and below) or **Library** (every shoot). Narrow by folder names with `in:` — `in:2025 fountain`, `in:"Longwood Gardens" sunrise` (every `in:` term must appear in the folder path below the library). Typing `in:` suggests folder names; `camera:` and `lens:` suggest values.

| Search for | Example |
|---|---|
| Words (name, caption, headline, keywords, description, place, camera, lens) | `sunrise`, `"golden hour"` |
| Folder | `in:2025`, `in:"Longwood Gardens"` |
| A field | `camera:X-T3`, `lens:16-55`, `kw:sunset`, `caption:barn`, `place:Lewes`, `file:DSC_` |
| Numbers | `iso:>3200`, `f:2.8..5.6`, `focal:35` |
| Dates | `date:2025-06`, `date:2025-06-01..2025-06-09` |
| Has / missing | `has:gps`, `!caption` (gps, caption, keywords, headline, description, rating) |
| Stars and flags | `rating:>=3`, `rating:5`, `rating:1..3`, `has:rating` (any stars), `!rating`, `is:reject`, `is:pick` |
| Media | `type:video` |
| Any metadata field | `tag:EXIF:LensModel=XF16-55`, `tag:Headline~^Sun` (regex) |
| EXIF or IPTC fields only | `exif:fujifilm`, `iptc:wedding` |
| Pattern | `/^DSC_\d+/` |

"This folder" uses the library catalog when the folder is indexed, and otherwise reads the photos with exiftool. **✨** turns a plain-language description into keywords with a local Ollama model and searches the catalog within the same scope and folder limits.

### Library and catalog

Set the library folder once in **Settings** (the folder holding all your shoots). Its SQLite catalog (`<library>/.photoshell/catalog.db`) is built, updated, pruned or removed there; it records each file's modification time, so **Update** re-indexes changed photos and drops deleted ones. Opening a folder inside the library updates it in the background, and every run updates the folders it changed. Catalog work never blocks runs.

### Steps and tools

- **Folder browser and drag-and-drop** — browse folders on the server, or drop one onto the page
- **Pipeline visualization** — watch steps light up as they run (pending → running → done/failed), with per-step progress
- **Step ordering validation** — warns if steps are in a suboptimal order (e.g., GPS Fill should run before Geo Rename)
- **Checks and advisories** — tool checks and pre-flight advisories (missing GPS, data that would be overwritten) behind a badge in the header
- **Ollama integration** — auto-discovers installed models, flags vision-capable models, validates that the Ollama server is running
- **Prompt management** — browse, preview, edit, and save prompts for the Ollama annotation workflows
- **Streaming logs** — line-based log streaming with line numbers, step header highlighting, and scroll-lock indicator
- **Set GPS location** — geocode a place name via Geocod.io and write GPS coordinates to photos, with optional randomized spread within a radius (miles, km, yards, meters) for natural distribution
- **GPS map** — interactive Leaflet.js map of what the grid shows, clustered markers colored by camera model, click markers for thumbnail + metadata popup, drag photos from the "No GPS" tray (or a marker) to geotag them (OpenStreetMap tiles, darkened to match the theme; set `PHOTOSHELL_TILE_URL` for another XYZ tile source)
- **Blur comparison** — before/after slider comparing blurriest vs sharpest photos per scene, with filmstrip navigation and blur score badges
- **Workflow presets** — save, load, and delete named workflow configurations as JSON presets
- **Preview, undo and run history** — see what the ticked steps would change before running them (and untick photos to leave out); every run is kept per folder with exactly what it changed, and can be undone (see below)
- **Metadata replace** — find and replace text across 20 EXIF/IPTC/XMP fields with keyword-aware handling, regex, case-insensitive matching, and field discovery
- **Copyright / Creator** — batch-write photographer name, copyright, email, website, credit, source to all photos with `%Y` year substitution
- **Consistency audit** — Ollama-powered detection of outliers in AI-generated descriptions (wrong event names, location mismatches, tone drift) with 4 selectable prompts
- **Photo viewer** — Space or a double-click shows the photo full size, with every tag grouped and filterable, Rotate (view only) and Download, and in-place editing of headline, caption, keywords, stars and flags
- **Contact sheet splitting** — automatically split large collections across multiple sheets (configurable max images per sheet); in a run across folders, one sheet covers them all
- **Stock compliance** — validate photos against stock agency submission rules (Shutterstock, Adobe Stock, Getty, Alamy, and 5 more) checking file size, dimensions, format, color space, and metadata. Per-file pass/fail/warning results shown as colored tags on thumbnails with a click-to-expand detail modal
- **Author profiles** — save and load photographer identity (name, copyright, email, website, credit, source) as named profiles in the Copyright/Creator step. Dropdown with email + URL preview, auto-fill copyright from author name
- **Create Project Folders** — wraps `photofolders.sh` to create standardized folder hierarchies with a visual equipment editor, config load/save, and dry-run preview
- **Backup** — create timestamped archives with size estimation. Compression options: none (default for photos), pigz (parallel, `-0` store mode), gzip, or auto-detect. Cancel button removes incomplete archives
- **Keyboard shortcuts** — `R` (run), `/` (folder), `V` (validate), `?` (help), `Space` (viewer), `0`–`5` / `X` / `P` / `U` (stars and flags, on the grid's selection in Thumbnails and on the focused shot in the Cull), `Ctrl/Cmd-A` (select all), `Esc` (close a dialog, clear the selection, or cancel a run); in the Cull also arrows, Home/End, `Z` and `Shift+X`
- **Completion sounds** — audio notification on pipeline success or failure

### Preview, undo and run history

- **Preview** (next to Run) dry-runs the ticked steps on the same photos Run would act on (the selection, if any) and shows, per step, each photo's field: *now* → *would become*, plus renames. Nothing is written and no AI model is called (AI fields show "written by the model"). Untick photos to leave them out, then **Apply to N photos** runs the same steps on the ticked photos only. Later steps are previewed against the photos as they are now.
- **Runs** (a tab of the bottom panel) lists every run for the folder, newest first, and survives page reloads and app restarts. **Changes** shows photo / field / before / after and renames; **Log** shows the run's log; a run still working after a reload is picked up again.
- **Undo this run** puts back every field the run changed and reverses its renames. A field changed again since the run (by hand, by another run or another app) is left alone and listed as skipped. Undo is itself a run, so it can be undone ("redone"). Sync EXIF & Rename keeps the exports it replaces for 14 days, so its undo restores them byte for byte; after that it restores fields and names only.
- **What isn't undone:** files a run creates (contact sheets, Blur's `analyzed`/`selected` folders, backups, catalog and Stock Compliance results). Undo restores EXIF, IPTC and XMP fields and file names; it can't bring back embedded data a step deletes outright, such as an embedded thumbnail or camera maker notes removed by Scrub with `all`. Changes and the undo log name anything that can't be restored. Runs made before 1.9.0 have no record.
- **Where it's kept:** `<photo folder>/.photoshell/runs/<run id>/` holds the run's log and what it changed (metadata only, never pixels). Runs are kept 90 days and at most 50 per folder; **Delete** removes one (it can't be undone after that).
- **Edits are runs too:** a headline, caption, keyword, star or reject change from the viewer, the grid or the Cull, a map placement and an approved AI suggestion are runs of the hidden **Edit metadata** step (`scripts/edit_metadata.sh`), and a pick or unpick is a recorded catalog change; the Cull's **Move rejects** is a run of the hidden **Move rejects** step (`scripts/move_rejects.sh`), recorded at the shoot and listed in the culled folder too. All are listed and undone like any run. Undo shows its progress and can be cancelled (what it restored so far is kept, and can be undone).
- **One run per folder:** a second run, preview or undo on a folder (or a parent or subfolder of it) that already has one running is refused with a "Show" link that opens the folder of the running one. Backups block runs in the folder they're archiving. An edit made while a run holds its folder waits for it ("Waiting for the run in this folder…") and is saved after it.
- If a folder can't hold run records (read-only), the app asks before running without undo.

### Design

The UI follows a DaVinci Resolve-inspired dark pro-tool aesthetic with warm amber accents, Inter + JetBrains Mono typography, and an information-dense layout. See [`DESIGN.md`](DESIGN.md) for the full design system specification.

## Scripts

### Script conventions

The photo-processing scripts share one helper, [`scripts/lib/common.sh`](scripts/lib/common.sh), and behave the same way:

| Option | Meaning |
|---|---|
| `FOLDER` (last argument) | Folder to process; default is the current folder |
| `-r`, `--recursive` / `--no-recursive` | Include subfolders (where it makes sense) |
| `-t`, `--types LIST` | File types, comma-separated (`--types` only where `-t` means something else) |
| `-n`, `--dry-run` | Show what would change; write nothing (Annotate makes no model calls) |
| `--files-from FILE` | Only the files listed in FILE, one per line (relative to the list's folder) |

- **Exit status:** `0` every file succeeded, `1` usage or fatal error, `3` finished but some files failed. In the web UI, a step that exits `3` turns yellow instead of green.
- **Progress:** with `PHOTOSHELL_PROGRESS=1` (the web UI sets it), scripts print `@@progress {"i":N,"n":M,"file":"name"}` lines; the pipeline strip shows `Step · N/M`.
- **Preview and undo lines:** with `PHOTOSHELL_PROGRESS=1`, a dry run also prints `@@plan {"file":...,"tag":...,"new":...}` for each field it would write, and the renaming scripts print `@@rename {"from":...,"to":...}`. The web UI sets `PHOTOSHELL_RUN_DIR` to the run's record folder; Sync then keeps the exports it replaces there. From the command line nothing changes.
- **Offline places and user settings:** `PHOTOSHELL_DATA_DIR` (default `~/.local/share/photoshell`) holds the web UI's settings (`settings.json`: RAW edits, places, camera folders for ingest) and the offline places (`geonames/`). The geo scripts read the places there; `PHOTOSHELL_PLACES=offline` makes them use only those.
- **Geocoding cache:** Geocod.io lookups are cached in `~/.cache/photoshell/` (`geocode-reverse.tsv`, `geocode-forward.tsv`). Positions are rounded to 4 decimals (about 11 m), so nearby photos share one lookup. Found addresses never expire; "no address here" answers expire after 180 days; failed requests are never cached. Set `PHOTOSHELL_CACHE_DIR` to move it or `PHOTOSHELL_GEOCODE_CACHE=0` to turn it off; to clear it, delete those two files.
- **Thumbnail cache:** the web UI keeps generated thumbnails in `~/.cache/photoshell/thumbs/` (same `PHOTOSHELL_CACHE_DIR`), capped at 2 GB (`PHOTOSHELL_THUMB_CACHE_MB`), least recently used first. Deleting the folder is safe.
- **Requirements:** bash 4.4+ and GNU coreutils. The scripts check this at startup. On macOS: `brew install bash coreutils gawk` and put Homebrew's `gnubin` folder first in `PATH`.

- [`scripts/photofolders.bat`](scripts/photofolders.bat): Create a standardized photo project folder tree (originals + processed) for multi-camera workflows.
- [`scripts/photofolders.sh`](scripts/photofolders.sh): Linux Bash version of `photofolders` with the same config-driven folder scaffold workflow.
- [`scripts/photofolders.config.cmd`](scripts/photofolders.config.cmd): External folder template used by `photofolders.bat` (categories, equipment, original subfolders, processed outputs).
- [`scripts/photofolders.config.sh`](scripts/photofolders.config.sh): Bash config used by `photofolders.sh` with the same folder model and variable naming.
- [`scripts/detect_blurry_photos.sh`](scripts/detect_blurry_photos.sh): Detect blur with ImageMagick, split photos into scenes by time gap plus visual similarity, and select the sharpest frame per scene.
- [`scripts/contact_sheet.sh`](scripts/contact_sheet.sh): Generate a contact/proof sheet from photos with metadata captions (IPTC Caption, EXIF UserComment, or EXIF summary fallback).
- [`scripts/gps_gap_fill.sh`](scripts/gps_gap_fill.sh): Fill in missing GPS coordinates by copying them from the nearest-in-time photo with geotags.
- [`scripts/ingest_card.sh`](scripts/ingest_card.sh): Copy a camera card into a shoot in Create Project Folders' layout, by camera and type, each copy checked (SHA-256), without duplicates or overwrites and without ever writing the card.
- [`scripts/gps_set_location.sh`](scripts/gps_set_location.sh): Geocode a location name (Geocod.io, or the offline places) and write GPS coordinates to photos. Supports randomized spread within a radius (miles, km, yards, meters), file type filtering, and recursive scanning.
- [`scripts/extract_photo_summary.sh`](scripts/extract_photo_summary.sh): Extract key EXIF details, build a concise pipe-separated photo summary, and write it to `EXIF:ImageDescription` and `EXIF:UserComment`. AI-generated descriptions go in IPTC fields separately so the technical summary is never overwritten.
- [`scripts/annotate_photos_with_ollama.sh`](scripts/annotate_photos_with_ollama.sh): Run one Ollama workflow at a time: description mode writes to `IPTC:Caption-Abstract`, keywords mode populates empty `IPTC:Keywords`, headline mode populates empty `IPTC:Headline` (includes Adobe Stock-optimized title prompts). AI metadata stays in IPTC fields only — `EXIF:ImageDescription` is reserved for the technical photo summary. All workflows support prompt selection (`--list-prompts`, `--prompt-id`, `--prompt-file`).
- [`scripts/sync_exif_and_rename.sh`](scripts/sync_exif_and_rename.sh): Sync export JPEG metadata from matching originals and rename files back to source-aligned basenames.
- [`scripts/geo_rename_photos.sh`](scripts/geo_rename_photos.sh): Rename photos using capture timestamp, camera model, and reverse-geocoded location, with optional date-based folder structure.
- [`scripts/gopro_geo_rename.sh`](scripts/gopro_geo_rename.sh): Rename GoPro MP4 clips with capture time, reverse-geocoded location, duration, and original filename.
- [`scripts/search_exif_iptc.sh`](scripts/search_exif_iptc.sh): Search EXIF/IPTC metadata text across supported image/raw/video files with field, type, and recursion filters.
- [`scripts/edit_metadata.sh`](scripts/edit_metadata.sh): Set a photo's headline, caption, keywords and star rating (IPTC and XMP together); the web UI's viewer edits run it.
- [`scripts/scrub_selected_metadata.sh`](scripts/scrub_selected_metadata.sh): Clear selected EXIF/IPTC fields with optional exact tag selectors (`--exif`, `--iptc`) and recursion control.
- [`scripts/backup_folder.sh`](scripts/backup_folder.sh): Create timestamped `.tar.gz` archives of a photo directory with optional recursion.
- [`scripts/catalog_build.sh`](scripts/catalog_build.sh): Scan photo directories and index EXIF/IPTC metadata into SQLite for fast searching. Supports file type filtering, depth limiting, filename/folder patterns, and parallel exiftool workers. Four modes: build, update, prune, stats.
- [`scripts/metadata_replace.sh`](scripts/metadata_replace.sh): Find and replace text across 20 EXIF/IPTC/XMP metadata fields. Keyword-aware, regex support, case-insensitive matching, dry-run preview.
- [`scripts/metadata_copyright.sh`](scripts/metadata_copyright.sh): Batch-write photographer name, copyright notice (with `%Y` year substitution), email, website, credit, and source to IPTC/EXIF/XMP fields.
- [`scripts/metadata_consistency.sh`](scripts/metadata_consistency.sh): Ollama-powered consistency audit — reads all descriptions in a folder, detects outliers, and optionally fixes them. Four prompt modes: general, event/location, tone/style, hallucination detection.
- [`scripts/stock_compliance.sh`](scripts/stock_compliance.sh): Validate photos against stock agency submission requirements (file size, dimensions, format, color space, metadata). Checks 9 agencies from a JSON rules file. Human-readable or JSON output.
- [`scripts/stock_compliance.json`](scripts/stock_compliance.json): Stock agency submission rules for Shutterstock, Adobe Stock, Getty Images, iStock, Alamy, 500px, Dreamstime, Depositphotos, and 123RF.
- [`scripts/ai_search.prompts.txt`](scripts/ai_search.prompts.txt): Prompt templates for the AI Search feature — four modes (General, Mood/Atmosphere, Subject/Activity, Location/Setting) that guide keyword generation from natural-language queries.

## Documentation
- [`docs/photofolders.md`](docs/photofolders.md): `photofolders` behavior, rationale, usage, and workflow integration for Windows and Linux variants.
- [`docs/photofolders_config.md`](docs/photofolders_config.md): Detailed config schema/format for `photofolders.config.cmd` and `photofolders.config.sh` with examples and rules.
- [`docs/detect_blurry_photos.md`](docs/detect_blurry_photos.md): Blur detection workflow with ImageMagick, scene splitting logic, and best-frame selection usage.
- [`docs/contact_sheet.md`](docs/contact_sheet.md): Contact/proof sheet generation flow, geometry logic, metadata caption fallback, and usage examples.
- [`docs/gps_gap_fill.md`](docs/gps_gap_fill.md): Why this script exists, how it works, requirements, usage, and limitations.
- [`docs/extract_photo_summary.md`](docs/extract_photo_summary.md): Why this script exists, how metadata is summarized, geocoding behavior, requirements, usage, and limitations.
- [`docs/annotate_photos_with_ollama.md`](docs/annotate_photos_with_ollama.md): Ollama-driven metadata annotation with mutually exclusive description/keywords/headline workflows, input modes (`DIRECTORY`, `--file`, `--list`), prompt-file selection options, requirements, and safety notes.
- [`docs/sync_exif_and_rename.md`](docs/sync_exif_and_rename.md): Why this script exists, matching/metadata sync behavior, usage, safety, and limitations.
- [`docs/geo_rename_photos.md`](docs/geo_rename_photos.md): Why this script exists, how naming and folder structure work, requirements, usage, and limitations.
- [`docs/gopro_geo_rename.md`](docs/gopro_geo_rename.md): Why this script exists, how filename construction works, requirements, usage, and limitations.
- [`docs/search_exif_iptc.md`](docs/search_exif_iptc.md): EXIF/IPTC metadata search behavior, field/media filters, recursive control, and examples.
- [`docs/edit_metadata.md`](docs/edit_metadata.md): The fields edit_metadata.sh writes (IPTC and XMP pairs), XMP sidecars for RAW, what a file type can't hold, and how the viewer uses it.
- [`docs/ingest_card.md`](docs/ingest_card.md): Ingest from card: routing by camera and type, already-there and clash rules, verification, records, options.
- [`docs/cull_index.md`](docs/cull_index.md): The Cull's scores (sharpness, similarity hash, capture time, focus point), when they're redone, and running it yourself.
- [`docs/move_rejects.md`](docs/move_rejects.md): Moving rejected shots to `_rejects/`: whole shots or nothing, clashes, rollback, undo.
- [`docs/scrub_selected_metadata.md`](docs/scrub_selected_metadata.md): Metadata scrub behavior, default tags, exact EXIF/IPTC selector usage, recursion modes, and safety notes.

## Project

- [`QSG.md`](QSG.md): **Quick Start Guide** — install dependencies, clone, start the UI, and process your first photos in 10 minutes.
- [`ARCHITECTURE.md`](ARCHITECTURE.md): System overview, component diagram, design decisions, directory structure, and security model.
- [`DESIGN.md`](DESIGN.md): Design system specification — color palette, spacing, typography, component specs, interaction states.
- [`CONTRIBUTING.md`](CONTRIBUTING.md): Setup instructions, code style, testing approach, and how to submit changes.
- [`CHANGELOG.md`](CHANGELOG.md): Release history with user-facing feature descriptions.
- [`TODOS.md`](TODOS.md): Planned features, open work items, and completed milestones.
- [`SECURITY.md`](SECURITY.md): Vulnerability reporting policy.
