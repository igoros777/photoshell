#!/usr/bin/env bash
# ----------------------------------------------------------------------------
# Copy a camera card into a shoot (Create Project Folders' layout): files go
# to originals/<category>/<equipment>/photos/raw|jpg|dng or videos/original by
# camera and type, each copy checked (SHA-256) against the card, nothing in
# the shoot overwritten, and the card never written to.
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
SCRIPT_DIR="$(cd "$(dirname "${_ps_self}")" && pwd)"
source "${SCRIPT_DIR}/lib/common.sh"

SCRIPT_NAME="$(basename "$0")"
SOURCE=""
SHOOT=""
LIBRARY=""
NAME=""
DATE=""
CONFIG="${SCRIPT_DIR}/photofolders.config.sh"
CAMERAS=()

usage() {
  cat <<EOF
Usage:
  ${SCRIPT_NAME} SOURCE --shoot DIR [options]
  ${SCRIPT_NAME} SOURCE --library DIR --name NAME [--date YYYY-MM-DD] [options]

Purpose:
  Copy a camera card (SOURCE: the card's folder; its DCIM folder if it has
  one) into a shoot. A new shoot is created in Create Project Folders' layout
  as "<library>/<date> <name>"; the date defaults to the earliest capture date
  on the card. Files go to originals/<category>/<equipment>/... by camera
  (EXIF Make/Model matched to the config's equipment names) and type:
  RAW to photos/raw (DNG to photos/dng where the category has it), JPG, HEIC
  and TIFF to photos/jpg, videos to videos/original. Other files stay on the
  card and are listed.

  Every copy is checked against the card (SHA-256) before it gets its name.
  A shot the shoot already has (same capture time, camera, size and type,
  also when renamed or moved to _rejects/) is skipped. A new shot whose name
  is taken gets "name (2).ext", and both files of a NEF+JPG pair get the same
  suffix. Nothing is overwritten and nothing on the card is changed.

Options:
  --shoot DIR              Add to this existing shoot
  --library DIR            Create the shoot in this folder (with --name)
  --name NAME              The new shoot's name
  --date YYYY-MM-DD        The new shoot's date
  --camera "MODEL=CATEGORY/EQUIPMENT"
                           Where a camera's files go, e.g.
                           "Canon EOS R5=photo_cameras/R5" (repeatable)
  --config FILE            Create Project Folders config
                           (default: scripts/photofolders.config.sh)
  -n, --dry-run            Show what would be copied; copy nothing
  -h, --help               Show this help

Exit codes: 0 done, 1 usage error, 3 some files failed.
EOF
}

while [[ $# -gt 0 ]]; do
  if ps_take_common_flag "dry_run" "$@"; then
    shift "${PS_SHIFT}"
    continue
  fi
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --shoot|--library|--name|--date|--camera|--config)
      [[ $# -ge 2 && -n "$2" ]] || ps_die "$1 requires a value"
      case "$1" in
        --shoot) SHOOT="$2" ;;
        --library) LIBRARY="$2" ;;
        --name) NAME="$2" ;;
        --date) DATE="$2" ;;
        --camera) CAMERAS+=("$2") ;;
        --config) CONFIG="$2" ;;
      esac
      shift 2 ;;
    -*) ps_die "unknown option: $1 (see --help)" ;;
    *)
      [[ -z "${SOURCE}" ]] || ps_die "one card at a time: ${SOURCE} and $1"
      SOURCE="$1"
      shift ;;
  esac
done

[[ -n "${SOURCE}" ]] || ps_die "name the card's folder (see --help)"
[[ -d "${SOURCE}" ]] || ps_die "not a folder: ${SOURCE}"
if [[ -n "${SHOOT}" ]]; then
  [[ -z "${LIBRARY}${NAME}${DATE}" ]] || ps_die "--shoot or --library with --name, not both"
  [[ -d "${SHOOT}" ]] || ps_die "no such shoot: ${SHOOT}"
else
  [[ -n "${LIBRARY}" && -n "${NAME}" ]] || ps_die "say where the files go: --shoot DIR, or --library DIR --name NAME"
fi
[[ -f "${CONFIG}" ]] || ps_die "no such config: ${CONFIG}"
command -v exiftool >/dev/null 2>&1 || ps_die "exiftool is not installed"
command -v python3 >/dev/null 2>&1 || ps_die "python3 is required"

# The config's categories, one per line: id, path, equipment;..., subfolders;...
categories() {
  (
    set +u
    # shellcheck disable=SC1090  # the user's config
    source "$1"
    local -a ids=()
    local id p e s
    IFS=';' read -r -a ids <<< "${CFG_CATEGORY_IDS:-}"
    for id in "${ids[@]}"; do
      [[ "${id}" =~ ^[A-Za-z0-9_]+$ ]] || continue
      p="CFG_CATEGORY_PATH_${id}"
      e="CFG_CATEGORY_EQUIPMENT_${id}"
      s="CFG_CATEGORY_SUBFOLDERS_${id}"
      printf '%s\t%s\t%s\t%s\n' "${id}" "${!p:-${id}}" "${!e:-}" "${!s:-}"
    done
  )
}

args=(--source "${SOURCE}" --categories - --config "${CONFIG}" --photofolders "${SCRIPT_DIR}/photofolders.sh")
[[ -n "${SHOOT}" ]] && args+=(--shoot "${SHOOT}")
[[ -n "${LIBRARY}" ]] && args+=(--library "${LIBRARY}" --name "${NAME}")
[[ -n "${DATE}" ]] && args+=(--date "${DATE}")
for camera in "${CAMERAS[@]}"; do
  args+=(--camera "${camera}")
done
[[ "${PS_DRY_RUN}" -eq 1 ]] && args+=(--dry-run)

rc=0
categories "${CONFIG}" | python3 -I "${SCRIPT_DIR}/lib/ingest.py" "${args[@]}" || rc=$?
exit "${rc}"
