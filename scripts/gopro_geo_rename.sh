#!/usr/bin/env bash
#                                      |
#                                  ___/"\___
#                          __________/ o \__________
#                            (I) (G) \___/ (O) (R)
#                                   Igor Os
#                              igor@igoros.com
#                                 2023-09-04
# ----------------------------------------------------------------------------
# Rename GoPro MP4 clips in the current folder using EXIF/GPS metadata.
# Why this exists:
# GoPro default names (for example GH010135.MP4) are not descriptive and make
# archive/search workflows difficult after offloading many clips.
# This script builds filename context directly from metadata:
# - capture datetime
# - reverse-geocoded address from GPS
# - clip duration in seconds
# - original filename (preserved at the end)
# Requirements: exiftool, curl, jq, geocod.io API key
# ----------------------------------------------------------------------------
# Change Log:
# ****************************************************************************
# 2023-09-04	igor@igoros.com	Wrote this script
# ****************************************************************************
#
# Example:
# 20220706-1128-000-190_s_park_st_lake_city_co_81235-31s-GH010135.MP4.mp4

# Load scripts/lib/common.sh from next to this script, following symlinks
# (portable: macOS has no readlink -f).
_ps_self="${BASH_SOURCE[0]}"
while [[ -L "${_ps_self}" ]]; do
  _ps_target="$(readlink "${_ps_self}")"
  [[ "${_ps_target}" == /* ]] || _ps_target="$(dirname "${_ps_self}")/${_ps_target}"
  _ps_self="${_ps_target}"
done
source "$(cd "$(dirname "${_ps_self}")" && pwd)/lib/common.sh"

OVERRIDE_LOCATION=""
TARGET_DIR=""

while [[ $# -gt 0 ]]; do
  case "${1}" in
    --location)
      if [[ $# -lt 2 ]]; then
        echo "Error: --location requires a value" >&2
        exit 1
      fi
      OVERRIDE_LOCATION="${2}"
      shift 2
      ;;
    -h|--help)
      echo "Usage: ${0##*/} [-n|--dry-run] [--location \"City, State\"] [FOLDER]"
      echo ""
      echo "Renames the GoPro .mp4 clips in FOLDER (default: the current folder)."
      echo ""
      echo "Options:"
      echo "  -n, --dry-run      Show the new names without renaming"
      echo "  --location <name>  Fallback location for clips without GPS"
      echo "                     (used instead of \"mystery_town\")"
      echo ""
      echo "Exit status: 0 ok, 1 usage error, 3 some clips could not be geocoded."
      exit 0
      ;;
    -*)
      if ps_take_common_flag "dry_run files_from" "$@"; then
        shift "${PS_SHIFT}"
      else
        echo "Error: unknown argument '${1}'" >&2
        exit 1
      fi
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

sanitize_location() {
  echo "${1}" | sed -e 's/\(.*\)/\L\1/' -e 's/[^A-Za-z0-9._-]/_/g' -e 's/__/_/g' -e 's/^_//' -e 's/_$//'
}

FAILED=0

convert_function() {
  echo "Renaming ${1}"
  orig_name="$(basename "${1}")"

  coordinates="$(exiftool -q -m -n -p '$GPSLatitude,$GPSLongitude' "${1}" 2>/dev/null)"

  # No GPS, no API key or no address: the --location override, else
  # mystery_town. A failed request leaves the clip alone.
  local fallback="mystery_town" address rc=0
  [ -n "${OVERRIDE_LOCATION}" ] && fallback="$(sanitize_location "${OVERRIDE_LOCATION}")"
  location="${fallback}"
  if [ -n "${coordinates}" ] && [ "${coordinates}" != "," ]; then
    address="$(ps_geocode_reverse "${coordinates%%,*}" "${coordinates#*,}")" || rc=$?
    if [ "${rc}" -eq 2 ]; then
      echo "FAIL ${orig_name}: geocoding failed (network or API error); not renamed"
      FAILED=$((FAILED + 1))
      return
    fi
    if [ "${rc}" -eq 0 ] && [ -n "${address}" ]; then
      location="$(sanitize_location "${address}")"
    fi
  fi

  dt="$(exiftool -duration "${1}" | grep -oE "([0-9]{1,}:){1,}?([0-9]{1,}){1,}([0-9]{1,}\.[0-9]{1,})?")"
  if [ "$(echo "${dt}" | grep -c :)" -eq 0 ]; then dt="00:00:${dt}"; fi

  duration="$(date -d "1970-01-01 ${dt}Z" +%s)s"
  if [ -z "${duration}" ]; then duration=0s; fi

  # -testname prints the new name without renaming (dry run). For the UI,
  # a real rename runs verbose so the final name (with any copy number)
  # can be reported as a @@rename line; the command line sees what it did.
  local name_tag="-filename" out line
  local -a verbose=()
  [ "${PS_DRY_RUN}" -eq 1 ] && name_tag="-testname"
  if [ "${PS_DRY_RUN}" -ne 1 ] && [ "${PHOTOSHELL_PROGRESS:-}" = "1" ]; then
    verbose=(-v)
  fi
  out="$(exiftool "${verbose[@]}" "${name_tag}"'<${CreateDate}.%le' \
    -d "%Y%m%d-%H%M%%-03.c-${location}-${duration}-${orig_name}" "${1}" 2>/dev/null)" || true
  while IFS= read -r line; do
    if [[ "${line}" =~ ^\'(.*)\'\ --\>\ \'(.*)\'$ ]]; then
      ps_renamed "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}"
      if [ "${#verbose[@]}" -gt 0 ]; then
        printf '%s\n' "${line}"
        continue
      fi
    fi
    [ "${#verbose[@]}" -gt 0 ] || printf '%s\n' "${line}"
  done <<< "${out}"
}
export -f convert_function

[ "${PS_DRY_RUN}" -eq 1 ] && echo "Dry run: showing new names, nothing is renamed"
if [[ -n "${PS_FILES_FROM}" ]]; then
  # Only the listed clips, which must be in this folder
  CLIPS=()
  list_out="$(mktemp)"
  ps_discover_files "${list_out}" "." "mp4" 0 "${PS_FILES_FROM}"
  while IFS= read -r path; do
    if [[ "$(dirname -- "${path}")" -ef "${PWD}" ]]; then
      CLIPS+=("./${path##*/}")
    else
      ps_warn "listed file is not in this folder: ${path}"
      ps_fail
    fi
  done < "${list_out}"
  rm -f -- "${list_out}"
  FAILED="${PS_FAILED}"
else
  mapfile -d '' -t CLIPS < <(find . -mindepth 1 -maxdepth 1 -type f -iname "*.mp4" -print0 | LC_ALL=C sort -z)
fi
idx=0
for clip in "${CLIPS[@]}"; do
  idx=$((idx + 1))
  ps_progress "${idx}" "${#CLIPS[@]}" "${clip}"
  convert_function "${clip}"
done

if [ "${FAILED}" -gt 0 ]; then
  echo "Done with ${FAILED} clip(s) not renamed (geocoding failed)."
  exit 3
fi
