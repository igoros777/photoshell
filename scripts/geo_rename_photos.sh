#!/usr/bin/env bash
#
#                                      |
#                                  ___/"\___
#                          __________/ o \__________
#                            (I) (G) \___/ (O) (R)
#                                Igor Oseledko
#                               igor@igoros.com
#                                  2026-02-13
# ----------------------------------------------------------------------------
# Batch-rename photos using EXIF metadata and optional reverse geocoding.
# Filename pattern:
#   YYYYMMDD-HHMMSS-<camera_model>-<location>.<ext>
# Metadata sources:
# - timestamp: DateTimeOriginal (fallback: CreateDate, then ModifyDate)
# - model    : Model
# - GPS      : GPSLatitude,GPSLongitude -> geocod.io reverse lookup
# Fallbacks:
# - missing/failed geocode or API key -> mystery_town
# - missing model -> unknowncamera
# Optional folder structures:
# - none    : keep files in current folder
# - daily   : YYYY/YYYY-MM-DD
# - monthly : YYYY/YYYY-MM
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

# ----------------------------------------------------------------------------
# CONFIGURATION
# ----------------------------------------------------------------------------
configure() {
  DRY_RUN=0
  TARGET_DIR=""
  STRUCTURE="none"
  OVERRIDE_LOCATION=""

  PHOTO_EXTS=(
    jpg jpeg jpe
    heic heif
    tif tiff
    png webp
    dng
    nef cr2 cr3 arw orf rw2 rwl srw raf pef x3f
  )
}

usage() {
  cat <<'EOF'
Usage: geo_rename_photos.sh [-n|--dry-run] [--structure none|daily|monthly]
                            [--location "City, State"] [FOLDER]

Renames the photos in FOLDER (default: the current folder).

Options:
  -n, --dry-run             Print planned changes only (no writes/moves)
  --structure <value>       Optional folder structure:
                            none (default)  -> keep files in current folder
                            daily           -> YYYY/YYYY-MM-DD
                            monthly         -> YYYY/YYYY-MM
  --location <name>         Fallback location for photos without GPS
                            (used instead of "mystery_town")
  -h, --help                Show this help

Exit status: 0 ok, 1 usage error, 3 some files could not be geocoded.

Environment:
  GEOCODIO_API_KEY          geocod.io API key (recommended)
EOF
}

check_requirements() {
  local missing=0
  local cmd
  for cmd in exiftool curl jq find sed date grep awk; do
    if ! command -v "${cmd}" >/dev/null 2>&1; then
      echo "Missing required command: ${cmd}" >&2
      missing=1
    fi
  done
  if [[ ${missing} -ne 0 ]]; then
    exit 1
  fi
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "${1}" in
      -n|--dry-run)
        DRY_RUN=1
        shift
        ;;
      --structure)
        if [[ $# -lt 2 ]]; then
          echo "Error: --structure requires a value" >&2
          usage
          exit 1
        fi
        case "${2}" in
          none|flat)
            STRUCTURE="none"
            ;;
          daily|day|one|1)
            STRUCTURE="daily"
            ;;
          monthly|month|two|2)
            STRUCTURE="monthly"
            ;;
          *)
            echo "Error: invalid structure '${2}'. Use none|daily|monthly" >&2
            usage
            exit 1
            ;;
        esac
        shift 2
        ;;
      --location)
        if [[ $# -lt 2 ]]; then
          echo "Error: --location requires a value" >&2
          usage
          exit 1
        fi
        OVERRIDE_LOCATION="${2}"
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
        echo "Error: unknown argument '${1}'" >&2
        usage
        exit 1
        ;;
      *)
        if [[ -n "${TARGET_DIR}" ]]; then
          echo "Error: only one folder argument is supported" >&2
          exit 1
        fi
        TARGET_DIR="${1}"
        shift
        ;;
    esac
  done
  # A relative list path means relative to where the command was run
  [[ -n "${PS_FILES_FROM}" ]] && PS_FILES_FROM="$(ps_abspath "${PS_FILES_FROM}")"
  if [[ -n "${TARGET_DIR}" ]]; then
    cd -- "${TARGET_DIR}" 2>/dev/null || { echo "Error: folder not found: ${TARGET_DIR}" >&2; exit 1; }
  fi
}

build_find_expr() {
  FIND_EXPR=()
  local ext
  for ext in "${PHOTO_EXTS[@]}"; do
    [[ ${#FIND_EXPR[@]} -gt 0 ]] && FIND_EXPR+=("-o")
    FIND_EXPR+=("-iname" "*.${ext}")
  done
}

find_photos() {
  if [[ -n "${PS_FILES_FROM}" ]]; then
    find_listed_photos
  else
    build_find_expr
    mapfile -d '' -t PHOTO_FILES < <(
      find . -mindepth 1 -maxdepth 1 -type f \( "${FIND_EXPR[@]}" \) -print0
    )
  fi

  if [[ ${#PHOTO_FILES[@]} -eq 0 ]]; then
    echo "No supported photo files found in current directory."
    ps_exit_status
  fi
  echo "Found ${#PHOTO_FILES[@]} photo file(s)."
}

# --files-from: only the listed photos, which must be in this folder
# (they are renamed within it). Missing or outside entries count as failed.
find_listed_photos() {
  local list_out path types
  list_out="$(mktemp)"
  types="$(IFS=,; echo "${PHOTO_EXTS[*]}")"
  ps_discover_files "${list_out}" "." "${types}" 0 "${PS_FILES_FROM}"
  PHOTO_FILES=()
  while IFS= read -r path; do
    if [[ "$(dirname -- "${path}")" -ef "${PWD}" ]]; then
      PHOTO_FILES+=("./${path##*/}")
    else
      ps_warn "listed file is not in this folder: ${path}"
      ps_fail
    fi
  done < "${list_out}"
  rm -f -- "${list_out}"
}

sanitize_location() {
  echo "${1}" | tr '[:upper:]' '[:lower:]' | \
    sed -e 's/[^A-Za-z0-9._-]/_/g' -e 's/__/_/g' -e 's/^_//' -e 's/_$//'
}

sanitize_model() {
  echo "${1}" | tr '[:upper:]' '[:lower:]' | \
    sed -e 's/[- ]//g' -e 's/[^A-Za-z0-9._-]/_/g' -e 's/__/_/g' -e 's/^_//' -e 's/_$//'
}

# Print the location part of the new name for "lat,lon" (sanitized).
# Returns 2 when the Geocod.io request failed, so the caller can leave the
# file alone instead of naming it after an invented place. No GPS, no key
# or no address: the --location override, else "mystery_town".
resolve_location() {
  local coordinates="${1}" address rc=0
  if [[ -n "${coordinates}" ]]; then
    address="$(ps_geocode_reverse "${coordinates%%,*}" "${coordinates#*,}")" || rc=$?
    [[ ${rc} -eq 2 ]] && return 2
    if [[ ${rc} -eq 0 && -n "${address}" ]]; then
      sanitize_location "${address}"
      return 0
    fi
  fi
  if [[ -n "${OVERRIDE_LOCATION}" ]]; then
    sanitize_location "${OVERRIDE_LOCATION}"
  else
    echo "mystery_town"
  fi
}

normalize_datetime() {
  echo "${1}" | sed 's/^\([0-9]\{4\}\):\([0-9]\{2\}\):\([0-9]\{2\}\)/\1-\2-\3/'
}

choose_target_dir() {
  local epoch="${1}"
  case "${STRUCTURE}" in
    none)
      echo "."
      ;;
    daily)
      date -d "@${epoch}" '+%Y/%Y-%m-%d'
      ;;
    monthly)
      date -d "@${epoch}" '+%Y/%Y-%m'
      ;;
    *)
      echo "."
      ;;
  esac
}

resolve_collision() {
  local source_path="${1}"
  local target_path="${2}"

  if [[ "${source_path}" == "${target_path}" || ! -e "${target_path}" ]]; then
    echo "${target_path}"
    return
  fi

  local dir file base ext i candidate
  dir="$(dirname "${target_path}")"
  file="$(basename "${target_path}")"
  base="${file}"
  ext=""

  if [[ "${file}" == *.* ]]; then
    base="${file%.*}"
    ext=".${file##*.}"
  fi

  # Bound the collision loop to prevent infinite iteration
  local max_attempts=1000
  local attempt=0
  i=1
  while true; do
    ((attempt++))
    if (( attempt > max_attempts )); then
      echo "ERROR: Could not resolve filename collision after $max_attempts attempts for: $1" >&2
      return 1
    fi
    candidate="${dir}/${base}-${i}${ext}"
    if [[ ! -e "${candidate}" || "${source_path}" == "${candidate}" ]]; then
      echo "${candidate}"
      return
    fi
    ((i++))
  done
}

process_photo() {
  local file="${1}"
  local dt_raw dt_norm epoch stamp model_raw model coordinates location ext
  local target_dir target_path final_target

  dt_raw="$(exiftool -s -s -s -DateTimeOriginal "${file}" 2>/dev/null || true)"
  [[ -z "${dt_raw}" ]] && dt_raw="$(exiftool -s -s -s -CreateDate "${file}" 2>/dev/null || true)"
  [[ -z "${dt_raw}" ]] && dt_raw="$(exiftool -s -s -s -ModifyDate "${file}" 2>/dev/null || true)"

  if [[ -z "${dt_raw}" ]]; then
    echo "SKIP $(basename "${file}"): no DateTimeOriginal/CreateDate/ModifyDate"
    ((SKIPPED+=1))
    return
  fi

  dt_norm="$(normalize_datetime "${dt_raw}")"
  epoch="$(date -d "${dt_norm}" +%s 2>/dev/null || true)"
  if [[ -z "${epoch}" ]]; then
    echo "SKIP $(basename "${file}"): invalid date '${dt_raw}'"
    ((SKIPPED+=1))
    return
  fi
  stamp="$(date -d "@${epoch}" '+%Y%m%d-%H%M%S')"

  model_raw="$(exiftool -s -s -s -Model "${file}" 2>/dev/null || true)"
  model="$(sanitize_model "${model_raw}")"
  [[ -z "${model}" ]] && model="unknowncamera"

  coordinates="$(ps_gps_of "${file}")"
  if ! echo "${coordinates}" | grep -qE '^-?[0-9]+([.][0-9]+)?,-?[0-9]+([.][0-9]+)?$'; then
    coordinates=""
  fi
  local geo_rc=0
  location="$(resolve_location "${coordinates}")" || geo_rc=$?
  if [[ ${geo_rc} -eq 2 ]]; then
    # Do not rename with a made-up place when the lookup could not run.
    echo "FAIL $(basename "${file}"): geocoding failed (network or API error); not renamed"
    ((FAILED+=1))
    return
  fi
  [[ -z "${location}" ]] && location="mystery_town"

  ext="${file##*.}"
  ext="$(echo "${ext}" | tr '[:upper:]' '[:lower:]')"

  target_dir="$(choose_target_dir "${epoch}")"
  target_path="${target_dir}/${stamp}-${model}-${location}.${ext}"
  final_target="$(resolve_collision "${file}" "${target_path}")"

  if [[ "${file}" == "${final_target}" ]]; then
    echo "SKIP $(basename "${file}"): already matches target name/location"
    ((SKIPPED+=1))
    return
  fi

  if [[ ${DRY_RUN} -eq 1 ]]; then
    echo "PLAN ${file} -> ${final_target}"
    ps_plan_move_with_sidecar "${file}" "${final_target}"
    ((PLANNED+=1))
    return
  fi

  exiftool -P -overwrite_original_in_place \
    '-XMP-xmpMM:PreservedFileName<${filename;s/\.[^.]*$//}' \
    "${file}" >/dev/null 2>&1 || true

  if [[ "${target_dir}" != "." ]]; then
    mkdir -p "${target_dir}"
  fi

  # (a RAW's sidecar goes with it, or neither moves)
  if ! ps_move_with_sidecar "${file}" "${final_target}"; then
    echo "FAIL $(basename "${file}"): not renamed (its sidecar's new name is taken)"
    ((FAILED+=1))
    return
  fi
  echo "DONE ${file} -> ${final_target}"
  ((RENAMED+=1))
}

# ----------------------------------------------------------------------------
# RUNTIME
# \(^_^)/                                      __|__
#                                     __|__ *---o0o---*
#                            __|__ *---o0o---*
#                         *---o0o---*
# ----------------------------------------------------------------------------
configure
parse_args "$@"
check_requirements
find_photos

PLANNED=0
RENAMED=0
SKIPPED=0
FAILED="${PS_FAILED}"   # listed files that were missing

if [[ ${DRY_RUN} -eq 1 ]]; then
  echo "[DRY-RUN mode: no files will be changed]"
fi

photo_idx=0
for photo_file in "${PHOTO_FILES[@]}"; do
  photo_idx=$((photo_idx + 1))
  ps_progress "${photo_idx}" "${#PHOTO_FILES[@]}" "${photo_file}"
  process_photo "${photo_file}"
done

echo ""
if [[ ${DRY_RUN} -eq 1 ]]; then
  echo "Dry run complete: ${PLANNED} planned, ${SKIPPED} skipped, ${FAILED} failed."
else
  echo "Complete: ${RENAMED} renamed/moved, ${SKIPPED} skipped, ${FAILED} failed."
fi
if [[ ${FAILED} -gt 0 ]]; then
  exit 3
fi
