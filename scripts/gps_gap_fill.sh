#!/usr/bin/env bash
#
#                                      |
#                                  ___/"\___
#                          __________/ o \__________
#                            (I) (G) \___/ (O) (R)
#                                Igor Oseledko
#                               igor@igoros.com
#                                  2026-02-06
# ----------------------------------------------------------------------------
# Fill missing GPS coordinates using nearest-in-time donor photos.
#
# Workflow:
# 1) Scan the current directory (non-recursive) for supported photo formats.
# 2) Read EXIF metadata with exiftool:
#    - DateTimeOriginal (fallback: CreateDate)
#    - GPSLatitude / GPSLongitude
# 3) Build a donor list from files that have both timestamp and GPS, sorted by
#    capture time.
# 4) For each file missing GPS:
#    - Skip if it has no timestamp.
#    - Find the donor with the smallest absolute time difference.
#    - Apply donor coordinates only if the gap is within MAX_GAP (default 2h).
# 5) Write GPS tags with exiftool (-overwrite_original) or print planned
#    actions in --dry-run mode.
# ----------------------------------------------------------------------------
# Change Log:
# ****************************************************************************
# 2026-02-06	igor@igoros.com	Wrote this script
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

# ----------------------------------------------------------------------------
# CONFIGURATION
# ----------------------------------------------------------------------------
configure() {
  MAX_GAP=7200  # seconds (2 hours)
  local dir=""
  while [[ $# -gt 0 ]]; do
    case "$1" in
      -h|--help)
        echo "Usage: $(basename "$0") [-n|--dry-run] [--files-from LIST] [FOLDER]"
        echo "Copy GPS from the nearest-in-time photo (within 2 hours) to photos without GPS."
        echo "With --files-from, only the listed photos are tagged; GPS can still come"
        echo "from any photo in the folder."
        exit 0
        ;;
      -*)
        if ps_take_common_flag "dry_run files_from" "$@"; then
          shift "${PS_SHIFT}"
        else
          ps_die "Unknown option: $1"
        fi
        ;;
      *)
        [[ -z "${dir}" ]] || ps_die "Only one folder argument is supported"
        dir="$1"
        shift
        ;;
    esac
  done
  DRY_RUN="${PS_DRY_RUN}"
  # A relative list path means relative to where the command was run
  [[ -n "${PS_FILES_FROM}" ]] && PS_FILES_FROM="$(ps_abspath "${PS_FILES_FROM}")"
  if [[ -n "${dir}" ]]; then
    cd -- "${dir}" 2>/dev/null || ps_die "Folder not found: ${dir}"
  fi

  PHOTO_EXTS=(
    jpg jpeg
    nef cr2 cr3 arw orf rw2 rwl srw raf dng pef
  )
}

# ----------------------------------------------------------------------------
# FUNCTIONS
# ----------------------------------------------------------------------------
find_photos() {
  local find_expr=()
  for ext in "${PHOTO_EXTS[@]}"; do
    [[ ${#find_expr[@]} -gt 0 ]] && find_expr+=("-o")
    find_expr+=("-iname" "*.${ext}")
  done

  mapfile -d '' -t ALL_FILES < <(
    find . -maxdepth 1 -type f \( "${find_expr[@]}" \) -print0 | LC_ALL=C sort -z
  )

  if [[ ${#ALL_FILES[@]} -eq 0 ]]; then
    echo "No photo files found in the current directory."
    exit 0
  fi
  echo "Found ${#ALL_FILES[@]} photo file(s)."
}

extract_metadata() {
  local data
  data="$(exiftool -T -n \
    -DateTimeOriginal -CreateDate \
    -GPSLatitude -GPSLongitude \
    "${ALL_FILES[@]}" 2>/dev/null)" || true

  declare -g -a FNAMES=() EPOCHS=() HAS_GPS=() LATS=() LONS=()
  local i=0

  while IFS=$'\t' read -r dto cdate lat lon; do
    FNAMES[i]="${ALL_FILES[i]}"

    # Pick best date: DateTimeOriginal, then CreateDate
    local raw_date="${dto}"
    if [[ "${raw_date}" == "-" || -z "${raw_date}" ]]; then
      raw_date="${cdate}"
    fi

    # Convert EXIF date to epoch
    if [[ "${raw_date}" != "-" && -n "${raw_date}" ]]; then
      # Normalize "2024:03:14 10:30:00" -> "2024-03-14 10:30:00"
      local normalized
      normalized="$(echo "${raw_date}" | sed 's/^\([0-9]\{4\}\):\([0-9]\{2\}\):\([0-9]\{2\}\)/\1-\2-\3/')"
      EPOCHS[i]="$(date -d "${normalized}" +%s 2>/dev/null || echo "")"
    else
      EPOCHS[i]=""
    fi

    # A RAW's sidecar position wins (common.sh): it has GPS, and can lend it
    if ps_is_raw "${FNAMES[i]}" && ps_sidecar_of "${FNAMES[i]}" >/dev/null; then
      local side_coords
      side_coords="$(ps_gps_of "${FNAMES[i]}")"
      if [[ -n "${side_coords}" ]]; then
        lat="${side_coords%%,*}"
        lon="${side_coords#*,}"
      fi
    fi

    # A position hidden in PhotoShell (Protect RAW originals) is no position: not lent, and filled
    if ps_hidden "${FNAMES[i]}" gps; then
      lat="-"
      lon="-"
    fi

    # Check GPS presence
    if [[ "${lat}" != "-" && "${lon}" != "-" && -n "${lat}" && -n "${lon}" ]]; then
      HAS_GPS[i]=1
      LATS[i]="${lat}"
      LONS[i]="${lon}"
    else
      HAS_GPS[i]=0
      LATS[i]=""
      LONS[i]=""
    fi

    ((i++)) || true
  done <<< "${data}"

  FILE_COUNT=${i}
}

print_report() {
  local gps_count=0 no_gps_count=0 no_date_count=0

  printf "\n%-40s  %-20s  %-6s  %s\n" "FILE" "DATE" "GPS?" "COORDINATES"
  printf "%-40s  %-20s  %-6s  %s\n" "$(printf '%0.s-' {1..40})" "$(printf '%0.s-' {1..20})" "------" "$(printf '%0.s-' {1..24})"

  for ((j=0; j<FILE_COUNT; j++)); do
    local display_date display_gps display_coords
    if [[ -n "${EPOCHS[j]}" ]]; then
      display_date="$(date -d "@${EPOCHS[j]}" '+%Y-%m-%d %H:%M:%S' 2>/dev/null)"
    else
      display_date="(no date)"
      ((no_date_count++)) || true
    fi

    if [[ "${HAS_GPS[j]}" -eq 1 ]]; then
      display_gps="YES"
      display_coords="${LATS[j]}, ${LONS[j]}"
      ((gps_count++)) || true
    else
      display_gps="NO"
      display_coords=""
      ((no_gps_count++)) || true
    fi

    printf "%-40s  %-20s  %-6s  %s\n" \
      "$(basename "${FNAMES[j]}")" "${display_date}" "${display_gps}" "${display_coords}"
  done

  printf "\nSummary: %d with GPS, %d without GPS, %d without date\n" \
    "${gps_count}" "${no_gps_count}" "${no_date_count}"
}

build_donor_list() {
  # Collect GPS files with valid epochs, sorted by time
  declare -g -a DONOR_EPOCHS=() DONOR_LATS=() DONOR_LONS=() DONOR_NAMES=()

  local sorted
  sorted="$(
    for ((j=0; j<FILE_COUNT; j++)); do
      if [[ "${HAS_GPS[j]}" -eq 1 && -n "${EPOCHS[j]}" ]]; then
        printf '%s\t%s\t%s\t%s\n' "${EPOCHS[j]}" "${LATS[j]}" "${LONS[j]}" "${FNAMES[j]}"
      fi
    done | sort -n -t$'\t' -k1
  )"

  if [[ -z "${sorted}" ]]; then
    echo -e "\nNo files with both GPS and date found. Nothing to donate."
    return 1
  fi

  local d=0
  while IFS=$'\t' read -r ep la lo fn; do
    DONOR_EPOCHS[d]="${ep}"
    DONOR_LATS[d]="${la}"
    DONOR_LONS[d]="${lo}"
    DONOR_NAMES[d]="${fn}"
    ((d++)) || true
  done <<< "${sorted}"

  DONOR_COUNT=${d}
  echo -e "\nGPS donors available: ${DONOR_COUNT}"
}

# --files-from: the absolute paths of the photos that may be tagged
declare -A LISTED=()
read_listed_files() {
  [[ -n "${PS_FILES_FROM}" ]] || return 0
  local list_out path types
  list_out="$(mktemp)"
  types="$(IFS=,; echo "${PHOTO_EXTS[*]}")"
  ps_discover_files "${list_out}" "." "${types}" 0 "${PS_FILES_FROM}"
  while IFS= read -r path; do
    LISTED["${path}"]=1
  done < "${list_out}"
  rm -f -- "${list_out}"
}

fill_missing_gps() {
  local tagged=0 skipped=0

  [[ ${DRY_RUN} -eq 1 ]] && echo -e "\n[DRY-RUN mode — no files will be modified]\n"
  [[ ${DRY_RUN} -eq 0 ]] && echo ""

  for ((j=0; j<FILE_COUNT; j++)); do
    ps_progress "$((j + 1))" "${FILE_COUNT}" "${FNAMES[j]}"
    # Skip files that already have GPS, and (with --files-from) unlisted ones
    [[ "${HAS_GPS[j]}" -eq 1 ]] && continue
    if [[ -n "${PS_FILES_FROM}" && -z "${LISTED["${PWD}/${FNAMES[j]#./}"]:-}" ]]; then
      continue
    fi
    # Leave out a protected camera file the run may not change (Protect RAW originals)
    if [[ -n "${GAP_LEFT_OUT[${FNAMES[j]}]:-}" ]]; then
      echo "SKIP $(basename "${FNAMES[j]}"): protected camera file, left out"
      ((skipped++)) || true
      continue
    fi
    # Skip files without a date (can't compare time)
    if [[ -z "${EPOCHS[j]}" ]]; then
      echo "SKIP $(basename "${FNAMES[j]}"): no date metadata, cannot match"
      ((skipped++)) || true
      continue
    fi

    local target_epoch="${EPOCHS[j]}"
    local best_diff=999999999
    local best_k=-1

    # Linear scan for nearest donor (donors are sorted by time)
    # Early termination: once time difference starts increasing, we've passed the nearest point
    for ((k=0; k<DONOR_COUNT; k++)); do
      local diff=$(( target_epoch - DONOR_EPOCHS[k] ))
      [[ ${diff} -lt 0 ]] && diff=$(( -diff ))
      if [[ ${diff} -lt ${best_diff} ]]; then
        best_diff=${diff}
        best_k=${k}
      elif [[ ${best_k} -ge 0 && ${DONOR_EPOCHS[k]} -gt ${target_epoch} ]]; then
        # Donors are sorted by time; once we pass the target and diff is increasing, stop
        break
      fi
    done

    if [[ ${best_k} -ge 0 && ${best_diff} -le ${MAX_GAP} ]]; then
      local donor_lat="${DONOR_LATS[best_k]}"
      local donor_lon="${DONOR_LONS[best_k]}"
      local donor_name
      donor_name="$(basename "${DONOR_NAMES[best_k]}")"

      # Format time gap
      local gap_min=$(( best_diff / 60 ))
      local gap_sec=$(( best_diff % 60 ))

      echo "TAG  $(basename "${FNAMES[j]}") <- ${donor_name} (${gap_min}m ${gap_sec}s apart) [${donor_lat}, ${donor_lon}]"

      # Determine ref tags from sign
      local lat_ref="N" lon_ref="E"
      if echo "${donor_lat}" | grep -q '^-'; then
        lat_ref="S"
      fi
      if echo "${donor_lon}" | grep -q '^-'; then
        lon_ref="W"
      fi
      if [[ ${DRY_RUN} -eq 1 ]]; then
        ps_plan_args "${PWD}/${FNAMES[j]#./}" "-GPSLatitude=${donor_lat#-}" "-GPSLongitude=${donor_lon#-}" \
          "-GPSLatitudeRef=${lat_ref}" "-GPSLongitudeRef=${lon_ref}"
      fi

      if [[ ${DRY_RUN} -eq 0 ]]; then
        # (a protected RAW: its shadow, then its sidecar: Protect RAW originals)
        local target
        if ! target="$(ps_write_begin "${FNAMES[j]}")"; then
          echo "FAIL $(basename "${FNAMES[j]}"): protected camera file"
          GAP_FAILED=$((GAP_FAILED + 1))
          continue
        fi
        if ! exiftool -overwrite_original -n \
          "-GPSLatitude=${donor_lat}" \
          "-GPSLongitude=${donor_lon}" \
          "-GPSLatitudeRef=${lat_ref}" \
          "-GPSLongitudeRef=${lon_ref}" \
          "${target}" >/dev/null 2>&1; then
          # Fallback for multi-segment EXIF: write GPS via XMP
          if ! exiftool -m -overwrite_original -n \
            "-XMP:GPSLatitude=${donor_lat}" \
            "-XMP:GPSLongitude=${donor_lon}" \
            "${target}" >/dev/null 2>&1; then
            echo "FAIL $(basename "${FNAMES[j]}"): GPS write failed"
            GAP_FAILED=$((GAP_FAILED + 1))
            ps_write_abort "${FNAMES[j]}" "${target}"
            continue
          fi
        fi
        if ! ps_write_commit "${FNAMES[j]}" "${target}" gps; then
          echo "FAIL $(basename "${FNAMES[j]}"): its sidecar couldn't be written"
          GAP_FAILED=$((GAP_FAILED + 1))
          continue
        fi
      fi

      ((tagged++)) || true
    else
      echo "SKIP $(basename "${FNAMES[j]}"): nearest GPS is ${best_diff}s away (exceeds ${MAX_GAP}s)"
      ((skipped++)) || true
    fi
  done

  echo -e "\nDone: ${tagged} file(s) tagged, ${skipped} file(s) skipped, ${GAP_FAILED} failed."
  if [[ ${DRY_RUN} -eq 1 ]]; then
    echo "(Dry run — re-run without --dry-run to apply changes)"
  fi
}

# ----------------------------------------------------------------------------
# RUNTIME
# \(^_^)/                                      __|__
#                                     __|__ *---o0o---*
#                            __|__ *---o0o---*
#                         *---o0o---*
# ----------------------------------------------------------------------------
configure "$@"
find_photos
extract_metadata
# Protect RAW originals: a refused camera file without a position (one this step would write) stops it
# before its first write; with "leave them out" (or a dry run) it is simply not filled
_gap_targets=()
for ((_i = 0; _i < FILE_COUNT; _i++)); do
  [[ "${HAS_GPS[_i]}" -eq 0 ]] && _gap_targets+=("${FNAMES[_i]}")
done
_gap_kept=("${_gap_targets[@]+"${_gap_targets[@]}"}")
ps_refuse_gate _gap_kept "${DRY_RUN}" || exit $?
declare -A GAP_LEFT_OUT=()
if [[ "${#_gap_kept[@]}" -lt "${#_gap_targets[@]}" ]]; then
  declare -A _gap_keep=()
  for _f in "${_gap_kept[@]+"${_gap_kept[@]}"}"; do _gap_keep["${_f}"]=1; done
  for _f in "${_gap_targets[@]}"; do
    [[ -n "${_gap_keep[${_f}]:-}" ]] || GAP_LEFT_OUT["${_f}"]=1
  done
fi
print_report
read_listed_files
build_donor_list || ps_exit_status
GAP_FAILED="${PS_FAILED}"   # listed files that were missing
fill_missing_gps
if [[ ${GAP_FAILED} -gt 0 ]]; then
  exit 3
fi
exit 0
