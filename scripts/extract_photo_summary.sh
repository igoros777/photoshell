#!/usr/bin/env bash
#                                      |
#                                  ___/"\___
#                          __________/ o \__________
#                            (I) (G) \___/ (O) (R)
#                                   Igor Os
#                              igor@igoros.com
#                                 2026-02-04
# ----------------------------------------------------------------------------
# Extract photo EXIF metadata, rewrite it consicely, and save as a comment
# ----------------------------------------------------------------------------
# Change Log:
# ****************************************************************************
# 2026-02-04	igor@igoros.com	Wrote this script
# 2026-02-05	igor@igoros.com	Added geocoding functionality
# 2026-02-06	igor@igoros.com	Added comment writing functionality
# ****************************************************************************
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
SUMMARY_TYPES="jpg,jpeg"
declare -a TARGETS=()

usage() {
  cat <<EOF
Usage: ${0##*/} [options] [FOLDER | FILE...]

Write a one-line technical summary (camera, lens, exposure, time of day,
location) to EXIF ImageDescription and UserComment. Default: the JPEGs in
the current folder.

Options:
  --location NAME     Location to use for photos without GPS (or no API key)
  -r, --recursive     Include subfolders
  -t, --types LIST    File types (default: ${SUMMARY_TYPES})
  -n, --dry-run       Print the summaries without writing them
  --files-from LIST   Process the files named in LIST (one per line)
  -h, --help          Show this help

Exit status: 0 ok, 1 usage error, 3 some files failed.
EOF
}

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
      usage
      exit 0
      ;;
    -*)
      if ps_take_common_flag "recursive types dry_run files_from" "$@"; then
        shift "${PS_SHIFT}"
      else
        echo "Error: unknown option ${1}" >&2
        exit 1
      fi
      ;;
    *)
      TARGETS+=("${1}")
      shift
      ;;
  esac
done
[[ -n "${PS_TYPES}" ]] && SUMMARY_TYPES="${PS_TYPES}"

# ----------------------------------------------------------------------------
# FUNCTIONS
# ----------------------------------------------------------------------------

# Reverse-geocode the photo's GPS position into "location" (shared, cached).
# No GPS, no API key, no address or a failed request: the --location
# override, else "Unknown Location" (it never invents a place).
convert_function() {
  local fallback="${OVERRIDE_LOCATION:-Unknown Location}" rc=0
  coordinates="$(exiftool -q -m -n -p '$GPSLatitude,$GPSLongitude' "${input_file}" 2>/dev/null)"
  if [ -z "${coordinates}" ] || [ "${coordinates}" = "," ]; then
    location="${fallback}"
    return
  fi
  location="$(ps_geocode_reverse "${coordinates%%,*}" "${coordinates#*,}")" || rc=$?
  if [ "${rc}" -ne 0 ] || [ -z "${location}" ]; then
    location="${fallback}"
  fi
}
export -f convert_function

extract_metadata() {
  local file="${input_file}"
  local make model lens iso aperture shutter focal wb meter flash exp_comp
  local width height resolution file_size color_space orientation dt
  local location_out
  local dt_human

  human_time() {
    local raw="${1}"
    local normalized date_str dow hour phrase time_of_day timing

    if [ -z "${raw}" ] || [ "${raw}" = "N/A" ]; then
      echo "N/A"
      return
    fi

    normalized="${raw}"
    if echo "${normalized}" | grep -qE '^[0-9]{4}:[0-9]{2}:[0-9]{2}'; then
      normalized="$(echo "${normalized}" | sed 's/^\([0-9]\{4\}\):\([0-9]\{2\}\):\([0-9]\{2\}\)/\1-\2-\3/')"
    fi

    # Interpret and print in UTC: the camera's wall-clock time, unshifted by
    # the host's time zone (and immune to its DST gaps).
    date_str="$(TZ=UTC date -d "${normalized}" '+%b %e, %Y' 2>/dev/null | sed 's/  / /g')"
    dow="$(TZ=UTC date -d "${normalized}" '+%a' 2>/dev/null)"
    hour="$(TZ=UTC date -d "${normalized}" '+%H' 2>/dev/null)"

    if [ -z "${date_str}" ] || [ -z "${dow}" ] || [ -z "${hour}" ]; then
      echo "${raw}"
      return
    fi

    case "${hour}" in
      00|01|02|03|04) timing="late"; time_of_day="night" ;;
      05|06|07)       timing="early"; time_of_day="morning" ;;
      08|09|10)       timing=""; time_of_day="morning" ;;
      11|12)          timing="late"; time_of_day="morning" ;;
      13|14|15)       timing="early"; time_of_day="afternoon" ;;
      16|17)          timing="late"; time_of_day="afternoon" ;;
      18|19)          timing="early"; time_of_day="evening" ;;
      20|21)          timing="late"; time_of_day="evening" ;;
      22|23)          timing=""; time_of_day="night" ;;
      *)              timing=""; time_of_day="day" ;;
    esac

    if [ -n "${timing}" ]; then
      phrase="${timing} ${dow} ${time_of_day}"
    else
      phrase="${dow} ${time_of_day}"
    fi

    echo "${date_str}, ${phrase}"
  }

  # Batch exiftool: read all needed tags in one call to avoid repeated process spawns
  local _exif_data
  # Formatted values (1/210, 49.4 mm, Auto); numeric only for GPS ("#").
  _exif_data="$(exiftool -T \
    -Make -Model \
    -LensModel -Lens -LensID \
    -ISO \
    -FNumber -ApertureValue \
    -ExposureTime -ShutterSpeed \
    -FocalLength -FocalLengthIn35mmFormat \
    -WhiteBalance -WhiteBalanceMode \
    -MeteringMode -Flash -ExposureCompensation \
    -ImageWidth -ImageHeight -ImageSize -FileSize \
    -ColorSpace -ProfileDescription -ICCProfileName \
    -Orientation \
    -DateTimeOriginal -CreateDate -FileModifyDate -OffsetTimeOriginal \
    -GPSLatitude# -GPSLongitude# -GPSAltitude# \
    "${file}" 2>/dev/null)" || true

  local _t_make _t_model \
    _t_lensmodel _t_lens _t_lensid \
    _t_iso \
    _t_fnumber _t_apertureval \
    _t_exptime _t_shutterspd \
    _t_focal _t_focal35 \
    _t_wb _t_wbmode \
    _t_meter _t_flash _t_expcomp \
    _t_width _t_height _t_imgsize _t_filesize \
    _t_colorspace _t_profiledesc _t_iccname \
    _t_orientation \
    _t_dto _t_createdate _t_filemoddate _t_offsettime \
    _t_gpslat _t_gpslon _t_gpsalt

  IFS=$'\t' read -r \
    _t_make _t_model \
    _t_lensmodel _t_lens _t_lensid \
    _t_iso \
    _t_fnumber _t_apertureval \
    _t_exptime _t_shutterspd \
    _t_focal _t_focal35 \
    _t_wb _t_wbmode \
    _t_meter _t_flash _t_expcomp \
    _t_width _t_height _t_imgsize _t_filesize \
    _t_colorspace _t_profiledesc _t_iccname \
    _t_orientation \
    _t_dto _t_createdate _t_filemoddate _t_offsettime \
    _t_gpslat _t_gpslon _t_gpsalt \
    <<< "${_exif_data}"

  # Helper: convert exiftool "-" (missing) to empty string
  _clean() { [[ "$1" == "-" ]] && echo "" || echo "$1"; }

  make="$(_clean "${_t_make}")"
  [ -z "${make}" ] && make="N/A"

  model="$(_clean "${_t_model}")"
  [ -z "${model}" ] && model="N/A"

  lens="$(_clean "${_t_lensmodel}")"
  [ -z "${lens}" ] && lens="$(_clean "${_t_lens}")"
  [ -z "${lens}" ] && lens="$(_clean "${_t_lensid}")"
  [ -z "${lens}" ] && lens="N/A"

  iso="$(_clean "${_t_iso}")"
  [ -z "${iso}" ] && iso="N/A"

  aperture="$(_clean "${_t_fnumber}")"
  [ -z "${aperture}" ] && aperture="$(_clean "${_t_apertureval}")"
  if [ -n "${aperture}" ]; then
    case "${aperture}" in
      f/*) : ;;
      *) aperture="f/${aperture}" ;;
    esac
  else
    aperture="N/A"
  fi

  shutter="$(_clean "${_t_exptime}")"
  [ -z "${shutter}" ] && shutter="$(_clean "${_t_shutterspd}")"
  [ -z "${shutter}" ] && shutter="N/A"

  focal="$(_clean "${_t_focal}")"
  [ -z "${focal}" ] && focal="$(_clean "${_t_focal35}")"
  [ -z "${focal}" ] && focal="N/A"

  wb="$(_clean "${_t_wb}")"
  [ -z "${wb}" ] && wb="$(_clean "${_t_wbmode}")"
  [ -z "${wb}" ] && wb="N/A"

  meter="$(_clean "${_t_meter}")"
  [ -z "${meter}" ] && meter="N/A"

  flash="$(_clean "${_t_flash}")"
  [ -z "${flash}" ] && flash="N/A"

  exp_comp="$(_clean "${_t_expcomp}")"
  if [ -n "${exp_comp}" ]; then
    case "${exp_comp}" in
      *EV*) : ;;
      *) exp_comp="${exp_comp} EV" ;;
    esac
  else
    exp_comp="N/A"
  fi

  width="$(_clean "${_t_width}")"
  height="$(_clean "${_t_height}")"
  if [ -n "${width}" ] && [ -n "${height}" ]; then
    resolution="${width}x${height}"
  else
    resolution="$(_clean "${_t_imgsize}")"
  fi
  [ -z "${resolution}" ] && resolution="N/A"

  file_size="$(_clean "${_t_filesize}")"
  [ -z "${file_size}" ] && file_size="N/A"

  color_space="$(_clean "${_t_colorspace}")"
  [ -z "${color_space}" ] && color_space="$(_clean "${_t_profiledesc}")"
  [ -z "${color_space}" ] && color_space="$(_clean "${_t_iccname}")"
  [ -z "${color_space}" ] && color_space="N/A"

  orientation="$(_clean "${_t_orientation}")"
  [ -z "${orientation}" ] && orientation="N/A"

  dt="$(_clean "${_t_dto}")"
  [ -z "${dt}" ] && dt="$(_clean "${_t_createdate}")"
  [ -z "${dt}" ] && dt="$(_clean "${_t_filemoddate}")"
  # Keep the local time as shot: drop any zone suffix (FileModifyDate has
  # one) instead of letting date(1) convert it to the host's zone.
  dt="$(printf '%s' "${dt}" | sed -E 's/([+-][0-9]{2}:?[0-9]{2}|Z)$//')"
  [ -z "${dt}" ] && dt="N/A"
  dt_human="$(human_time "${dt}")"

  convert_function 
  location_out="${location:-Unknown Location}"

  photo_summary="$(printf '%s | %s | ISO: %s | %s | %s | %s | WB: %s | Metering: %s | Flash: %s | ExpComp: %s | %s | %s | %s' \
    "${model}" "${lens}" "${iso}" "${aperture}" "${shutter}" "${focal}" "${wb}" "${meter}" "${flash}" "${exp_comp}" "${resolution}" "${dt_human}" "${location_out}")"
  echo "${photo_summary}"
}
export -f extract_metadata

write_comment() {
  local file="${input_file}"
  local comment="${photo_summary}"
  if [ -z "${comment}" ]; then
    echo "Error: no summary to write" >&2
    return 1
  fi
  # Write the technical summary to EXIF fields only.
  # IPTC:Caption-Abstract is reserved for the AI-generated description
  # (written by annotate_photos_with_ollama.sh).
  if exiftool -overwrite_original \
    -EXIF:ImageDescription="${comment}" \
    -EXIF:UserComment="${comment}" \
    "${file}" >/dev/null 2>&1; then
    echo "Summary written to ${file}"
  else
    # Fallback: some JPEGs (e.g. Nikon Z exports) have multi-segment EXIF
    # with external pointers that exiftool cannot modify.  Write via XMP.
    echo "NOTE: EXIF write failed (multi-segment EXIF?), falling back to XMP: ${file}" >&2
    if exiftool -m -overwrite_original \
      -XMP:Description="${comment}" \
      -XMP:UserComment="${comment}" \
      "${file}" >/dev/null 2>&1; then
      echo "Summary written to ${file} (XMP only)"
    else
      echo "Error: failed to write summary to ${file}" >&2
      return 1
    fi
  fi
}
export -f write_comment

# ----------------------------------------------------------------------------
# RUNTIME
# \(^_^)/                                      __|__
#                                     __|__ *---o0o---*
#                            __|__ *---o0o---*
#                         *---o0o---*
# ----------------------------------------------------------------------------
list_file="$(mktemp)"
trap 'rm -f "${list_file}"' EXIT
if [[ -n "${PS_FILES_FROM}" ]]; then
  ps_discover_files "${list_file}" "." "${SUMMARY_TYPES}" 0 "${PS_FILES_FROM}"
elif [[ "${#TARGETS[@]}" -eq 0 ]]; then
  ps_discover_files "${list_file}" "." "${SUMMARY_TYPES}" "${PS_RECURSIVE}"
else
  part_file="$(mktemp)"
  for target in "${TARGETS[@]}"; do
    if [[ -d "${target}" ]]; then
      ps_discover_files "${part_file}" "${target}" "${SUMMARY_TYPES}" "${PS_RECURSIVE}"
      cat "${part_file}" >> "${list_file}"
    elif [[ -f "${target}" ]]; then
      printf '%s\n' "${target}" >> "${list_file}"
    else
      ps_warn "not found: ${target}"
      ps_fail
    fi
  done
  rm -f "${part_file}"
fi

mapfile -t FILES < "${list_file}"
# Protect RAW originals: the summary lives in EXIF fields (ImageDescription, UserComment) a RAW's sidecar
# can't hold, and a protected camera file is never changed: skipped, with a line
_kept=()
for _f in "${FILES[@]+"${FILES[@]}"}"; do
  if [[ "$(ps_write_kind "${_f}")" != "file" ]]; then
    echo "SKIP ${_f##*/}: the summary lives in EXIF fields a sidecar can't hold (Protect RAW originals)"
    continue
  fi
  _kept+=("${_f}")
done
FILES=("${_kept[@]+"${_kept[@]}"}")
total="${#FILES[@]}"
if [[ "${total}" -eq 0 ]]; then
  echo "No photos to summarise."
  ps_exit_status
fi

idx=0
for input_file in "${FILES[@]}"; do
  idx=$((idx + 1))
  ps_progress "${idx}" "${total}" "${input_file}"
  photo_summary="$(extract_metadata)"
  if [[ "${PS_DRY_RUN}" -eq 1 ]]; then
    echo "PLAN ${input_file##*/}: ${photo_summary}"
    ps_plan "${input_file}" EXIF:ImageDescription "${photo_summary}"
    ps_plan "${input_file}" EXIF:UserComment "${photo_summary}"
    ps_ok
  elif echo "${photo_summary}" && write_comment; then
    ps_ok
  else
    ps_fail
  fi
done
ps_exit_status
