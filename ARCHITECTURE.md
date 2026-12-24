# Architecture

PhotoShell is a local-first photo workflow toolkit. It has two layers: a set of standalone Bash scripts for metadata processing, and an optional Flask web UI that orchestrates those scripts.

![](./images/cdnmf5r4z6m6vie6gpeyfy8i0n1.jpg)

## System Overview

```
┌─────────────────────────────────────────────────────────────┐
│                       Browser                                │
│  index.html + app.js (classic) + main.js and modules/ (ES)   │
│  vanilla JS, no framework, no build; Bootstrap 5.3 dark      │
└──────────────────────────┬──────────────────────────────────┘
                           │ HTTP (JSON)
┌──────────────────────────▼──────────────────────────────────┐
│                    Flask (app.py)                             │
│                                                              │
│  /api/run         → builds pipeline, spawns bash scripts     │
│  /api/status      → streams job log via polling              │
│  /api/browse      → filesystem navigation for folder picker  │
│  /api/validate    → checks directory exists + photo count    │
│  /api/folder_meta → exiftool metadata scan (GPS, captions)   │
│  /api/folder_summary → coverage counts (catalog or scan)     │
│  /api/photo_folders → folders below a path that hold photos  │
│  /api/query       → the search bar (catalog / exiftool)      │
│  /api/query/folders → folder-name suggestions for in:        │
│  /api/ai_search   → Ollama keywords → catalog, within scope  │
│  /api/copy_files  → copy photos, never overwriting           │
│  /api/advisory    → pre-flight checks (GPS coverage, etc.)   │
│  /api/preflight   → tool dependency check (exiftool, etc.)   │
│  /api/ollama_models → lists installed models + vision flag   │
│  /api/prompts     → CRUD for annotation prompt templates     │
│  /api/search      → standalone EXIF/IPTC metadata search     │
│  /api/search_meta → batch metadata for search result files   │
│  /api/search/discover → field discovery with sampling        │
│  /api/search/structured → structured search (async job)      │
│  /api/search/count  → fast photo file count                  │
│  /api/thumbnail   → thumbnails, disk-cached (ETag/304)       │
│  /api/photos      → photo listing (recursive, badges, pages) │
│  /api/log         → log lines since N (line-based)           │
│  /api/gps_data    → per-file GPS coordinates for map         │
│  /api/blur_results → blur detection output (scenes/scores)   │
│  /api/presets     → CRUD for workflow presets (JSON files)    │
│  /api/runs        → run history, changes, undo, delete       │
│  /api/preview     → dry-run table of planned changes         │
│  /api/backup      → estimate + run .tar.gz archive           │
│  /api/docs        → serves markdown docs for in-app reading  │
│  /api/file_metadata → full EXIF or IPTC data for one file    │
│  /api/catalog/*   → SQLite catalog: build/update/status/...  │
│                                                              │
│  constants.py           → shared PHOTO_EXTENSIONS, labels    │
│  advisory_checks.py     → metadata pre-flight + GPS extract  │
│  structured_search.py   → field discovery + filtering engine │
│  catalog.py             → SQLite catalog search + discovery  │
│  query.py               → search query → SQL (both engines)  │
│                                                              │
│  jobs.py: JobManager (line logs, folder locks, TTL)          │
│  runs.py / run_recorder.py / snapshots.py: run records, undo │
│  exiftool_service.py: pooled exiftool -stay_open reads       │
│  thumbs.py: disk thumbnail cache                             │
│  listing.py: recursive listing, badges, summaries            │
│  search.py: runs a query on the catalog or via exiftool      │
│  On-disk:   .photoshell/catalog.db, presets/, operations.jsonl│
└──────────────────────────┬──────────────────────────────────┘
                           │ subprocess.Popen (list args, no shell)
┌──────────────────────────▼──────────────────────────────────┐
│                   Bash Scripts, lib                           │
│                                                              │
│  gps_gap_fill.sh          extract_photo_summary.sh           │
│  detect_blurry_photos.sh  annotate_photos_with_ollama.sh     │
│  geo_rename_photos.sh     gopro_geo_rename.sh                │
│  contact_sheet.sh         sync_exif_and_rename.sh            │
│  search_exif_iptc.sh      scrub_selected_metadata.sh         │
│  photofolders.sh          backup_folder.sh                   │
│  photofolders.config.sh                                      │
└──────────────────────────┬──────────────────────────────────┘
                           │ CLI tools
┌──────────────────────────▼──────────────────────────────────┐
│  exiftool  │  ImageMagick  │  Ollama  │  curl/jq  │  tar    │
└─────────────────────────────────────────────────────────────┘
```

## Key Design Decisions

**Local-first, no cloud.** Everything runs on the user's machine. The only external services are the optional Geocod.io API for geocoding and the GeoNames download of the offline places, which starts only when the user asks for it in Settings. Ollama runs locally.

**Bash scripts as the processing engine.** Each script is standalone — it works from the command line without the web UI. The UI orchestrates scripts but never replaces them. This means the CLI and UI always have feature parity.

**No shell interpolation in subprocess calls.** The Flask app passes user input as list arguments to `subprocess.Popen`, never through `bash -c` with string interpolation. This eliminates command injection.

**One run per folder.** Steps execute sequentially within a pipeline, and the JobManager (`jobs.py`) gives each pipeline, preview, undo and copy an exclusive lock on its folder (covering parent and subfolders); backups take a shared lock. A second job on a locked folder gets HTTP 409 with who holds it. Locks have a **scope**: catalog builds and updates lock the catalog database (`lock_scope="catalog"`, one writer per catalog), not a folder, so indexing never blocks a run and a run never blocks indexing; a run re-indexes the library folders it changed when it ends.

**A browser workspace in ES modules.** `app.js` (a classic script) still owns the steps' settings, the log, Runs, Preview, Blur and the modals. The workspace is native ES modules loaded by `static/js/main.js`, with no build step: a small store persisted to `localStorage` (`photoshell.ui.v1`; missing or mistyped values fall back to defaults) and `header.js`, `pipeline.js`, `inspector.js`, `grid.js`, `selection.js`, `filterbar.js`, `query.js`, `chips.js`, `drawer.js`, `settings.js`, and in 2.1 `viewer.js` (the full-window viewer and its editor), `editqueue.js` (the edit queue), `builder.js` (the pipeline builder) and `runlist.js` (folding edits in Runs), and in 2.2 `map.js` (the map, its No GPS tray and placements), `inbox.js` (the Inbox tab) and `uistate.js` (the store's keys and which are remembered), in 2.3 `ingest.js` (the ingest dialog), and in 2.4 `cull.js` (the Cull tab) and `scenes.js` (scenes, groups, best and keys, pure). `app.js` announces what happens as DOM events (`ps:folder`, `ps:job-started`, `ps:job-finished`, `ps:steps`) and the modules call back through `window.PS_LEGACY`. Pure modules (store, query parser, selection, labels, request building) are unit-tested with Node's built-in runner (`tests/js/*.test.mjs`).

**One search, two engines.** The search bar's query (parsed in the browser by `query.js`) is turned into SQL by `functions/query.py` from whitelisted columns with bound parameters; text matching is `instr` on case-folded text, so `%` and `_` are literal. "Library" runs it on `<library>/.photoshell/catalog.db`; "This folder" does too when the folder is indexed, and otherwise reads the folder with exiftool into an in-memory table with the same columns and runs the same SQL, so both engines match alike.

**Runs follow the photos' folders.** A selection in one folder runs there with a file list; a selection across folders (or shoots) runs as a project — one record per folder, undoable on its own — under the folder holding them; with no selection, every photo-holding folder below the open one. Create Project Folders, Contact Sheet and Update Catalog run once on the project folder.

**Shared script helper.** `scripts/lib/common.sh` owns the environment check (bash 4.4+, GNU tools), the common options (`-r`, `-t`, `-n`, `--files-from`), file discovery, ok/skipped/failed counting and the exit code, `@@progress` lines, the UTF-8 IPTC write and the cached Geocod.io lookups. Each script still works on its own from the command line.

**Exit codes.** Pipeline scripts exit `0` when every file succeeded, `1` on a fatal or usage error, and `3` when they finished but some files failed. The job runner treats `3` as a warning: it logs it and continues with the next step.

**Cancel and timeouts.** Each step runs in its own process group. Cancel, or `PHOTOSHELL_STEP_IDLE_TIMEOUT` seconds without output (default 1800), stops the whole group; runners stop before the next step or folder.

**Jobs in memory, runs on disk.** Live jobs are kept by the JobManager with their logs as line lists (pollers ask for "lines since N"; memory is capped). Finished jobs are dropped after 1 hour. What lasts is the run record: `<photo folder>/.photoshell/runs/<run id>/` with `run.json` (steps, status, counts), `log.txt`, `changes.json.gz` (per file: each changed tag's before/after value, renames, Sync's kept exports), and while a run is going `before.json.gz`, `renames.jsonl` and `files.txt`. A run left "running" by a stopped app is listed as interrupted and its changes are worked out on the next listing.

**Undo by metadata snapshot.** Before a run's first writing step the runner snapshots the target photos' EXIF, IPTC and XMP with exiftool (`-n -G1 -a -struct`, writable tags only); when the run ends it snapshots again and stores only the difference. Undo writes a tag back only if the photo still holds the run's value, so later edits are never overwritten. Renames come from the scripts' `@@rename` lines; previews from their dry runs' `@@plan` lines.

**Edits are runs.** The viewer's and the grid's edits (headline, caption, keywords, stars, reject) are runs of a hidden step, `enable_edit_metadata` → `scripts/edit_metadata.sh`, posted to `/api/run` with the photos as a file list: they take the folder's lock, are snapshotted and recorded (kind `edit`), and are undone like any run. The page sends them through one queue (`editqueue.js`): strictly in order, one at a time; an edit refused with 409 (a run holds the folder) is retried every 2 s for up to 10 minutes; unsent star presses on the same photo collapse into the last. Each edit carries its own photo list, so a retry can't land on another photo.

**Picks live in the catalog.** XMP has no pick flag, so `<library>/.photoshell/catalog.db` has a `picks` table (`file_path`, `pick`). `POST /api/picks` changes rows under a short catalog-scope lock and saves a run record at the library holding the before/after of each pick; undo reverts them (and records the reverse). Renames made by runs and undos carry picks along; a full Build writes `catalog.db.building`, copies the picks over and swaps the file in. Searches answer `is:pick` from the table (the exiftool engine copies the library's picks into its in-memory table).

**The pipeline builder.** `builder.js` draws the steps that will run as an ordered list over the hidden step checklist, which stays the form state `app.js` reads. Adding a step inserts it before the first step that comes after it in `DEFAULT_STEP_ORDER` (sent to the page as `PS_CONFIG.stepOrder`); drag and drop, ↑/↓ and Alt+↑/↓ reorder; `app.js` keeps the order (`step_order`) and its warnings. Presets save `step_order` and apply steps through the same change path a click takes.

**Reference originals by folder layout.** Create Project Folders makes `<shoot>/originals/…` and `<shoot>/processed/…`; a folder named `originals` with a sibling named `processed` is reference material (`constants.is_reference_originals`). `skip_folder(..., include_originals)` leaves it out of every walk below the open folder — listings, the coverage summary (which reports how many it hid), both search engines (`ps_visible`'s third argument), `in:` suggestions, photo folders for runs, the map and the inbox — unless the page sends `originals=1` / `include_originals`. The scripts' own recursion skips it when the web UI sets `PHOTOSHELL_SKIP_ORIGINALS=1` (`ps_originals_prune_args` in `common.sh`); Sync's originals index, the catalog and backups don't. A run naming files under reference originals while they're hidden is refused, unless the open folder is itself inside them.

**Copies of an export.** `copies.py`: within a shoot, a photo directly in a folder named `full` under `processed/` is a full export, and same-named photo files elsewhere under `processed/` (any case, any photo extension; not hidden or Blur output folders) are its copies. An edit with `with_copies` gives each copy its full export's fields in the same run, rooted at the shoot when they lie outside the open folder (`/api/run` replies with the folder it used; edit runs record their photos' folders so a subfolder's Runs lists them). The map's tray and a whole-folder suggest run collapse copies onto their full export.

**Per-photo edit values and GPS.** `edit_metadata.sh --values-from FILE` (JSON lines) writes each photo its own fields in one run; the API takes `edit_values: [{file, fields}]` and keeps them with the run (`values.jsonl`). `--gps LAT,LON` writes EXIF GPS with references through `ps_write_gps` (shared with Set GPS Location), falling back to signed XMP where EXIF can't be written.

**The AI inbox.** Annotate's `--suggest` prints `@@suggest {file, field, value, current, model, prompt}` lines instead of writing; the job runner keeps each in the photo's own folder (`.photoshell/inbox.json`, `inbox.py`: atomic writes, a lock per file, one entry per photo and field, keywords as lists), so partial results survive a failure and entries follow renames like picks. `GET /api/inbox` lists them with each field's value now (from the per-file cache) and whether it changed since; approving is an edit (`edit_values`, with copies), after which the page discards the entries.

**The map follows the grid.** `POST /api/map_points` takes the grid's source (a folder and below, a search body, or a list of paths) and returns signed GPS points (from the catalog when fresh, else the per-file cache) and the photos without GPS; `map.js` draws them with Leaflet and sends placements through the edit queue.

**The data folder and user settings.** `user_settings.py` keeps `<data folder>/settings.json` (`$PHOTOSHELL_DATA_DIR`, else `~/.local/share/photoshell`): `raw_edits` (`sidecar` | `inside`), `places` (`auto` | `offline`) and `cameras` (camera model → `category/equipment` for ingest). Written atomically under a lock; a broken file reads as the defaults. Every step gets them as `PHOTOSHELL_RAW_EDITS`, `PHOTOSHELL_PLACES` and `PHOTOSHELL_DATA_DIR` (`_step_env`). Tests point the folder at their own temp folder.

**Ingest from card.** `scripts/ingest_card.sh` (arguments, the Create Project Folders config) runs `scripts/lib/ingest.py`: one exiftool read of the card's `DCIM`, routing by camera (EXIF Model matched to the config's equipment names) and type, and the shot identity run records use (`snapshots.fingerprint`, copied there and checked against it in a test). Already there: the shoot's `.photoshell/ingested.jsonl` (one line per verified file: source, destination, SHA-256, id, kind), or the same or a `name (N)` name in the destination or under `_rejects/`. Each copy is written to `.<name>.ps-ingest`, compared with `sha256sum`, given the card file's mtime and hard-linked into place (never replacing a file). `POST /api/ingest` resolves a drive letter through the drvfs mount table (`mounts.py`), runs the script as a job (its `@@ingest`, `@@ingest-summary` and `@@ingested` lines fill the job's result), locks and records the shoot (run kind `ingest` with `manifest.jsonl`, never undoable) and queues a catalog update.

**XMP sidecars for RAW.** Where an edit of a proprietary RAW goes is decided per file in `common.sh` (`ps_edit_target`): an existing `<name>.xmp`; else, for a RAW whose identity is in its shoot's ingest records and `PHOTOSHELL_RAW_EDITS` isn't `inside`, a new sidecar seeded from the RAW's own XMP; else the RAW. Reads overlay a sidecar's fields on the RAW's record (`scripts/lib/sidecar_fields.py`, used by the catalog's script and, through `sidecars.py`, by the per-file cache, the file metadata endpoint and the summary): the search's cache key includes the sidecar's stat, and catalog rows store the newer of the two times, so Update and freshness checks follow a sidecar edit. Run records list each listed RAW's sidecar path (there or not); a sidecar a run made is a `created` change (undo removes it if unchanged), one an undo removed is `deleted` (undoing the undo makes it again). Renames move a sidecar with its RAW (`ps_move_with_sidecar`, an `@@rename` each), and the in-place steps bring an existing sidecar in line for the fields they changed (`ps_sidecar_sync`).

**Offline places.** `scripts/lib/geonames.py` downloads GeoNames' `cities1000`, `admin1CodesASCII` and `countryInfo` into `<data folder>/geonames/` and builds `places.tsv` sorted by 1-degree cell, with `index.json` (each cell's byte range, and the countries) and `info.json`; a download builds a fresh folder and swaps it in. Reverse reads only the cells within 25 km (across the antimeridian; every meridian near a pole); forward scans the table for the most populous name match, narrowed by state, province or country. `ps_geocode_reverse`/`ps_geocode_forward` use it as the fallback (no key, a failed request, no Geocod.io answer) or first (a foreign country in the query, or `PHOTOSHELL_PLACES=offline`); its answers aren't cached.

**The Cull: scores on disk, scenes in the browser.** `scripts/lib/cull_index.py` (Pillow, no new dependency) scores each shot's shown file: sharpness (the variance of a 3×3 Laplacian on a grayscale decode of at most 2048 px, as `v / (v + 1000)`), a 64-bit difference hash (9×8), the capture time with sub-seconds, and a focus point (Nikon's AF tags turned by Orientation, else the sharpest cell of an 8×8 grid). It keeps `<folder>/.photoshell/cull.json` (`{"version": 1, "entries": {rel: entry}}`), written whole through a temporary file every 20 photos and on SIGTERM. An entry stays valid while the file has the same size and mtime, or the same `DateTimeOriginal` and `Model`, so metadata writes don't drop scores and a different photo under the same name is scored again; the same rule decides "prepared" in the app. `cull.py` pairs files into shots (a RAW and its JPG/HEIC by name, in one folder or in sibling `raw|dng` and `jpg` folders), serves `/api/cull` (shots in capture order with their scores, ratings and picks) and starts `/api/cull/prepare` as a job (kind `cull`, a shared lock on the folder). Scenes, near-duplicate groups (union-find; above 1,000 hashes, bucketed by `bits + 1` bands when that compares fewer pairs), the best shot and what each key does are worked out in `scenes.js`, so the toolbar's sliders regroup without a request; `cull.js` draws the tab and sends its edits through the page's edit queue. `/api/cull/crop` cuts the 100% crop from the upright full-size image (a RAW's embedded JPEG) and keeps it in the thumbnail cache; `/api/cull/similar` reads the nearest index above a photo for the viewer's Similar.

**Rejects move in one run.** Move rejects is a hidden step, `enable_move_rejects` → `scripts/move_rejects.sh --root <shoot> --shots-from <run>/shots.tsv --files-from <run>/files.txt`, posted to `/api/run` with `move_shots` (each shot's files; checked inside the root, none twice). The script checks every file and destination of a shot first, moves them (a RAW's sidecar with it) to `<root>/_rejects/<the same path>`, and on a failed move puts back what it moved, printing every move and move back as `@@rename`, so the run's renames net out and Undo moves the rest back. It's recorded at the shoot with its photos' folders, so the culled folder's Runs lists it. `_rejects` (`constants.is_rejects`; any case on a case-insensitive volume) is left out by `skip_folder` (always, like Blur output), by `run_recorder.target_files` and, for every page run, by the scripts' own recursion (`PHOTOSHELL_SKIP_REJECTS`, read by `ps_originals_prune_args`). The catalog update after a run covers where its files were and where they went.

**One exiftool for reads.** `exiftool_service.py` keeps a small pool of `exiftool -stay_open` processes (`PHOTOSHELL_EXIFTOOL_POOL`, default 2) for thumbnails, the metadata panel, snapshots and preview values; the scripts run their own exiftool.

## Directory Structure

```
photoshell/
├── scripts/                    # Standalone bash processing scripts
│   ├── *.sh                    # One script per workflow step
│   ├── lib/common.sh           # Shared helper sourced by the photo scripts
│   ├── lib/ingest.py           # ingest_card.sh's engine (plan, copy, identity)
│   ├── lib/geonames.py         # Offline places (download, reverse, forward)
│   ├── lib/sidecar_fields.py   # A RAW's sidecar fields and how they read
│   ├── lib/cull_index.py       # The Cull's scores (sharpness, hash, time, focus) -> cull.json
│   ├── *.config.sh             # Folder scaffold configuration
│   └── *.prompts.txt           # Ollama prompt templates
├── ui/flask/                   # Web UI (optional)
│   ├── app.py                  # Flask application + API routes
│   ├── jobs.py                 # JobManager: job state, line logs, folder locks
│   ├── runs.py                 # Run records in <photo folder>/.photoshell/runs/
│   ├── run_recorder.py         # Snapshot before / changes after a run
│   ├── snapshots.py            # Metadata snapshot, diff and undo
│   ├── exiftool_service.py     # Pooled exiftool -stay_open for reads
│   ├── thumbs.py               # Disk thumbnail cache
│   ├── listing.py              # Recursive listing, badges, folder summaries
│   ├── search.py               # Runs a search on the catalog or via exiftool
│   ├── sidecars.py             # XMP sidecars of RAW files (paths, reads)
│   ├── user_settings.py        # The user's settings in the data folder
│   ├── mounts.py               # A card by drive letter (WSL drvfs mounts)
│   ├── cull.py                 # The Cull's shots, scores, crops and near-duplicates
│   ├── requirements.txt        # Python dependencies (flask>=3.0)
│   ├── functions/
│   │   ├── constants.py        # Shared constants (extensions, labels, skipped folders)
│   │   ├── query.py            # Search query -> SQL
│   │   └── advisory_checks.py  # Pre-flight metadata validation
│   ├── templates/
│   │   └── index.html          # Single-page application
│   └── static/
│       ├── css/style.css       # DaVinci Resolve-inspired theme
│       ├── js/app.js           # Steps, log, runs, preview, map, blur, modals
│       ├── js/main.js          # Workspace entry (ES module) and store
│       ├── js/modules/         # Workspace modules (grid, search, inspector, ...)
│       └── vendor/leaflet/     # Leaflet.js + MarkerCluster (vendored)
├── tests/                      # pytest suite; tests/js/*.test.mjs (node --test)
├── docs/                       # Per-script documentation (markdown)
├── images/                     # README screenshots
├── DESIGN.md                   # Design system specification
├── README.md                   # User-facing documentation
└── CHANGELOG.md                # Release history
```

## Security Model

- **Network exposure:** binds to `127.0.0.1` by default; `--host 0.0.0.0` must be chosen explicitly and prints a warning
- **Host allowlist:** requests whose `Host` is not loopback (or the bind address / `PHOTOSHELL_ALLOWED_HOSTS`) get 403, which blocks DNS-rebinding attacks from web pages
- **CSRF:** Origin/Referer header validation on all POST/PUT/DELETE requests
- **Debugger:** the Werkzeug debugger runs only with `--debug`, and only on loopback
- **Destructive endpoints:** catalog build/remove and backup require an exact folder path (no prefix matching); run ids are validated before any run folder is opened, and Apply's file lists must stay inside their folder
- **exiftool arguments:** paths with line breaks are rejected (paths are passed one per line via `-@ -`); structured-search fields and `tag:` names must be plain tag names
- **Search SQL:** built only from whitelisted column maps; every value is a bound parameter
- **Copying:** `/api/copy_files` only creates new files (never overwrites) and refuses `.photoshell` folders as a destination
- **Config files sourced by bash** (`photofolders.config.sh`) are written with shell-quoted values
- **Path traversal:** All file-serving endpoints validate paths stay within the project directory
- **XSS:** User-derived content goes through `textContent` or `escapeHtml()` before any `innerHTML`
- **Error sanitization:** Full errors logged server-side, generic messages returned to clients
- **Subprocess safety:** All commands use list args (`["bash", script, arg]`), never shell strings
