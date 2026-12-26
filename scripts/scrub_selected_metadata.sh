#!/usr/bin/env bash
#
#                                      |
#                                  ___/"\___
#                          __________/ o \__________
#                            (I) (G) \___/ (O) (R)
#                                Igor Oseledko
#                               igor@igoros.com
#                                 2026-02-21
# ----------------------------------------------------------------------------
# Scrub selected metadata fields from image files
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

SCRIPT_NAME="$(basename "$0")"
TARGET_DIR="."
TARGET_DIR_SET=0
DRY_RUN=0
FULL_RECURSION=0
RECURSION_LEVEL=0
EXIF_FIELDS_RAW=""
IPTC_FIELDS_RAW=""
EXIF_FIELDS_SET=0
IPTC_FIELDS_SET=0

declare -a FILES=()

usage() {
  cat <<EOF
Usage:
  ${SCRIPT_NAME} [options] [DIRECTORY]

By default, scrubs these metadata fields:
  - EXIF UserComment
  - EXIF ImageDescription
  - IPTC Caption (Caption-Abstract)
  - IPTC Keywords

Options:
  -n, --dry-run          Print what would be changed without writing
      --exif TAGS        Comma-separated EXIF tags/patterns to scrub
                         Example: --exif "UserComment,ImageDescription"
      --iptc TAGS        Comma-separated IPTC tags/patterns to scrub
                         Example: --iptc "Caption*"
  -r, --recursive [N]    Recursion control:
                         -r 0     no recursion (default)
                         -r N     recurse N levels deep
                         -r       full recursion
  -h, --help             Show this help

Examples:
  ${SCRIPT_NAME}
  ${SCRIPT_NAME} -n
  ${SCRIPT_NAME} -r 0 /photos
  ${SCRIPT_NAME} -r 2 /photos
  ${SCRIPT_NAME} -r /photos
  ${SCRIPT_NAME} --exif "UserComment,ImageDescription" --iptc "Caption*"
EOF
}

die() {
  echo "Error: $*" >&2
  exit 1
}

trim() {
  local s="$1"
  s="${s#"${s%%[![:space:]]*}"}"
  s="${s%"${s##*[![:space:]]}"}"
  printf '%s' "${s}"
}

parse_csv_into_array() {
  local raw="$1"
  local -n out_ref="$2"
  out_ref=()

  local part
  IFS=',' read -r -a _parts <<< "${raw}"
  for part in "${_parts[@]}"; do
    part="$(trim "${part}")"
    [[ -z "${part}" ]] && continue
    out_ref+=("${part}")
  done
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -n|--dry-run)
      DRY_RUN=1
      shift
      ;;
    --exif)
      [[ $# -gt 1 ]] || die "Missing value for --exif"
      EXIF_FIELDS_RAW="$2"
      EXIF_FIELDS_SET=1
      shift 2
      ;;
    --iptc)
      [[ $# -gt 1 ]] || die "Missing value for --iptc"
      IPTC_FIELDS_RAW="$2"
      IPTC_FIELDS_SET=1
      shift 2
      ;;
    -r|--recursive)
      if [[ $# -gt 1 && "$2" =~ ^[0-9]+$ ]]; then
        FULL_RECURSION=0
        RECURSION_LEVEL="$2"
        shift 2
      else
        FULL_RECURSION=1
        shift
      fi
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    --)
      shift
      break
      ;;
    -*)
      if ps_take_common_flag "files_from" "$@"; then
        shift "${PS_SHIFT}"
      else
        die "Unknown option: $1"
      fi
      ;;
    *)
      if [[ "${TARGET_DIR_SET}" -eq 1 ]]; then
        die "Unexpected extra argument: $1"
      fi
      TARGET_DIR="$1"
      TARGET_DIR_SET=1
      shift
      ;;
  esac
done

if [[ $# -gt 0 ]]; then
  if [[ "${TARGET_DIR_SET}" -eq 1 ]]; then
    die "Unexpected extra argument(s): $*"
  fi
  TARGET_DIR="$1"
  TARGET_DIR_SET=1
  shift
fi

if [[ $# -gt 0 ]]; then
  die "Unexpected extra argument(s): $*"
fi

if ! command -v exiftool >/dev/null 2>&1; then
  die "exiftool not found. Install it and try again."
fi

if [[ ! -d "${TARGET_DIR}" ]]; then
  die "Directory does not exist: ${TARGET_DIR}"
fi

TARGET_DIR="$(cd "${TARGET_DIR}" && pwd)"

build_find_args() {
  declare -a args
  args=("${TARGET_DIR}")

  if [[ "${FULL_RECURSION}" -eq 0 ]]; then
    local max_depth
    max_depth=$((RECURSION_LEVEL + 1))
    args+=( -maxdepth "${max_depth}" )
  fi
  if [[ "${FULL_RECURSION}" -eq 1 || "${RECURSION_LEVEL}" -gt 0 ]]; then
    local -a prune=()
    mapfile -d '' -t prune < <(ps_originals_prune_args "${TARGET_DIR}")
    args+=("${prune[@]}")
  fi

  # .photoshell holds run records and kept Sync exports: never photos to process
  args+=(
    -name .photoshell -prune -o
    -type f
    \(
      -iname "*.jpg" -o -iname "*.jpeg" -o
      -iname "*.tif" -o -iname "*.tiff" -o
      -iname "*.png" -o -iname "*.heic" -o -iname "*.heif" -o
      -iname "*.cr2" -o -iname "*.cr3" -o -iname "*.arw" -o
      -iname "*.dng" -o -iname "*.nef" -o -iname "*.raf" -o
      -iname "*.orf" -o -iname "*.rw2"
    \)
    -print0
  )

  printf '%s\0' "${args[@]}"
}

SCRUB_TYPES="jpg,jpeg,tif,tiff,png,heic,heif,cr2,cr3,arw,dng,nef,raf,orf,rw2"
if [[ -n "${PS_FILES_FROM}" ]]; then
  list_tmp="$(mktemp)"
  ps_discover_files "${list_tmp}" "${TARGET_DIR}" "${SCRUB_TYPES}" 0 "${PS_FILES_FROM}"
  mapfile -t FILES < "${list_tmp}"
  rm -f "${list_tmp}"
else
  readarray -d '' -t FIND_ARGS < <(build_find_args)
  while IFS= read -r -d '' file; do
    FILES+=("${file}")
  done < <(find "${FIND_ARGS[@]}" | LC_ALL=C sort -z)
fi

# Protect RAW originals: Scrub changes the file itself; a protected camera file stops it before its first
# write (or, left out, is not scrubbed)
ps_refuse_gate FILES "${DRY_RUN}" --in-file || exit $?

if [[ "${#FILES[@]}" -eq 0 ]]; then
  echo "No matching image files found in: ${TARGET_DIR}"
  ps_exit_status
fi

declare -a TAG_ARGS
declare -a SELECTED_EXIF_FIELDS
declare -a SELECTED_IPTC_FIELDS

if [[ "${EXIF_FIELDS_SET}" -eq 0 && "${IPTC_FIELDS_SET}" -eq 0 ]]; then
  SELECTED_EXIF_FIELDS=("UserComment" "ImageDescription")
  SELECTED_IPTC_FIELDS=("Caption" "Caption-Abstract" "Keywords")
else
  if [[ "${EXIF_FIELDS_SET}" -eq 1 ]]; then
    parse_csv_into_array "${EXIF_FIELDS_RAW}" SELECTED_EXIF_FIELDS
  else
    SELECTED_EXIF_FIELDS=()
  fi

  if [[ "${IPTC_FIELDS_SET}" -eq 1 ]]; then
    parse_csv_into_array "${IPTC_FIELDS_RAW}" SELECTED_IPTC_FIELDS
  else
    SELECTED_IPTC_FIELDS=()
  fi
fi

TAG_ARGS=(-overwrite_original)
for tag in "${SELECTED_EXIF_FIELDS[@]}"; do
  TAG_ARGS+=("-EXIF:${tag}=")
done
for tag in "${SELECTED_IPTC_FIELDS[@]}"; do
  TAG_ARGS+=("-IPTC:${tag}=")
done

if [[ "${#TAG_ARGS[@]}" -le 1 ]]; then
  die "No tags selected to scrub. Use --exif and/or --iptc with at least one tag."
fi

# The sidecar fields those tags stand for (a RAW's sidecar loses them too)
SYNC_FIELDS=()
for tag in "${SELECTED_EXIF_FIELDS[@]}" "${SELECTED_IPTC_FIELDS[@]}"; do
  case "${tag,,}" in
    caption*) SYNC_FIELDS+=(caption) ;;
    keyword*) SYNC_FIELDS+=(keywords) ;;
    headline*) SYNC_FIELDS+=(headline) ;;
    city*) SYNC_FIELDS+=(city) ;;
    province*|state*) SYNC_FIELDS+=(state) ;;
    country*) SYNC_FIELDS+=(country) ;;
    copyright*) SYNC_FIELDS+=(copyright) ;;
    by-line*|artist*) SYNC_FIELDS+=(creator) ;;
    credit*) SYNC_FIELDS+=(credit) ;;
    gps*) SYNC_FIELDS+=(gps) ;;
  esac
done

if [[ "${DRY_RUN}" -eq 1 ]]; then
  echo "[DRY-RUN] Files to scrub: ${#FILES[@]}"
  echo "[DRY-RUN] EXIF tags: ${SELECTED_EXIF_FIELDS[*]:-(none)}"
  echo "[DRY-RUN] IPTC tags: ${SELECTED_IPTC_FIELDS[*]:-(none)}"
  for file in "${FILES[@]}"; do
    echo "[DRY-RUN] ${file}"
    ps_plan_args "${file}" "${TAG_ARGS[@]}"
  done
  ps_exit_status
fi

echo "Scrubbing metadata from ${#FILES[@]} file(s)..."
idx=0
for file in "${FILES[@]}"; do
  idx=$((idx + 1))
  ps_progress "${idx}" "${#FILES[@]}" "${file}"
  # (a protected camera file is never scrubbed, whatever reached this loop: Protect RAW originals)
  if _ps_is_camera_file "${file}" && [[ "$(ps_write_kind "${file}")" != "file" ]]; then
    echo "REFUSED $(basename -- "${file}"): a protected camera file (use Copy without location)"
    ps_fail
    continue
  fi
  if exiftool -q -q "${TAG_ARGS[@]}" "${file}"; then
    echo "Scrubbed: ${file}"
    [[ "${#SYNC_FIELDS[@]}" -gt 0 ]] && { ps_sidecar_sync "${file}" "${SYNC_FIELDS[@]}" || true; }
    ps_ok
  else
    echo "FAIL: ${file}"
    ps_fail
  fi
done

echo "Done: ${PS_OK} scrubbed, ${PS_FAILED} failed."
ps_exit_status
