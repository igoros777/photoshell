#!/usr/bin/env bash
#
#                                      |
#                                  ___/"\___
#                          __________/ o \__________
#                            (I) (G) \___/ (O) (R)
#                                   Igor Os
#                              igor@igoros.com
#                                 2026-03-25
# ----------------------------------------------------------------------------
# Set GPS coordinates on photos using forward geocoding via Geocod.io API.
# Supports randomized spread within a radius for natural-looking distribution.
# ----------------------------------------------------------------------------
# Change Log:
# ****************************************************************************
# 2026-03-25	igor@igoros.com	Wrote this script
# ****************************************************************************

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

INPUT_DIR="."
LOCATION=""
SPREAD_RADIUS=0
SPREAD_UNIT="miles"    # miles | km | yards | meters
RECURSIVE=0
FORCE=0
DRY_RUN=0
FILE_TYPES=""          # empty = all image types

# Default image extensions
DEFAULT_TYPES="jpg,jpeg,png,tif,tiff,heic,heif,webp,bmp,gif,dng,nef,cr2,cr3,arw,orf,rw2,srw,raf,pef,x3f"

usage() {
  cat <<EOF
Usage:
  ${SCRIPT_NAME} [options] -l "Location Name" [DIRECTORY]

Purpose:
  Look up GPS coordinates for a named location using the Geocod.io API
  (forward geocoding) and write them to photo EXIF metadata. Optionally
  randomize coordinates within a radius for natural-looking distribution.

Options:
  -l, --location NAME        Location to geocode (required)
                             e.g. "Cape Lookout, NC" or "Longwood Gardens, PA"
  -s, --spread RADIUS        Randomize GPS within this radius of the center
                             (default: 0 = exact center for all files)
  -u, --unit UNIT            Spread unit: miles, km, yards, meters (default: miles)
  -r, --recursive            Include subfolders
  -t, --types EXT,EXT,...    File extensions to process (default: all image types)
  -f, --force                Overwrite existing GPS data (default: skip files with GPS)
  -n, --dry-run              Show what would be done without writing
  -h, --help                 Show this help

Environment:
  GEOCODIO_API_KEY           Geocod.io key (US and Canada; free at https://www.geocod.io/)
  PHOTOSHELL_DATA_DIR        Where the offline places are (geonames/; downloaded from the web
                             UI's Settings > Places). Used without a key, when Geocod.io finds
                             nothing, and first for a place in another country ("Zurich, Switzerland")
  PHOTOSHELL_PLACES          "offline": use only the offline places

Examples:
  ${SCRIPT_NAME} -l "Cape Lookout, NC" /photos/trip
  ${SCRIPT_NAME} -l "Longwood Gardens, PA" -s 0.25 -u miles /photos
  ${SCRIPT_NAME} -l "Tokyo Tower" -s 500 -u meters -r /photos
  ${SCRIPT_NAME} -l "Central Park, New York" -s 0.5 -u km --force /photos
  ${SCRIPT_NAME} -l "Big Sur, CA" -s 100 -u yards -t jpg,cr3 /photos
EOF
}

die() {
  echo "Error: $*" >&2
  exit 1
}

log() {
  echo "$*"
}

# ---------------------------------------------------------------------------
# Geocoding
# ---------------------------------------------------------------------------

geocode_location() {
  local result rc=0
  result="$(ps_geocode_forward "$1")" || rc=$?
  case "${rc}" in
    0) echo "${result}" ;;
    1) die "Location not found: $1" ;;
    3) die "No place names: set GEOCODIO_API_KEY (a free key at https://www.geocod.io/) or download the offline places (web UI: Settings > Places)" ;;
    *) die "Geocoding request failed. Check your API key and network connection." ;;
  esac
}

# ---------------------------------------------------------------------------
# Random spread calculation
# ---------------------------------------------------------------------------

# Convert spread radius to degrees (approximate)
# 1 degree latitude ≈ 111,320 meters
# 1 degree longitude ≈ 111,320 * cos(latitude) meters
radius_to_degrees() {
  local radius="$1"
  local unit="$2"

  # Convert everything to meters first
  local meters
  case "${unit}" in
    miles)   meters="$(awk "BEGIN { printf \"%.6f\", ${radius} * 1609.344 }")" ;;
    km)      meters="$(awk "BEGIN { printf \"%.6f\", ${radius} * 1000.0 }")" ;;
    yards)   meters="$(awk "BEGIN { printf \"%.6f\", ${radius} * 0.9144 }")" ;;
    meters)  meters="${radius}" ;;
    *)       die "Unknown unit: ${unit}. Use miles, km, yards, or meters." ;;
  esac

  # Convert meters to approximate degrees
  awk "BEGIN { printf \"%.8f\", ${meters} / 111320.0 }"
}

# Generate a random point within a circle of given radius (in degrees)
# Uses rejection sampling for uniform distribution within a circle
random_offset() {
  local radius_deg="$1"

  python3 -c "
import random, math
r = float('${radius_deg}')
# Random point in circle using sqrt for uniform distribution
angle = random.uniform(0, 2 * math.pi)
dist = r * math.sqrt(random.random())
dlat = dist * math.cos(angle)
dlng = dist * math.sin(angle)
print(f'{dlat:.8f} {dlng:.8f}')
"
}

# ---------------------------------------------------------------------------
# GPS writing
# ---------------------------------------------------------------------------

has_gps() {
  local file="$1"
  local coords
  # (a RAW's sidecar position counts: common.sh)
  coords="$(ps_gps_of "${file}")"
  [[ -n "${coords}" && "${coords%%,*}" != "0" ]]
}

write_gps() {
  local file="$1"
  local lat="$2"
  local lng="$3"

  # Determine N/S and E/W references
  local lat_ref="N"
  local lng_ref="E"
  local abs_lat abs_lng

  abs_lat="$(awk "BEGIN { v=${lat}; if(v<0) v=-v; printf \"%.8f\", v }")"
  abs_lng="$(awk "BEGIN { v=${lng}; if(v<0) v=-v; printf \"%.8f\", v }")"

  if awk "BEGIN { exit (${lat} < 0) ? 0 : 1 }"; then
    lat_ref="S"
  fi
  if awk "BEGIN { exit (${lng} < 0) ? 0 : 1 }"; then
    lng_ref="W"
  fi

  if [[ "${DRY_RUN}" -eq 1 ]]; then
    log "  [plan] Would set GPS: ${lat}, ${lng} (${lat_ref}, ${lng_ref})"
    # Try the EXIF write to stdout (nothing is saved): where it fails
    # (multi-segment EXIF), the real run writes XMP instead, so the plan says so too
    if exiftool -q -q -n -o - \
      "-GPSLatitude=${abs_lat}" "-GPSLongitude=${abs_lng}" \
      "-GPSLatitudeRef=${lat_ref}" "-GPSLongitudeRef=${lng_ref}" \
      "${file}" >/dev/null 2>&1; then
      ps_plan_args "${file}" "-GPSLatitude=${abs_lat}" "-GPSLongitude=${abs_lng}" \
        "-GPSLatitudeRef=${lat_ref}" "-GPSLongitudeRef=${lng_ref}"
    else
      log "  [plan] EXIF can't be written here: XMP GPS instead"
      ps_plan_args "${file}" "-XMP:GPSLatitude=${lat}" "-XMP:GPSLongitude=${lng}"
    fi
    return 0
  fi

  # EXIF, or XMP where EXIF can't be written (multi-segment EXIF): common.sh;
  # a protected RAW: its shadow, then its sidecar (Protect RAW originals)
  local rc=0 target
  target="$(ps_write_begin "${file}")" || return 1
  ps_write_gps "${target}" "${lat}" "${lng}" || rc=$?
  if [[ "${rc}" -eq 3 ]]; then
    log "  NOTE  ${file##*/}: GPS in XMP; the file's EXIF still holds an older position"
  fi
  if [[ "${rc}" -eq 1 || "${rc}" -eq 3 ]]; then
    ps_write_abort "${file}" "${target}"
    return 1
  fi
  ps_write_commit "${file}" "${target}" gps
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

while [[ $# -gt 0 ]]; do
  case "$1" in
    -l|--location)
      [[ $# -lt 2 ]] && die "$1 requires a location name"
      LOCATION="$2"
      shift 2
      ;;
    -s|--spread)
      [[ $# -lt 2 ]] && die "$1 requires a radius value"
      SPREAD_RADIUS="$2"
      shift 2
      ;;
    -u|--unit)
      [[ $# -lt 2 ]] && die "$1 requires a unit (miles, km, yards, meters)"
      SPREAD_UNIT="$2"
      shift 2
      ;;
    -f|--force)
      FORCE=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      if ps_take_common_flag "recursive types dry_run files_from" "$@"; then
        shift "${PS_SHIFT}"
      else
        die "Unknown option: $1"
      fi
      ;;
    *)
      if [[ "${INPUT_DIR}" != "." ]]; then
        die "Only one DIRECTORY argument is supported"
      fi
      INPUT_DIR="$1"
      shift
      ;;
  esac
done

# Common options (scripts/lib/common.sh)
RECURSIVE="${PS_RECURSIVE}"
DRY_RUN="${PS_DRY_RUN}"
[[ -n "${PS_TYPES}" ]] && FILE_TYPES="${PS_TYPES}"

# Validate
if [[ -z "${LOCATION}" ]]; then
  die "Location is required. Use -l \"Location Name\""
fi

if [[ ! -d "${INPUT_DIR}" ]]; then
  die "Directory not found: ${INPUT_DIR}"
fi

command -v exiftool >/dev/null 2>&1 || die "exiftool is required"
command -v curl >/dev/null 2>&1 || die "curl is required"
command -v python3 >/dev/null 2>&1 || die "python3 is required"

# Geocode the location
log "Geocoding: ${LOCATION}"
geo_result="$(geocode_location "${LOCATION}")" || exit 1
{ read -r CENTER_LAT CENTER_LNG ACCURACY; IFS= read -r PLACE_FOUND || true; } <<< "${geo_result}"
[[ -n "${PLACE_FOUND:-}" ]] && log "Set GPS: ${PLACE_FOUND}"
log "Coordinates: ${CENTER_LAT}, ${CENTER_LNG} (accuracy: ${ACCURACY})"

if [[ "${SPREAD_RADIUS}" != "0" ]]; then
  RADIUS_DEG="$(radius_to_degrees "${SPREAD_RADIUS}" "${SPREAD_UNIT}")"
  log "Spread: ${SPREAD_RADIUS} ${SPREAD_UNIT} (~${RADIUS_DEG} degrees)"
else
  RADIUS_DEG="0"
  log "Spread: none (all files get exact center coordinates)"
fi

if [[ "${DRY_RUN}" -eq 1 ]]; then
  log "Mode: dry run"
fi

if [[ "${FORCE}" -eq 1 ]]; then
  log "Force: overwriting existing GPS data"
else
  log "Skip: files with existing GPS data"
fi

log ""

# Discover files
tmpfile="$(mktemp)"
trap 'rm -f "${tmpfile}"' EXIT
ps_discover_files "${tmpfile}" "${INPUT_DIR}" "${FILE_TYPES:-${DEFAULT_TYPES}}" "${RECURSIVE}" "${PS_FILES_FROM}"
# Protect RAW originals: refused camera files stop the step before its first write
ps_refuse_gate_file "${tmpfile}" "${DRY_RUN}" || exit $?
total="${PS_FOUND}"
log "Files found: ${total}"

if [[ "${total}" -eq 0 ]]; then
  log "No matching files found."
  ps_exit_status
fi

# Process files
tagged=0
skipped=0
failed=0

idx=0
while IFS= read -r file; do
  [[ -z "${file}" ]] && continue
  idx=$((idx + 1))
  ps_progress "${idx}" "${total}" "${file}"
  fname="$(basename "${file}")"

  # Check existing GPS
  if [[ "${FORCE}" -eq 0 ]] && has_gps "${file}"; then
    skipped=$((skipped + 1))
    log "  SKIP  ${fname} (has GPS)"
    continue
  fi

  # Calculate coordinates (with optional spread)
  if [[ "${RADIUS_DEG}" != "0" ]]; then
    read -r DLAT DLNG <<< "$(random_offset "${RADIUS_DEG}")"
    FILE_LAT="$(awk "BEGIN { printf \"%.8f\", ${CENTER_LAT} + ${DLAT} }")"
    FILE_LNG="$(awk "BEGIN { printf \"%.8f\", ${CENTER_LNG} + ${DLNG} }")"
  else
    FILE_LAT="${CENTER_LAT}"
    FILE_LNG="${CENTER_LNG}"
  fi

  # Write GPS
  if write_gps "${file}" "${FILE_LAT}" "${FILE_LNG}"; then
    tagged=$((tagged + 1))
    log "  TAG   ${fname} -> ${FILE_LAT}, ${FILE_LNG}"
  else
    failed=$((failed + 1))
    log "  FAIL  ${fname}"
  fi
done < "${tmpfile}"

log ""
log "Done: ${tagged} tagged, ${skipped} skipped, ${failed} failed"
PS_FAILED=$((PS_FAILED + failed))
ps_exit_status
