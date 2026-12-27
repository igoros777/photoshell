#!/usr/bin/env bash
#
#                                      |
#                                  ___/"\___
#                          __________/ o \__________
#                            (I) (G) \___/ (O) (R)
#                                Igor Oseledko
#                           igor@comradegeneral.com
#                                 2025-11-02
# ----------------------------------------------------------------------------
set -euo pipefail
# Load scripts/lib/common.sh from next to this script, following symlinks
# (portable: macOS has no readlink -f).
_ps_self="${BASH_SOURCE[0]}"
while [[ -L "${_ps_self}" ]]; do
  _ps_target="$(readlink "${_ps_self}")"
  [[ "${_ps_target}" == /* ]] || _ps_target="$(dirname "${_ps_self}")/${_ps_target}"
  _ps_self="${_ps_target}"
done
source "$(cd "$(dirname "${_ps_self}")" && pwd)/lib/common.sh"

# Usage:
#   ./sync_exif_and_rename.sh /path/to/processed/exports [--orig-dir /path/to/originals] [--dry-run]
#
# Does:
#   a) Processes JPG/JPEG in the given target folder (non-recursive)
#   b) Finds a matching original by filename stem (stripping trailing editor/upscale suffixes)
#   c) Copies all EXIF from original to target JPEG, overwriting metadata
#   d) Renames the target JPEG to match the original's basename (stem) with .jpg
# ----------------------------------------------------------------------------
DRY_RUN=0
TARGET_DIR=""
ORIG_DIR=""

usage() {
  cat <<'EOF'
Usage:
  ./sync_exif_and_rename.sh <target-dir> [--orig-dir <originals-dir>] [--dry-run]

Arguments:
  <target-dir>   Folder containing exported JPG/JPEG files to fix (non-recursive).

Options:
  --orig-dir     Explicit originals folder. If omitted, script tries to auto-find
                 an "originals" directory by walking up from <target-dir>.
  -n, --dry-run  Print planned actions without writing metadata or renaming files.
  --files-from FILE
                 Only sync the exports listed in FILE (one per line).
  -h, --help     Show this help text.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -n|--dry-run)
      DRY_RUN=1
      shift
      ;;
    --orig-dir)
      if [[ $# -lt 2 ]]; then
        echo "Missing value for --orig-dir."
        usage
        exit 1
      fi
      ORIG_DIR="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      if ps_take_common_flag "files_from" "$@"; then
        shift "${PS_SHIFT}"
        continue
      fi
      echo "Unknown option: $1"
      usage
      exit 1
      ;;
    *)
      if [[ -n "$TARGET_DIR" ]]; then
        echo "Unexpected extra argument: $1"
        usage
        exit 1
      fi
      TARGET_DIR="$1"
      shift
      ;;
  esac
done

if [[ -z "$TARGET_DIR" ]]; then
  echo "Missing required <target-dir>."
  usage
  exit 1
fi

if ! command -v exiftool >/dev/null 2>&1; then
  echo "exiftool not found. Install it and try again."
  exit 1
fi

# Resolve folders
if [[ ! -d "$TARGET_DIR" ]]; then
  echo "Target directory does not exist: $TARGET_DIR"
  exit 1
fi
# The physical path: listed files (--files-from) are real paths, and the kept
# copies must sit at the same relative path the run record expects
TARGET_DIR="$(cd "$TARGET_DIR" && pwd -P)"

if [[ -n "$ORIG_DIR" ]]; then
  if [[ ! -d "$ORIG_DIR" ]]; then
    echo "Originals directory does not exist: $ORIG_DIR"
    exit 1
  fi
  ORIG_DIR="$(cd "$ORIG_DIR" && pwd)"
else
  search_dir="$TARGET_DIR"
  while :; do
    parent_dir="$(dirname "$search_dir")"
    candidate="$parent_dir/originals"
    if [[ -d "$candidate" ]]; then
      ORIG_DIR="$(cd "$candidate" && pwd)"
      break
    fi
    if [[ "$parent_dir" == "$search_dir" ]]; then
      break
    fi
    search_dir="$parent_dir"
  done
fi

if [[ -z "$ORIG_DIR" || ! -d "$ORIG_DIR" ]]; then
  echo "Can't find an originals directory. Pass it explicitly with --orig-dir."
  exit 1
fi

echo "Target: $TARGET_DIR"
echo "Originals: $ORIG_DIR"
[[ $DRY_RUN -eq 1 ]] && echo "[DRY-RUN mode]"

# Prefer raw-ish originals first if multiple are found
# Extend this list to taste; first match wins.
PREFERRED_EXTS=(
  NEF CR3 CR2 ARW RAF DNG ORF RW2 RWL SRW
  HEIC HEIF
  JPG JPEG
  DNG TIFF TIF PNG BMP GIF
)

shopt -s nullglob

# Build upfront index of originals to avoid per-file find calls (O(n) vs O(n*m))
# Bash variables cannot hold NUL bytes, so candidates for one stem are joined
# with the ASCII unit separator (0x1F), which no real file name contains;
# file names with line breaks work.
declare -A ORIG_MAP
_orig_count=0
while IFS= read -r -d '' f; do
    stem="$(basename "$f")"
    stem="${stem%.*}"
    key="${stem,,}"
    if [[ -n "${ORIG_MAP[$key]+_}" ]]; then
        ORIG_MAP["$key"]+=$'\x1f'"$f"
    else
        ORIG_MAP["$key"]="$f"
    fi
    ((_orig_count++)) || true
done < <(find "$ORIG_DIR" -name .photoshell -prune -o -type f -print0)
echo "Indexed ${_orig_count} original file(s) from: $ORIG_DIR"

# Files that could not be synced (exit status 3 when > 0)
FAILED=0

# Exports to sync: the folder's JPEGs, or the ones named in --files-from
targets_file="$(mktemp)"
trap 'rm -f "${targets_file}"' EXIT
# NUL-separated, so an export whose name contains a line break stays one file
if [[ -n "${PS_FILES_FROM}" ]]; then
  ps_discover_files0 "${targets_file}" "${TARGET_DIR}" "jpg,jpeg" 0 "${PS_FILES_FROM}"
else
  ps_discover_files0 "${targets_file}" "${TARGET_DIR}" "jpg,jpeg" 0
fi
sync_total="${PS_FOUND}"
sync_idx=0

# Find JPGs only at this level
while IFS= read -r -d '' jpg; do
  sync_idx=$((sync_idx + 1))
  ps_progress "${sync_idx}" "${sync_total}" "${jpg}"
  base="$(basename "$jpg")"
  dir="$(dirname "$jpg")"
  # stem is the export basename without common editor/upscale suffixes
  base_no_ext="${base%.*}"
  stem="$base_no_ext"
  # Peel trailing editor/upscale noise tokens
  noise_regex='(.*)[_-](edit|enhanced|nr|luminarai|luminarneo|hdr|cloud|redefine|realistic|gigapixel|pano|panorama)$'
  while :; do
    lower="${stem,,}"
    if [[ "$lower" =~ $noise_regex ]]; then
      stem="${BASH_REMATCH[1]}"
      continue
    fi
    # Drop trailing upscale markers like "-2x"
    if [[ "$lower" =~ (.*)[_-][0-9]+x$ ]]; then
      stem="${BASH_REMATCH[1]}"
      continue
    fi
    # Drop trailing duplicate counters like "-2" or "_3" (but keep 4-digit shot numbers)
    if [[ "$lower" =~ (.*)[_-][0-9]{1,2}$ ]]; then
      stem="${BASH_REMATCH[1]}"
      continue
    fi
    break
  done
  # Strip any leftover embedded extension like "foo.JPG-Edit.jpg"
  stem="${stem%.*}"

  stem_with_prefix="$stem"
  stem_no_prefix="$stem_with_prefix"
  # Drop leading datetime prefixes like 2022-07-06_16-08-22_
  if [[ "${stem_no_prefix,,}" =~ ^[0-9]{4}[-_][0-9]{2}[-_][0-9]{2}([-_][0-9]{2}[-_][0-9]{2}[-_][0-9]{2})?[-_]+(.+)$ ]]; then
    stem_no_prefix="${BASH_REMATCH[2]}"
  fi

  stem_candidates=()
  if [[ "$stem_no_prefix" != "$stem_with_prefix" ]]; then
    stem_candidates+=("$stem_no_prefix" "$stem_with_prefix")
  else
    stem_candidates+=("$stem_with_prefix")
  fi

  candidates=()
  stem_used=""
  stems_tried=()

  # Use the upfront ORIG_MAP index instead of per-file find calls
  for candidate_stem in "${stem_candidates[@]}"; do
    stems_tried+=("$candidate_stem")
    key="${candidate_stem,,}"
    if [[ -n "${ORIG_MAP[$key]+_}" ]]; then
      mapfile -t -d $'\x1f' candidates < <(printf '%s' "${ORIG_MAP[$key]}")
    fi

    # Fallback: try replacing underscores with hyphens if nothing matched
    if [[ ${#candidates[@]} -eq 0 ]]; then
      alt_stem="${candidate_stem//_/-}"
      if [[ "$alt_stem" != "$candidate_stem" ]]; then
        stems_tried+=("$alt_stem")
        alt_key="${alt_stem,,}"
        if [[ -n "${ORIG_MAP[$alt_key]+_}" ]]; then
          mapfile -t -d $'\x1f' candidates < <(printf '%s' "${ORIG_MAP[$alt_key]}")
          echo "  fallback stem: $alt_stem"
          candidate_stem="$alt_stem"
        fi
      fi
    fi

    if [[ ${#candidates[@]} -gt 0 ]]; then
      stem_used="$candidate_stem"
      break
    fi
  done

  if [[ ${#candidates[@]} -eq 0 ]]; then
    echo "No original found for: $base (stems tried: ${stems_tried[*]})"
    continue
  fi

  pick=""
  # Try preferred extensions first
  for ext in "${PREFERRED_EXTS[@]}"; do
    for c in "${candidates[@]}"; do
      if [[ "${c,,}" == *".${ext,,}" ]]; then
        pick="$c"
        break 2
      fi
    done
  done
  # If none matched preferred list, just take the first candidate
  if [[ -z "$pick" ]]; then
    pick="${candidates[0]}"
  fi

  orig_base="$(basename "$pick")"
  orig_stem="${orig_base%.*}"
  new_name="${orig_stem}.jpg"
  new_path="$dir/$new_name"

  # Verify the selected source file actually exists
  if [[ ! -f "$pick" ]]; then
    echo "ERROR: Source file does not exist: $pick"
    FAILED=$((FAILED + 1))
    echo "  (matched stem '$stem_used' but file is missing)"
    continue
  fi

  # Compute relative path for display
  rel_source="$(realpath --relative-to="$TARGET_DIR" "$pick" 2>/dev/null)" || rel_source="$pick"

  echo "Processing:"
  echo "  target: $base"
  echo "  source: $rel_source"
  echo "  candidates found: ${#candidates[@]} (picked: $(basename "$pick"))"
  echo "  rename: $base -> $new_name"
  if [[ $DRY_RUN -eq 1 ]]; then
    ps_plan_note "$jpg" "metadata copied from $orig_base"
    [[ "$jpg" != "$new_path" ]] && ps_renamed "$jpg" "$new_path"
  fi

  if [[ $DRY_RUN -eq 0 ]]; then

    # Build the synced file next to the export and swap it in only when
    # exiftool succeeded, so a failed copy never leaves the export stripped.
    # One pass: drop all tags except the export's ICC colour profile (its
    # pixels are in that space), keep its own Orientation (the pixels were
    # rotated for it), copy everything else from the original.
    tmp="${dir}/.ps_sync.$$.${base}"
    rm -f -- "$tmp"
    if [[ -z "$(exiftool -q -q -s3 -FileType "$pick" 2>/dev/null)" ]] \
       || ! exiftool -q -q -o "$tmp" -all= --icc_profile:all -tagsfromfile @ -Orientation \
              -tagsfromfile "$pick" -all:all --Orientation -codedcharacterset=utf8 \
              "$jpg" 2>/dev/null \
       || [[ ! -s "$tmp" ]]; then
      rm -f -- "$tmp"
      echo "  ERROR: Failed to copy tags from $rel_source to $base (export left unchanged)"
      FAILED=$((FAILED + 1))
      continue
    fi
    # what PhotoShell shows for the original: a RAW's sidecar values, fields hidden in PhotoShell left out
    if { ps_is_raw "$pick" && ps_sidecar_of "$pick" >/dev/null; } \
       || [[ -f "$(dirname -- "$pick")/.photoshell/hidden.json" ]]; then
      if ! python3 -I "${_PS_LIB_DIR}/raw_protect.py" apply-view "$pick" "$tmp"; then
        rm -f -- "$tmp"
        echo "  ERROR: Failed to give $base the original's sidecar values (export left unchanged)"
        FAILED=$((FAILED + 1))
        continue
      fi
    fi

    if ! touch -r "$pick" "$tmp" 2>/dev/null; then
      echo "  WARN: Failed to sync timestamp from $rel_source"
    fi
    # Keep the export's permissions (a new file gets the default umask)
    chmod --reference="$jpg" "$tmp" 2>/dev/null || true
    # Run from the UI: keep the export being replaced in the run's folder so
    # undo can put it back exactly (a move on the same disk, no copy).
    keep=""
    if [[ -n "${PHOTOSHELL_RUN_DIR:-}" ]]; then
      rel_keep="${jpg#"$TARGET_DIR"/}"
      if [[ "$rel_keep" == "$jpg" ]]; then          # listed through a symlink: compare real paths
        rel_keep="$(realpath -- "$jpg")"
        rel_keep="${rel_keep#"$TARGET_DIR"/}"
      fi
      keep="${PHOTOSHELL_RUN_DIR}/replaced/${rel_keep}"
      if ! mkdir -p -- "$(dirname -- "$keep")" || ! mv -f -- "$jpg" "$keep"; then
        rm -f -- "$tmp"
        echo "  ERROR: Could not keep a copy of $base for undo (export left unchanged)"
        FAILED=$((FAILED + 1))
        continue
      fi
    fi
    if ! mv -f -- "$tmp" "$jpg"; then
      rm -f -- "$tmp"
      # Put the export back where it was (it was moved aside for undo)
      if [[ -n "${keep:-}" && -e "$keep" && ! -e "$jpg" ]]; then
        mv -f -- "$keep" "$jpg" || echo "  ERROR: $base is kept at $keep"
      fi
      echo "  ERROR: Failed to replace $base with the synced copy"
      FAILED=$((FAILED + 1))
      continue
    fi

    # Rename to match original's basename
    if [[ "$jpg" != "$new_path" ]]; then
      if [[ "$jpg" -ef "$new_path" ]]; then
        # Same file, different letter case (case-insensitive filesystem such
        # as /mnt/c): rename through a temporary name instead of adding _1.
        mv -f -- "$jpg" "${jpg}.ps_case.$$"
        mv -f -- "${jpg}.ps_case.$$" "$new_path"
        ps_renamed "$jpg" "$new_path"
      else
        if [[ -e "$new_path" ]]; then
          echo "  WARN: $new_name already exists. Appending suffix."
          i=1
          while [[ -e "${dir}/${orig_stem}_$i.jpg" ]]; do i=$((i + 1)); done
          new_path="${dir}/${orig_stem}_$i.jpg"
        fi
        mv -f -- "$jpg" "$new_path"
        ps_renamed "$jpg" "$new_path"
      fi
      jpg="$new_path"
    fi
  fi

done < "${targets_file}"
FAILED=$((FAILED + PS_FAILED))

if [[ $FAILED -gt 0 ]]; then
  echo "Done with ${FAILED} file(s) not synced (see ERROR lines above)."
  exit 3
fi
# ----------------------------------------------------------------------------
# RUNTIME
# \(^_^)                                      __|__
#                                     __|__ *---o0o---*
#                            __|__ *---o0o---*
#                         *---o0o---*
# ----------------------------------------------------------------------------
