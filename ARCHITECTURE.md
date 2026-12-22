# Architecture

PhotoShell is a local-first photo workflow toolkit. It has two layers: a set of standalone Bash scripts for metadata processing, and an optional Flask web UI that orchestrates those scripts.

![](./images/cdnmf5r4z6m6vie6gpeyfy8i0n1.jpg)

## System Overview

```
┌─────────────────────────────────────────────────────────────┐
│                       Browser                                │
│  index.html + app.js + vendored libs (no build)              │
│  (vanilla JS, no framework, Bootstrap 5.3 dark theme)        │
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
│  /api/photos      → paginated photo file listing             │
│  /api/log         → log lines since N (line-based)           │
│  /api/gps_data    → per-file GPS coordinates for map         │
│  /api/blur_results → blur detection output (scenes/scores)   │
│  /api/presets     → CRUD for workflow presets (JSON files)    │
│  /api/runs        → run history, changes, undo, delete       │
│  /api/preview     → dry-run table of planned changes         │
│  /api/backup      → estimate + run .tar.gz archive           │
│  /api/docs        → serves markdown docs for in-app reading  │
│  /api/file_metadata → full EXIF or IPTC data for one file    │
│  /api/catalog/*   → SQLite catalog: build/search/discover    │
│                                                              │
│  constants.py           → shared PHOTO_EXTENSIONS, labels    │
│  advisory_checks.py     → metadata pre-flight + GPS extract  │
│  structured_search.py   → field discovery + filtering engine │
│  catalog.py             → SQLite catalog search + discovery  │
│                                                              │
│  jobs.py: JobManager (line logs, folder locks, TTL)          │
│  runs.py / run_recorder.py / snapshots.py: run records, undo │
│  exiftool_service.py: pooled exiftool -stay_open reads       │
│  thumbs.py: disk thumbnail cache                             │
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

**Local-first, no cloud.** Everything runs on the user's machine. The only external service is the optional Geocod.io API for reverse geocoding. Ollama runs locally.

**Bash scripts as the processing engine.** Each script is standalone — it works from the command line without the web UI. The UI orchestrates scripts but never replaces them. This means the CLI and UI always have feature parity.

**No shell interpolation in subprocess calls.** The Flask app passes user input as list arguments to `subprocess.Popen`, never through `bash -c` with string interpolation. This eliminates command injection.

**One run per folder.** Steps execute sequentially within a pipeline, and the JobManager (`jobs.py`) gives each pipeline, preview, undo and catalog build an exclusive lock on its folder (covering parent and subfolders); backups take a shared lock. A second job on a locked folder gets HTTP 409 with who holds it.

**Shared script helper.** `scripts/lib/common.sh` owns the environment check (bash 4.4+, GNU tools), the common options (`-r`, `-t`, `-n`, `--files-from`), file discovery, ok/skipped/failed counting and the exit code, `@@progress` lines, the UTF-8 IPTC write and the cached Geocod.io lookups. Each script still works on its own from the command line.

**Exit codes.** Pipeline scripts exit `0` when every file succeeded, `1` on a fatal or usage error, and `3` when they finished but some files failed. The job runner treats `3` as a warning: it logs it and continues with the next step.

**Cancel and timeouts.** Each step runs in its own process group. Cancel, or `PHOTOSHELL_STEP_IDLE_TIMEOUT` seconds without output (default 1800), stops the whole group; runners stop before the next step or folder.

**Jobs in memory, runs on disk.** Live jobs are kept by the JobManager with their logs as line lists (pollers ask for "lines since N"; memory is capped). Finished jobs are dropped after 1 hour. What lasts is the run record: `<photo folder>/.photoshell/runs/<run id>/` with `run.json` (steps, status, counts), `log.txt`, `changes.json.gz` (per file: each changed tag's before/after value, renames, Sync's kept exports), and while a run is going `before.json.gz`, `renames.jsonl` and `files.txt`. A run left "running" by a stopped app is listed as interrupted and its changes are worked out on the next listing.

**Undo by metadata snapshot.** Before a run's first writing step the runner snapshots the target photos' EXIF, IPTC and XMP with exiftool (`-n -G1 -a -struct`, writable tags only); when the run ends it snapshots again and stores only the difference. Undo writes a tag back only if the photo still holds the run's value, so later edits are never overwritten. Renames come from the scripts' `@@rename` lines; previews from their dry runs' `@@plan` lines.

**One exiftool for reads.** `exiftool_service.py` keeps a small pool of `exiftool -stay_open` processes (`PHOTOSHELL_EXIFTOOL_POOL`, default 2) for thumbnails, the metadata panel, snapshots and preview values; the scripts run their own exiftool.

## Directory Structure

```
photoshell/
├── scripts/                    # Standalone bash processing scripts
│   ├── *.sh                    # One script per workflow step
│   ├── lib/common.sh           # Shared helper sourced by the photo scripts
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
│   ├── requirements.txt        # Python dependencies (flask>=3.0)
│   ├── functions/
│   │   ├── constants.py        # Shared constants (extensions, labels)
│   │   └── advisory_checks.py  # Pre-flight metadata validation
│   ├── templates/
│   │   └── index.html          # Single-page application
│   └── static/
│       ├── css/style.css       # DaVinci Resolve-inspired theme
│       ├── js/app.js           # Frontend logic (vanilla JS)
│       └── vendor/leaflet/     # Leaflet.js + MarkerCluster (vendored)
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
- **exiftool arguments:** paths with line breaks are rejected (paths are passed one per line via `-@ -`); structured-search fields must be plain tag names
- **Config files sourced by bash** (`photofolders.config.sh`) are written with shell-quoted values
- **Path traversal:** All file-serving endpoints validate paths stay within the project directory
- **XSS:** User-derived content goes through `textContent` or `escapeHtml()` before any `innerHTML`
- **Error sanitization:** Full errors logged server-side, generic messages returned to clients
- **Subprocess safety:** All commands use list args (`["bash", script, arg]`), never shell strings
