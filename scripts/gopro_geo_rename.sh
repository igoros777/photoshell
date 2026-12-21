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

v='v1.7'
apibase="https://api.geocod.io/${v}"
api_key="${GEOCODIO_API_KEY:-Get your API key from https://www.geocod.io}"
OVERRIDE_LOCATION=""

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
      echo "Usage: ${0} [--location \"City, State\"]"
      echo ""
      echo "Options:"
      echo "  --location <name>  Fallback location for clips without GPS"
      echo "                     (used instead of \"mystery_town\")"
      exit 0
      ;;
    *)
      echo "Error: unknown argument '${1}'" >&2
      exit 1
      ;;
  esac
done

sanitize_location() {
  echo "${1}" | sed -e 's/\(.*\)/\L\1/' -e 's/[^A-Za-z0-9._-]/_/g' -e 's/__/_/g' -e 's/^_//' -e 's/_$//'
}

# Print the sanitized address for "lat,lon" (empty if the API has none).
# Returns 2 when the request itself failed (network, TLS, HTTP error).
geo_lookup() {
  local response
  if ! response="$(curl -sS --fail --max-time 15 \
      "${apibase}/reverse?q=${1}&api_key=${api_key}&limit=1")"; then
    return 2
  fi
  printf '%s' "${response}" | jq -r '.results[0].formatted_address // empty' 2>/dev/null | \
    sed -e 's/\(.*\)/\L\1/' -e 's/[^A-Za-z0-9._-]/_/g' -e 's/__/_/g'
}

FAILED=0

convert_function() {
  echo "Renaming ${1}"
  orig_name="$(basename "${1}")"

  coordinates="$(exiftool -q -m -n -p '$GPSLatitude,$GPSLongitude' "${1}" 2>/dev/null)"

  # If GPS is missing, use the override location directly
  if [ -z "${coordinates}" ] || [ "${coordinates}" = "," ]; then
    if [ -n "${OVERRIDE_LOCATION}" ]; then
      location="$(sanitize_location "${OVERRIDE_LOCATION}")"
    else
      location="mystery_town"
    fi
  else
    if [[ -z "${GEOCODIO_API_KEY:-}" || "${api_key}" == *"geocod.io"* ]]; then
      # No API key: same fallback as clips without GPS
      location=""
    elif ! location="$(geo_lookup "${coordinates}")"; then
      echo "FAIL ${orig_name}: geocoding failed (network or API error); not renamed"
      FAILED=$((FAILED + 1))
      return
    fi

    if [ -z "${location}" ] && [ -n "${GEOCODIO_API_KEY:-}" ]
    then
      # Retry with one less decimal of precision
      lat="$(echo "${coordinates}" | awk -F, '{print $1}' | sed 's/[0-9]$//')"
      lon="$(echo "${coordinates}" | awk -F, '{print $2}' | sed 's/[0-9]$//')"
      if ! location="$(geo_lookup "${lat},${lon}")"; then
        echo "FAIL ${orig_name}: geocoding failed (network or API error); not renamed"
        FAILED=$((FAILED + 1))
        return
      fi
    fi

    if [ -z "${location}" ]
    then
      if [ -n "${OVERRIDE_LOCATION}" ]; then
        location="$(sanitize_location "${OVERRIDE_LOCATION}")"
      else
        location="mystery_town"
      fi
    fi
  fi

  dt="$(exiftool -duration "${1}" | grep -oE "([0-9]{1,}:){1,}?([0-9]{1,}){1,}([0-9]{1,}\.[0-9]{1,})?")"
  if [ $(echo ${dt} | grep -c :) -eq 0 ]; then dt="00:00:${dt}"; fi

  duration="$(date -d "1970-01-01 ${dt}Z" +%s)s"
  if [ -z "${duration}" ]; then duration=0s; fi

  exiftool '-filename<${CreateDate}.%le' -d "%Y%m%d-%H%M%%-03.c-${location}-${duration}-${orig_name}" "${1}" 2>/dev/null
}
export -f convert_function

# Use process substitution instead of pipe to avoid subshell variable scoping issues
while IFS= read -r -d '' i; do convert_function "${i}"; done < <(find . -mindepth 1 -maxdepth 1 -type f -iname "*.mp4" -print0)

if [ "${FAILED}" -gt 0 ]; then
  echo "Done with ${FAILED} clip(s) not renamed (geocoding failed)."
  exit 3
fi
