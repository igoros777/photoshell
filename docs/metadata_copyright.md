# metadata_copyright.sh

`metadata_copyright.sh` batch-writes photographer name, copyright notice, and contact information to IPTC/EXIF fields across photos. By default it only fills empty fields — use `--force` to overwrite existing values.

![](../images/sflye0jj63hke8qcsg8ewwbsv5u.jpg)

## Why This Script Exists

Every photo shoot needs copyright and creator attribution stamped into the metadata. Without it, images lose provenance when shared, uploaded to stock sites, or archived. Doing this manually per file or per folder is tedious and easy to forget.

This script writes all copyright/creator fields in one pass, supports year substitution, and respects existing values by default.

## What The Script Does

For each matching photo file:

1. Checks which target fields are currently empty (unless `--force` is used).
2. Writes the provided values to the appropriate IPTC and EXIF tags.
3. Writes in place (no `_original` backup files); in the web UI every run can be undone from the Runs panel.

## Fields Written

| Option | IPTC Tag | EXIF Tag |
|--------|----------|----------|
| `--author` | By-line | Artist |
| `--copyright` | CopyrightNotice | Copyright |
| `--email` | XMP-iptcCore:CreatorWorkEmail | — |
| `--website` | XMP-iptcCore:CreatorWorkURL | — |
| `--credit` | Credit | — |
| `--source` | Source | — |

## Requirements

- Bash (GNU/Linux, WSL, macOS with GNU tools)
- `exiftool`

## Usage

```bash
# Basic — author and copyright with year substitution
metadata_copyright.sh -a "Igor Oseledko" -c "© %Y Igor Oseledko" /photos

# Full contact info
metadata_copyright.sh -a "Igor Oseledko" \
  -c "© %Y Igor Oseledko" \
  -e "igor@igoros.com" \
  -w "https://fieldexposure.com" \
  --credit "Igor Oseledko / Field Exposure" \
  --source "Field Exposure" /photos

# Force overwrite existing values
metadata_copyright.sh -a "Igor Oseledko" -c "© %Y Igor Oseledko" --force /photos

# Recursive with file type filter
metadata_copyright.sh -a "Igor Oseledko" -c "© %Y Igor Oseledko" -r -t jpg,cr3 /photos

# Dry run
metadata_copyright.sh -a "Igor Oseledko" -c "© %Y Igor Oseledko" -n /photos
```

## Options

| Flag | Description | Default |
|------|-------------|---------|
| `-a, --author NAME` | Photographer/creator name | — |
| `-c, --copyright TEXT` | Copyright notice (`%Y` = current year) | — |
| `-e, --email EMAIL` | Contact email | — |
| `-w, --website URL` | Contact website | — |
| `--credit TEXT` | Credit line | — |
| `--source TEXT` | Source | — |
| `-f, --force` | Overwrite existing values | fill empty only |
| `-r, --recursive` | Include subfolders | off |
| `-t, --types EXT,...` | File extensions to process | all image types |
| `-n, --dry-run` | Preview changes without writing | off |

## Year Substitution

Use `%Y` in the copyright text to insert the current year at runtime:

```bash
-c "© %Y Igor Oseledko"    # becomes "© 2026 Igor Oseledko"
-c "Copyright %Y"           # becomes "Copyright 2026"
```

## Fill-Empty vs Force

By default, the script checks each field per file and only writes if the field is currently empty. This prevents accidentally overwriting metadata that was set intentionally (e.g., a different copyright holder on contributed photos).

Use `--force` when you want to standardize all files to the same values, overwriting any existing metadata.

## Limitations

- The IPTC Contact fields (email, website) are written to the XMP-iptcCore namespace. Some older software may not read these fields — they will be visible in exiftool, Lightroom, and Photoshop but may not appear in simpler viewers.
- `%Y` is the only supported substitution. Other date formats (month, day) are not supported.

## Common options and exit status

This script follows the shared PhotoShell conventions (see the README, "Script conventions").

- `-r`, `--recursive` / `--no-recursive`, `-t`, `--types`, `-n`, `--dry-run`: as in the options table.
- `--files-from FILE`: process only the files listed in FILE (one per line, relative to the list's folder; blank lines and `#` comments ignored). Missing entries count as failures.
- Exit status: `0` every file succeeded, `1` usage or fatal error, `3` finished but some files failed (the web UI shows that step in yellow with a warning).


## Protect RAW originals

With Protect RAW originals on, a camera file this step would write is refused before its first write (an older shoot's RAW without a sidecar, a DNG): `REFUSED` and `@@refused` lines, exit 4; with `PHOTOSHELL_RAW_LEAVE_OUT=1` (the web UI's "Leave these out and run") or in a dry run they are left out. Any other RAW is written through a metadata-only copy and its changes go to its XMP sidecar; the RAW's bytes never change. See the web UI help, *Protect RAW originals*.
