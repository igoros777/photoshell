# gps_gap_fill.sh

`gps_gap_fill.sh` fills missing GPS metadata in photos by borrowing coordinates from the closest photo in time that already has valid geotags.

![](../images/lm7uy16skcw13udqv22p113uuc4.jpg)

## Why This Script Exists

In real photo workflows, GPS data is often incomplete:

- Some cameras never write GPS.
- GPS devices lose signal indoors, in cities, or under heavy cloud cover.
- Mixed-camera shoots create gaps where only a subset of files has coordinates.

When timestamp metadata is present, nearby shots in time are often from the same location. This script uses that assumption to repair missing geotags quickly and consistently.

## What The Script Does

For photo files in the current directory (non-recursive), the script:

1. Reads capture time and GPS metadata with `exiftool`.
2. Builds a donor list of files that have both a timestamp and GPS.
3. For each file missing GPS, finds the donor with the smallest absolute time difference.
4. Writes donor coordinates only if the time gap is within `MAX_GAP` (default: `7200` seconds / 2 hours).
5. Prints a summary of tagged and skipped files.

It supports these extensions:

- `jpg`, `jpeg`
- `nef`, `cr2`, `cr3`, `arw`, `orf`, `rw2`, `rwl`, `srw`, `raf`, `dng`, `pef`

## Requirements

- Bash (GNU/Linux, WSL, macOS with GNU tools available)
- `exiftool`
- Standard shell utilities used by the script: `find`, `sort`, `sed`, `date`, `grep`

## Usage

Run from the folder that contains the photos, or pass the folder as an argument. `-n` / `--dry-run` can go anywhere on the command line.

Dry run (recommended first):

```bash
./scripts/gps_gap_fill.sh --dry-run
```

Apply changes:

```bash
./scripts/gps_gap_fill.sh
```

## Workflow Diagram

```mermaid
flowchart TD
    A([Start]) --> B[Read config and optional dry run flag]
    B --> C[Find supported photo files in current directory]
    C --> D{Any files found}
    D -->|No| Z1([Exit with no work])
    D -->|Yes| E[Extract datetime and GPS metadata with exiftool]
    E --> F[Print file report and summary]
    F --> G[Build donor list with files that have datetime and GPS]
    G --> H{Any donors found}
    H -->|No| Z2([Exit nothing to donate])
    H -->|Yes| I{Next file}
    I -->|No| Z3([Print tagged skipped summary and exit])
    I -->|Yes| J{File already has GPS}
    J -->|Yes| I
    J -->|No| K{File has usable datetime}
    K -->|No| L[Skip file no date]
    K -->|Yes| M[Find nearest donor by absolute time difference]
    M --> N{Best donor within max gap}
    N -->|No| O[Skip file donor too far]
    N -->|Yes| P[Print planned tag assignment]
    P --> Q{Dry run mode}
    Q -->|Yes| R[Do not modify metadata]
    Q -->|No| S[Write GPS lat lon and refs with exiftool]
    R --> I
    S --> I
    L --> I
    O --> I
```

## Matching Rules

- Date priority:
  - `DateTimeOriginal`
  - fallback to `CreateDate`
- Donors must have both:
  - valid timestamp
  - valid GPS latitude and longitude
- Target files are skipped when:
  - they already have GPS
  - they have no usable timestamp
  - nearest donor is farther than `MAX_GAP`

## Safety Notes

- In normal mode, metadata is written with `exiftool -overwrite_original`.
- Always run `--dry-run` first to validate planned tag assignments.
- Back up your photo set before bulk metadata changes.

## Known Limitations

- Non-recursive: scans only the current directory (`find . -maxdepth 1`).
- `MAX_GAP` is fixed in the script (`7200`) and not currently exposed as a CLI argument.
- Nearest-in-time is a heuristic and can be wrong for multi-location shoots close in time.

## Practical Workflow

1. Copy target files into a working folder.
2. Run `--dry-run` and inspect `TAG` / `SKIP` output.
3. If matches look correct, run without `--dry-run`.
4. Verify resulting GPS tags in your DAM/editor (Lightroom, Photo Mechanic, etc.).

## Common options and exit status

This script follows the shared PhotoShell conventions (see the README, "Script conventions").

- `FOLDER`: the folder to process (default: the current folder).
- `-n`, `--dry-run`: show what would change without writing anything.
- `--files-from FILE`: tag only the photos listed in FILE (one per line, relative to the list's folder). GPS can still come from any photo in the folder. Missing entries count as failures.
- No `-r`.
- Exit status: `0` every file succeeded, `1` usage or fatal error, `3` finished but some files failed (the web UI shows that step in yellow with a warning).


## Protect RAW originals

With Protect RAW originals on, a camera file this step would write is refused before its first write (an older shoot's RAW without a sidecar, a DNG): `REFUSED` and `@@refused` lines, exit 4; with `PHOTOSHELL_RAW_LEAVE_OUT=1` (the web UI's "Leave these out and run") or in a dry run they are left out. Any other RAW is written through a metadata-only copy and its changes go to its XMP sidecar; the RAW's bytes never change. See the web UI help, *Protect RAW originals*.
