# gopro_geo_rename.sh

`gopro_geo_rename.sh` renames GoPro MP4 files into descriptive filenames that include capture time, location, and duration.

![](../images/sflye0jj63hke8qcsg8ewwbsv5u.jpg)

## Why This Script Exists

GoPro clips are usually exported with generic names such as `GH010135.MP4`, which are hard to search and sort in large archives.

This script solves that by embedding key context directly into each filename so clips are readable without opening them in an editor or DAM.

## What The Script Does

For `.MP4` files in the current directory (non-recursive), the script:

1. Reads GPS coordinates from EXIF with `exiftool`.
2. Reverse-geocodes coordinates with geocod.io.
3. Retries geocoding with slightly reduced coordinate precision if needed.
4. Uses `mystery_town` (or your `--location`) for clips without GPS, without an API key, or with no address at that spot. If the lookup request fails, the clip is left as is and reported as failed.
5. Reads clip duration from metadata and converts it to seconds.
6. Renames each file with capture date/time + location + duration + original name.

## Filename Format

The output name pattern is:

```text
YYYYMMDD-HHMM-###-<location>-<duration>s-<original_name>.mp4
```

Example:

```text
20220706-1128-000-190_s_park_st_lake_city_co_81235-31s-GH010135.MP4.mp4
```

## Requirements

- Bash
- `exiftool`
- `curl`
- `jq`
- Internet access (for reverse geocoding)
- geocod.io API key configured in the script

## Configuration

Set your geocod.io API key in `scripts/gopro_geo_rename.sh` or as an environmental variable:

```bash
api_key="${GEOCODIO_API_KEY:-Get your API key from https://www.geocod.io}"
```

Replace that string with your actual key before running.

## Usage

Run from the directory that contains the clips, or pass the folder as an argument:

```bash
./scripts/gopro_geo_rename.sh
```

## Workflow Diagram

```mermaid
flowchart TD
    A([Start]) --> B[Set API base and API key]
    B --> C[Find top level MP4 files]
    C --> D{Next MP4 file?}
    D -->|No| Z([Done])
    D -->|Yes| E[Process current file]

    E --> F[Read original filename]
    F --> G[Read GPS latitude and longitude from EXIF]
    G --> H[Reverse geocode with full coordinates]
    H --> I{Location resolved?}
    I -->|Yes| L[Use resolved location]
    I -->|No| J[Trim last coordinate digit]
    J --> K[Reverse geocode with reduced precision]
    K --> L2{Location resolved?}
    L2 -->|Yes| L
    L2 -->|No| M[Set location to mystery_town]
    M --> N[Read duration from EXIF]
    L --> N

    N --> O{Duration has time separators?}
    O -->|No| P[Normalize as HH MM SS]
    O -->|Yes| Q[Keep parsed duration]
    P --> R[Convert duration to seconds string]
    Q --> R
    R --> S{Duration empty?}
    S -->|Yes| T[Set duration to 0s]
    S -->|No| U[Keep computed duration]
    T --> V[Rename with exiftool filename template]
    U --> V
    V --> D
```

## Safety Notes

- Renaming is done in place; original filenames are changed.
- Test on copied files first if your workflow depends on original camera names.
- Keep a backup before batch renaming.

## Known Limitations

- Non-recursive: only processes files in the current directory.
- Matches uppercase `.MP4` only (not lowercase `.mp4`).
- Requires valid GPS metadata for accurate location naming.
- Uses network geocoding; results depend on geocod.io coverage and coordinate quality.

## Common options and exit status

This script follows the shared PhotoShell conventions (see the README, "Script conventions").

- `FOLDER`: the folder to process (default: the current folder).
- `-n`, `--dry-run`: print the new names (exiftool `-testname`) without renaming.
- `--files-from FILE`: only the photos listed in FILE (one per line, relative to the list's folder; blank lines and `#` comments ignored). They must be in FOLDER; missing entries count as failures.
- Exit status: `0` every file succeeded, `1` usage or fatal error, `3` finished but some files failed (the web UI shows that step in yellow with a warning).
