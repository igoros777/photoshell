#!/usr/bin/env bash
#
#                                      |
#                                  ___/"\___
#                          __________/ o \__________
#                            (I) (G) \___/ (O) (R)
#                                   Igor Os
#                              igor@igoros.com
#                                 2026-03-27
# ----------------------------------------------------------------------------
# Batch-write copyright, creator, and contact metadata to IPTC/EXIF fields.
# ----------------------------------------------------------------------------
# Change Log:
# ****************************************************************************
# 2026-03-27	igor@igoros.com	Wrote this script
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
AUTHOR=""
COPYRIGHT=""
EMAIL=""
WEBSITE=""
CREDIT=""
SOURCE=""
FORCE=0
RECURSIVE=0
DRY_RUN=0
FILE_TYPES=""
DEFAULT_TYPES="jpg,jpeg,png,tif,tiff,heic,heif,webp,bmp,gif,dng,nef,cr2,cr3,arw,orf,rw2,srw,raf,pef,x3f"

usage() {
  cat <<EOF
Usage:
  ${SCRIPT_NAME} [options] [DIRECTORY]

Purpose:
  Batch-write copyright, creator, and contact metadata to photo files.
  By default, only fills fields that are currently empty. Use --force
  to overwrite existing values.

Options:
  -a, --author NAME        Photographer/creator name
                           (writes IPTC:By-line and EXIF:Artist)
  -c, --copyright TEXT     Copyright notice
                           (writes IPTC:CopyrightNotice and EXIF:Copyright)
                           Use %Y for current year: "© %Y John Smith"
  -e, --email EMAIL        Contact email (writes XMP-iptcCore:CreatorWorkEmail)
  -w, --website URL        Contact website (writes XMP-iptcCore:CreatorWorkURL)
  --credit TEXT             Credit line (writes IPTC:Credit)
  --source TEXT             Source (writes IPTC:Source)
  -f, --force              Overwrite existing values (default: fill empty only)
  -r, --recursive          Include subfolders
  -t, --types EXT,...      File extensions (default: all image types)
  -n, --dry-run            Preview changes without writing
  -h, --help               Show this help

Examples:
  ${SCRIPT_NAME} -a "Igor Oseledko" -c "© %Y Igor Oseledko" /photos
  ${SCRIPT_NAME} -a "Igor Oseledko" -e "igor@igoros.com" -w "https://fieldexposure.com" /photos
  ${SCRIPT_NAME} -a "Igor Oseledko" -c "© %Y Igor Oseledko" --force -r /photos
  ${SCRIPT_NAME} -a "Igor Oseledko" --credit "Igor Oseledko / Field Exposure" -n /photos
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
# Check if a field is empty for a file
# ---------------------------------------------------------------------------

field_is_empty() {
  local file="$1"
  local tag="$2"
  local val twin="${tag}"
  # a RAW's sidecar counts (Lightroom's creator and rights stay unless --force)
  case "${tag}" in
    IPTC:By-line) twin="XMP-dc:Creator" ;;
    IPTC:CopyrightNotice) twin="XMP-dc:Rights" ;;
    IPTC:Credit) twin="XMP-photoshop:Credit" ;;
    IPTC:Source) twin="XMP-photoshop:Source" ;;
  esac
  val="$(ps_value_of "${file}" "${tag}" "${twin}")"
  [[ -z "${val}" || "${val}" == " " ]]
}

# ---------------------------------------------------------------------------
# Main processing
# ---------------------------------------------------------------------------

process_file() {
  local file="$1"
  local fname
  fname="$(basename "${file}")"

  local -a exif_args=() sync=()
  local fields_written=0
  local fields_skipped=0

  # Author → IPTC:By-line + EXIF:Artist
  if [[ -n "${AUTHOR}" ]]; then
    if [[ "${FORCE}" -eq 1 ]] || field_is_empty "${file}" "IPTC:By-line"; then
      exif_args+=("-IPTC:By-line=${AUTHOR}" "-EXIF:Artist=${AUTHOR}")
      sync+=(creator)
      fields_written=$((fields_written + 1))
    else
      fields_skipped=$((fields_skipped + 1))
    fi
  fi

  # Copyright → IPTC:CopyrightNotice + EXIF:Copyright
  if [[ -n "${COPYRIGHT}" ]]; then
    if [[ "${FORCE}" -eq 1 ]] || field_is_empty "${file}" "IPTC:CopyrightNotice"; then
      exif_args+=("-IPTC:CopyrightNotice=${COPYRIGHT}" "-EXIF:Copyright=${COPYRIGHT}")
      sync+=(copyright)
      fields_written=$((fields_written + 1))
    else
      fields_skipped=$((fields_skipped + 1))
    fi
  fi

  # Email → XMP-iptcCore:CreatorWorkEmail
  if [[ -n "${EMAIL}" ]]; then
    if [[ "${FORCE}" -eq 1 ]] || field_is_empty "${file}" "XMP-iptcCore:CreatorWorkEmail"; then
      exif_args+=("-XMP-iptcCore:CreatorWorkEmail=${EMAIL}")
      fields_written=$((fields_written + 1))
    else
      fields_skipped=$((fields_skipped + 1))
    fi
  fi

  # Website → XMP-iptcCore:CreatorWorkURL
  if [[ -n "${WEBSITE}" ]]; then
    if [[ "${FORCE}" -eq 1 ]] || field_is_empty "${file}" "XMP-iptcCore:CreatorWorkURL"; then
      exif_args+=("-XMP-iptcCore:CreatorWorkURL=${WEBSITE}")
      fields_written=$((fields_written + 1))
    else
      fields_skipped=$((fields_skipped + 1))
    fi
  fi

  # Credit → IPTC:Credit
  if [[ -n "${CREDIT}" ]]; then
    if [[ "${FORCE}" -eq 1 ]] || field_is_empty "${file}" "IPTC:Credit"; then
      exif_args+=("-IPTC:Credit=${CREDIT}")
      sync+=(credit)
      fields_written=$((fields_written + 1))
    else
      fields_skipped=$((fields_skipped + 1))
    fi
  fi

  # Source → IPTC:Source
  if [[ -n "${SOURCE}" ]]; then
    if [[ "${FORCE}" -eq 1 ]] || field_is_empty "${file}" "IPTC:Source"; then
      exif_args+=("-IPTC:Source=${SOURCE}")
      fields_written=$((fields_written + 1))
    else
      fields_skipped=$((fields_skipped + 1))
    fi
  fi

  if [[ "${#exif_args[@]}" -eq 0 ]]; then
    echo "  SKIP   ${fname}  (all fields already populated)"
    return 1
  fi

  if [[ "${DRY_RUN}" -eq 1 ]]; then
    echo "  [plan] ${fname}  (${fields_written} field(s) would be written, ${fields_skipped} skipped)"
    ps_plan_args "${file}" "${exif_args[@]}"
    return 0
  fi

  # (a protected RAW: a shadow, then its sidecar: Protect RAW originals, common.sh)
  local target
  if ! target="$(ps_write_begin "${file}")"; then
    echo "  FAIL   ${fname}  (protected camera file)"
    return 2
  fi
  if ps_exiftool_write "${target}" "${exif_args[@]}"; then
    # a RAW's sidecar gets the same values (common.sh)
    if ! ps_write_commit "${file}" "${target}" "${sync[@]}" creator_contact source; then
      echo "  FAIL   ${fname}  (its sidecar couldn't be written)"
      return 2
    fi
    echo "  SET    ${fname}  (${fields_written} field(s) written)"
    return 0
  else
    ps_write_abort "${file}" "${target}"
    echo "  FAIL   ${fname}  (exiftool error)"
    return 2
  fi
}

# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------

while [[ $# -gt 0 ]]; do
  case "$1" in
    -a|--author)
      [[ $# -lt 2 ]] && die "$1 requires a name"
      AUTHOR="$2"; shift 2 ;;
    -c|--copyright)
      [[ $# -lt 2 ]] && die "$1 requires text"
      COPYRIGHT="$2"; shift 2 ;;
    -e|--email)
      [[ $# -lt 2 ]] && die "$1 requires an email"
      EMAIL="$2"; shift 2 ;;
    -w|--website)
      [[ $# -lt 2 ]] && die "$1 requires a URL"
      WEBSITE="$2"; shift 2 ;;
    --credit)
      [[ $# -lt 2 ]] && die "$1 requires text"
      CREDIT="$2"; shift 2 ;;
    --source)
      [[ $# -lt 2 ]] && die "$1 requires text"
      SOURCE="$2"; shift 2 ;;
    -f|--force)
      FORCE=1; shift ;;
    -h|--help)
      usage; exit 0 ;;
    -*)
      if ps_take_common_flag "recursive types dry_run files_from" "$@"; then
        shift "${PS_SHIFT}"
      else
        die "Unknown option: $1"
      fi ;;
    *)
      if [[ "${INPUT_DIR}" != "." ]]; then
        die "Only one DIRECTORY argument is supported"
      fi
      INPUT_DIR="$1"; shift ;;
  esac
done

# Common options (scripts/lib/common.sh)
RECURSIVE="${PS_RECURSIVE}"
DRY_RUN="${PS_DRY_RUN}"
[[ -n "${PS_TYPES}" ]] && FILE_TYPES="${PS_TYPES}"

# Validate
if [[ ! -d "${INPUT_DIR}" ]]; then
  die "Directory not found: ${INPUT_DIR}"
fi

if [[ -z "${AUTHOR}" && -z "${COPYRIGHT}" && -z "${EMAIL}" && -z "${WEBSITE}" && -z "${CREDIT}" && -z "${SOURCE}" ]]; then
  die "At least one of --author, --copyright, --email, --website, --credit, or --source is required"
fi

command -v exiftool >/dev/null 2>&1 || die "exiftool is required"

# %Y substitution in copyright
if [[ -n "${COPYRIGHT}" ]]; then
  COPYRIGHT="${COPYRIGHT//%Y/$(date +%Y)}"
fi

# Display settings
log "Copyright/Creator Metadata"
[[ -n "${AUTHOR}" ]]    && log "  Author:    ${AUTHOR}"
[[ -n "${COPYRIGHT}" ]] && log "  Copyright: ${COPYRIGHT}"
[[ -n "${EMAIL}" ]]     && log "  Email:     ${EMAIL}"
[[ -n "${WEBSITE}" ]]   && log "  Website:   ${WEBSITE}"
[[ -n "${CREDIT}" ]]    && log "  Credit:    ${CREDIT}"
[[ -n "${SOURCE}" ]]    && log "  Source:    ${SOURCE}"
[[ "${FORCE}" -eq 1 ]]  && log "  Mode:      overwrite all" || log "  Mode:      fill empty fields only"
[[ "${DRY_RUN}" -eq 1 ]] && log "  Dry run:   yes"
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

# Process
updated=0
skipped=0
failed=0

idx=0
while IFS= read -r file; do
  [[ -z "${file}" ]] && continue
  idx=$((idx + 1))
  ps_progress "${idx}" "${total}" "${file}"
  result=0
  process_file "${file}" || result=$?
  case "${result}" in
    0) updated=$((updated + 1)) ;;
    1) skipped=$((skipped + 1)) ;;
    2) failed=$((failed + 1)) ;;
  esac
done < "${tmpfile}"

log ""
log "Done: ${updated} updated, ${skipped} skipped, ${failed} failed"
PS_FAILED=$((PS_FAILED + failed))
ps_exit_status
