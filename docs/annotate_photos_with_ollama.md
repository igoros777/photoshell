# annotate_photos_with_ollama.sh

`annotate_photos_with_ollama.sh` runs one Ollama metadata workflow at a time:

- `--description` (default): generate a natural-language description and write it to:
  - `IPTC:Caption-Abstract`
- `--keywords`: generate keywords and populate `IPTC:Keywords` only when it is empty.
- `--headline`: generate a short headline and populate `IPTC:Headline` only when it is empty. Includes Adobe Stock-optimized title prompts.

All AI-generated metadata stays in IPTC fields. The EXIF fields (`ImageDescription`, `UserComment`) are reserved for the technical photo summary written by `extract_photo_summary.sh`. This separation prevents AI captions from clobbering technical capture data and vice versa.

![](../images/cdnmf5r4z6m6vie6gpeyfy8i0n1.jpg)

## Cloud models

A model named `cloud:<provider>/<model>` (e.g. `cloud:anthropic/claude-haiku-5-5`) is asked through
`scripts/lib/cloud_ai.py` instead of Ollama. Such a run comes from PhotoShell's web UI, which gives the
step its plan (every Annotate step of the run on that model, with its prompt), a cache folder and the
provider's key in its environment (`PHOTOSHELL_AI_PLAN`, `PHOTOSHELL_AI_CACHE`, `PHOTOSHELL_AI_KEY`).
Before its loop the script asks the model about every photo, four at a time, all the run's fields in
one request, and the loop takes each answer from the cache. `--print-prompt` prints the prompt a run
would use and exits (the web UI builds the plan with it).

Photos without a photo summary now get their place from the reverse geocoder (Geocod.io or the offline
places) when they have GPS, for local and cloud models alike.

## Why This Script Exists

Photo collections often have inconsistent captions and missing keyword tags.

This script provides repeatable, model-driven enrichment while preserving a strict write policy per workflow.

## Workflows

Description workflow:

1. Runs `ollama run` with a description prompt.
2. Normalizes output.
3. Writes to `IPTC:Caption-Abstract` only.
4. Leaves all EXIF fields unchanged so the technical summary from `extract_photo_summary.sh` is preserved.

Keywords workflow:

1. Reads `IPTC:Keywords`.
2. Skips files where keywords are already populated.
3. Runs `ollama run` with a keyword prompt.
4. Parses model output into keyword values.
5. Writes `IPTC:Keywords` when originally empty.

Headline workflow:

1. Reads `IPTC:Headline`.
2. Skips files where the headline is already populated.
3. Runs `ollama run` with a headline prompt.
4. Normalizes output.
5. Writes `IPTC:Headline` when originally empty.

## Workflow Selection Rules

- Workflows are mutually exclusive.
- Use at most one of:
  - `--description` (default if neither flag is passed)
  - `--keywords`
  - `--headline`

## Input Modes

Exactly one input mode is used:

- directory scan (default): current directory or provided `DIRECTORY`
- single file: `--file <path>`
- list file: `--list <path>` (one file path per line)

Rules:

- `--file` and `--list` cannot be used together.
- `DIRECTORY` cannot be combined with `--file` or `--list`.
- `--recursive` is relevant only for directory mode.

## Prompt Selection

Each workflow has a built-in fallback prompt plus a default prompt file:

- Description: `scripts/annotate_photos_with_ollama.prompts.txt`
- Keywords: `scripts/annotate_photos_with_ollama.keywords.prompts.txt`
- Headline: `scripts/annotate_photos_with_ollama.headline.prompts.txt`

Prompt file format:

- One prompt per line: `<integer>|<prompt text>`
- Example: `1|Describe the image...`

Prompt options (apply to the active workflow):

- `--list-prompts`: list prompts from the active workflow prompt file and exit.
- `--prompt-id <id>`: choose a prompt by integer ID.
- `--prompt-id 0`: force built-in fallback prompt.
- `--prompt-file <path>`: use a custom prompt file for the active workflow.

## Requirements

- Bash
- `ollama`
- `exiftool`
- `find`

## Usage

Description workflow (default), recursive:

```bash
./scripts/annotate_photos_with_ollama.sh -r /photos/archive
```

Keywords workflow, recursive:

```bash
./scripts/annotate_photos_with_ollama.sh --keywords -r /photos/archive
```

Keywords workflow with prompt ID 1:

```bash
./scripts/annotate_photos_with_ollama.sh --keywords --prompt-id 1 -r /photos/archive
```

List prompts for keywords workflow:

```bash
./scripts/annotate_photos_with_ollama.sh --keywords --list-prompts
```

Single file:

```bash
./scripts/annotate_photos_with_ollama.sh --file /photos/archive/img001.cr3
```

List file:

```bash
./scripts/annotate_photos_with_ollama.sh --list /photos/archive/file_list.txt
```

Custom model:

```bash
./scripts/annotate_photos_with_ollama.sh -m gemma3:12b -r /photos/archive
```

## Sample Output

Here's a sample contact sheet generated using the `./scripts/contact_sheet.sh` script after running `annotate_photos_with_ollama.sh` in description mode.

![](https://raw.githubusercontent.com/igoros777/photoshell/main/images/proof_dark.jpg)

## List File Format

- One path per line.
- Blank lines are ignored.
- Lines starting with `#` are treated as comments.
- Relative paths are resolved relative to the list file location.
- Missing or unsupported entries are skipped with warnings.

## Supported Image Extensions

`jpg`, `jpeg`, `jpe`, `png`, `tif`, `tiff`, `heic`, `heif`, `webp`, `bmp`, `gif`, `dng`, `arw`, `cr2`, `cr3`, `nef`, `nrw`, `orf`, `raf`, `rw2`, `pef`, `srw`, `x3f`

## Safety Notes

- Metadata writes use `exiftool -overwrite_original` (the original file is replaced).
- Description mode writes `IPTC:Caption-Abstract` only, and skips photos that already have a caption unless `--overwrite` is given (keywords and headline behave the same way).
- RAW, HEIC and TIFF files are sent to the model as their embedded JPEG preview.
- IPTC text is written as UTF-8; existing Latin-1 text is converted first.
- Keywords mode writes `IPTC:Keywords` only when the field is empty, and skips already-populated files.
- All `EXIF:*` fields are intentionally left unchanged by this script — the technical photo summary lives in `EXIF:ImageDescription` and `EXIF:UserComment` (written by `extract_photo_summary.sh`).
- On files with multi-segment EXIF (e.g. Nikon Z exports), the script falls back to writing IPTC + XMP only.
- Test on a copy first if you need a reversible workflow. (From the web UI every run is recorded and can be undone; with "Send to the inbox", the default there since 2.2, nothing is written until you approve a suggestion.)

## Common options and exit status

This script follows the shared PhotoShell conventions (see the README, "Script conventions").

- `-n`, `--dry-run`: list what would be annotated. No model calls, nothing written, Ollama does not need to be running. (`-n` used to mean `--no-recursive`, which still works.)
- `--files-from FILE` (same as `-l`/`--list`): process only the files listed in FILE (one per line, relative to the list's folder; blank lines and `#` comments ignored). Missing entries count as failures.
- `--overwrite`: replace existing captions, keywords or headlines.
- `--suggest`: don't write anything; each result is printed as an `@@suggest {"file","field","value","current","model","prompt"}` line (with `PHOTOSHELL_PROGRESS=1`, as the web UI runs it) for PhotoShell's **AI inbox**, where it's shown beside the field's current value to approve, edit or dismiss. Photos whose field is already filled are asked about too (nothing changes without approval). `field` is `caption`, `keywords` (value and current are `", "`-joined lists) or `headline`; `prompt` is the prompt ID, `default` (the built-in prompt) or `custom` (from `--prompt-file`).
- `--exclude-from FILE`: leave out the photos listed in FILE (full paths, one per line), in either mode. The web UI uses it so a shoot-level run asks the model once per full export, not again for its copies.
- Exit status: `0` every file succeeded, `1` usage or fatal error, `3` finished but some files failed (the web UI shows that step in yellow with a warning).


## Protect RAW originals

With Protect RAW originals on, a camera file this step would write is refused before its first write (an older shoot's RAW without a sidecar, a DNG): `REFUSED` and `@@refused` lines, exit 4; with `PHOTOSHELL_RAW_LEAVE_OUT=1` (the web UI's "Leave these out and run") or in a dry run they are left out. Any other RAW is written through a metadata-only copy and its changes go to its XMP sidecar; the RAW's bytes never change. See the web UI help, *Protect RAW originals*.
