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
# Find and replace text in selected EXIF/IPTC metadata fields across photos.
# Keyword-aware: replaces individual keywords within keyword lists.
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
SEARCH=""
REPLACE=""
FIELDS=""
IGNORE_CASE=0
WHOLE_WORD=0
USE_REGEX=0
RECURSIVE=0
DRY_RUN=0
FILE_TYPES=""
DEFAULT_TYPES="jpg,jpeg,png,tif,tiff,heic,heif,webp,bmp,gif,dng,nef,cr2,cr3,arw,orf,rw2,srw,raf,pef,x3f"
ALL_FIELDS="Keywords,Caption-Abstract,Headline,ImageDescription,UserComment,Copyright,Credit,Source,City,Province-State,Country-PrimaryLocationName,XMP-dc:Description,XMP-dc:Title,XMP-dc:Subject,XMP-dc:Rights,XMP-dc:Creator,XMP-iptcCore:AltTextAccessibility,XMP-iptcCore:Location,XMP-iptcCore:CreatorWorkEmail,XMP-iptcCore:CreatorWorkURL"

usage() {
  cat <<EOF
Usage:
  ${SCRIPT_NAME} [options] [DIRECTORY]

Purpose:
  Find and replace text in selected EXIF/IPTC metadata fields across photos.
  Keywords are handled individually — replacing within a keyword list replaces
  the matching keyword, not the entire field.

Options:
  -s, --search TEXT        Text to find (required)
  -R, --replace TEXT       Replacement text (required; use "" to delete)
  -F, --fields FIELD,...   Fields to operate on (default: all supported fields)
                           IPTC: Keywords, Caption-Abstract, Headline, Copyright,
                                 Credit, Source, City, Province-State,
                                 Country-PrimaryLocationName
                           EXIF: ImageDescription, UserComment
                           XMP:  XMP-dc:Description, XMP-dc:Title, XMP-dc:Subject,
                                 XMP-dc:Rights, XMP-dc:Creator,
                                 XMP-iptcCore:AltTextAccessibility, XMP-iptcCore:Location,
                                 XMP-iptcCore:CreatorWorkEmail, XMP-iptcCore:CreatorWorkURL
  -i, --ignore-case        Case-insensitive matching
  -w, --whole-word         Match whole words only
  -x, --regex              Treat search as Python regex
  -r, --recursive          Include subfolders
  -t, --types EXT,...      File extensions (default: all image types)
  -n, --dry-run            Preview changes without writing
  -h, --help               Show this help

Examples:
  ${SCRIPT_NAME} -s "sunset" -R "golden hour" /photos
  ${SCRIPT_NAME} -s "sunset" -R "golden hour" -F Keywords,Headline /photos
  ${SCRIPT_NAME} -s "NYC" -R "New York City" -i /photos
  ${SCRIPT_NAME} -s "IMG_\\d{4}" -R "" -x -F Keywords /photos
  ${SCRIPT_NAME} -s "typo" -R "fixed" -n /photos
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
# Core: find and replace using python3
# ---------------------------------------------------------------------------

process_file() {
  local file="$1" shown="${2:-$1}"

  # Use python3 for reliable JSON parsing and regex handling
  python3 -c "
import subprocess, json, sys, re, os

file = sys.argv[1]
search = sys.argv[2]
replace = sys.argv[3]
fields_str = sys.argv[4]
ignore_case = sys.argv[5] == '1'
whole_word = sys.argv[6] == '1'
use_regex = sys.argv[7] == '1'
dry_run = sys.argv[8] == '1'
fname = os.path.basename(sys.argv[9])            # (the photo's name; file may be its shadow)

fields = [f.strip() for f in fields_str.split(',') if f.strip()]

# Build exiftool read command for target fields
tags = []
for f in fields:
    tags.append('-' + f)

cmd = ['exiftool', '-json', '-n'] + tags + [file]
try:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    if proc.returncode != 0:
        sys.exit(0)
    data = json.loads(proc.stdout)
    if not data:
        sys.exit(0)
    rec = data[0]
except Exception:
    sys.exit(0)

# Build search pattern
flags = re.IGNORECASE if ignore_case else 0
if use_regex:
    pattern = search
elif whole_word:
    pattern = r'\b' + re.escape(search) + r'\b'
else:
    pattern = re.escape(search)

try:
    compiled = re.compile(pattern, flags)
except re.error as e:
    print(f'  ERROR  {fname}  Invalid regex: {e}', flush=True)
    sys.exit(0)

# Check each field for matches
changes = []
exif_args = []
plan = []   # (field, full new value) for the UI preview

for field in fields:
    # exiftool may return the tag without the group prefix
    val = rec.get(field)
    if val is None:
        # Try without group prefix
        short = field.split(':')[-1] if ':' in field else field
        val = rec.get(short)
    if val is None:
        continue

    if field in ('Keywords', 'XMP-dc:Subject', 'Subject'):
        # Handle keywords as a list
        if isinstance(val, str):
            kw_list = [k.strip() for k in val.split(',')]
        elif isinstance(val, list):
            kw_list = [str(k) for k in val]
        else:
            continue

        new_kw_list = []
        matched = False
        for kw in kw_list:
            new_kw = compiled.sub(replace, kw)
            if new_kw != kw:
                matched = True
            # Remove empty keywords (when replacing with empty string)
            if new_kw.strip():
                new_kw_list.append(new_kw.strip())

        if matched:
            old_str = ', '.join(kw_list)
            new_str = ', '.join(new_kw_list)
            changes.append((field, old_str, new_str))
            plan.append((field, new_kw_list or None))
            # Build exiftool args for keywords. Repeating -Keywords=VALUE
            # replaces the list; an empty -Keywords= followed by -Keywords+=
            # appends to the old list instead (it duplicated every keyword).
            # (each list in its own tag: IPTC's Keywords and XMP's Subject are two lists)
            tag = 'IPTC:Keywords' if field == 'Keywords' else 'XMP-dc:Subject'
            if new_kw_list:
                for kw in new_kw_list:
                    exif_args.append(f'-{tag}={kw}')
            else:
                exif_args.append(f'-{tag}=')

    else:
        # Handle as string
        val_str = str(val)
        new_val = compiled.sub(replace, val_str)
        if new_val != val_str:
            changes.append((field, val_str, new_val))
            plan.append((field, new_val if new_val != '' else None))
            exif_args.append(f'-{field}={new_val}')

if not changes:
    sys.exit(0)

# Report changes
for field, old, new in changes:
    if len(old) > 60:
        old = old[:57] + '...'
    if len(new) > 60:
        new = new[:57] + '...'
    print(f'  MATCH  {fname}  {field}: \"{old}\" -> \"{new}\"', flush=True)

if dry_run:
    # The UI's preview reads these (see scripts/lib/common.sh ps_plan)
    if os.environ.get('PHOTOSHELL_PROGRESS') == '1':
        for field, new in plan:
            row = {'file': os.path.abspath(sys.argv[9]), 'tag': field, 'new': new}
            print('@@plan ' + json.dumps(row, ensure_ascii=False), flush=True)
    sys.exit(0)

def ensure_iptc_utf8(path):
    # Recode existing Latin-1 IPTC to UTF-8 before writing with
    # CodedCharacterSet=UTF8, so older values (e.g. a copyright sign) are not
    # relabelled as UTF-8 and garbled. No-op when already UTF-8.
    cs = subprocess.run(['exiftool', '-s3', '-IPTC:CodedCharacterSet', path],
                        capture_output=True, text=True).stdout.strip()
    if cs == 'UTF8':
        return True
    return subprocess.run(['exiftool', '-q', '-q', '-m', '-overwrite_original', '-tagsfromfile', '@',
                           '-iptc:all', '-codedcharacterset=utf8', path],
                          capture_output=True).returncode == 0

# Write changes
if not ensure_iptc_utf8(file):
    print(f'  FAIL   {fname}  could not convert existing IPTC to UTF-8', flush=True)
    sys.exit(2)
write_cmd = ['exiftool', '-overwrite_original', '-codedcharacterset=utf8'] + exif_args + [file]

try:
    proc = subprocess.run(write_cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        print(f'  FAIL   {fname}  exiftool write error', flush=True)
        sys.exit(2)
except Exception as e:
    print(f'  FAIL   {fname}  {e}', flush=True)
    sys.exit(2)

# the fields changed, by raw_protect.py's names (the bash side keeps a RAW's sidecar in agreement); a tag with
# no sidecar twin goes as tag:NAME (a protected RAW's commit reports it skipped)
import importlib.util
_spec = importlib.util.spec_from_file_location('raw_protect', os.path.join(sys.argv[10], 'raw_protect.py'))
rp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rp)
synced = set()
for f, _o, _n in changes:
    name = rp.field_of_tag(f)
    synced.add(name if name in rp.SOURCES else 'tag:' + f.rpartition(':')[2])
synced = sorted(synced)
if synced:
    print('\x1esync ' + ' '.join(synced), flush=True)
sys.exit(0)
" "${file}" "${SEARCH}" "${REPLACE}" "${FIELDS:-${ALL_FIELDS}}" \
  "${IGNORE_CASE}" "${WHOLE_WORD}" "${USE_REGEX}" "${DRY_RUN}" "${shown}" "${_PS_LIB_DIR}"
}

# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------

while [[ $# -gt 0 ]]; do
  case "$1" in
    -s|--search)
      [[ $# -lt 2 ]] && die "$1 requires search text"
      SEARCH="$2"; shift 2 ;;
    -R|--replace)
      [[ $# -lt 2 ]] && die "$1 requires replacement text"
      REPLACE="$2"; shift 2 ;;
    -F|--fields)
      [[ $# -lt 2 ]] && die "$1 requires field names"
      FIELDS="$2"; shift 2 ;;
    -i|--ignore-case)
      IGNORE_CASE=1; shift ;;
    -w|--whole-word)
      WHOLE_WORD=1; shift ;;
    -x|--regex)
      USE_REGEX=1; shift ;;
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
if [[ -z "${SEARCH}" ]]; then
  die "Search text is required. Use -s \"text\""
fi

if [[ ! -d "${INPUT_DIR}" ]]; then
  die "Directory not found: ${INPUT_DIR}"
fi

command -v exiftool >/dev/null 2>&1 || die "exiftool is required"
command -v python3 >/dev/null 2>&1 || die "python3 is required"

# Display settings
log "Metadata Find & Replace"
log "  Search:  \"${SEARCH}\""
log "  Replace: \"${REPLACE}\""
log "  Fields:  ${FIELDS:-all supported fields}"
[[ "${IGNORE_CASE}" -eq 1 ]] && log "  Case:    insensitive"
[[ "${WHOLE_WORD}" -eq 1 ]]  && log "  Match:   whole word"
[[ "${USE_REGEX}" -eq 1 ]]   && log "  Mode:    regex"
[[ "${DRY_RUN}" -eq 1 ]]     && log "  Dry run: yes"
log ""

# Discover files
tmpfile="$(mktemp)"
trap 'rm -f "${tmpfile}"' EXIT
ps_discover_files "${tmpfile}" "${INPUT_DIR}" "${FILE_TYPES:-${DEFAULT_TYPES}}" "${RECURSIVE}" "${PS_FILES_FROM}"
# Protect RAW originals: refused camera files stop the step before its first write
ps_refuse_gate_file "${tmpfile}" "${DRY_RUN}" || exit $?
total="${PS_FOUND}"
log "Files scanned: ${total}"

if [[ "${total}" -eq 0 ]]; then
  log "No matching files found."
  ps_exit_status
fi

# Process
matched=0
failed=0
idx=0
while IFS= read -r file; do
  [[ -z "${file}" ]] && continue
  idx=$((idx + 1))
  ps_progress "${idx}" "${total}" "${file}"
  rc=0
  # (a protected RAW: its shadow, then its sidecar: Protect RAW originals, common.sh)
  # (the dry run reads the same view as the run: the shadow, then dropped)
  if ! target="$(ps_write_begin "${file}")"; then
    echo "  FAIL   $(basename "${file}")  (protected camera file)"
    failed=$((failed + 1))
    continue
  fi
  output="$(process_file "${target}" "${file}" 2>&1)" || rc=$?
  sync_line="$(grep -a $'^\x1esync ' <<< "${output}" || true)"
  if [[ -n "${sync_line}" ]]; then
    output="$(grep -av $'^\x1esync ' <<< "${output}" || true)"
    read -r -a sync_fields <<< "${sync_line#*sync }"
    if [[ "${DRY_RUN}" -eq 0 ]]; then
      commit_rc=0
      commit_out="$(ps_write_commit "${file}" "${target}" "${sync_fields[@]}")" || commit_rc=$?
      while IFS= read -r skipped_line; do
        [[ "${skipped_line}" == "skipped "* ]] || continue
        skipped_line="${skipped_line#skipped }"
        output+=$'\n'"  SKIP   $(basename "${file}")  ${skipped_line#tag:} has no place in a RAW's sidecar"
      done <<< "${commit_out}"
      if [[ "${commit_rc}" -ne 0 ]]; then
        output+=$'\n'"  FAIL   $(basename "${file}")  its sidecar couldn't be written"
        rc=2
      fi
    else
      ps_write_abort "${file}" "${target}"
    fi
  else
    ps_write_abort "${file}" "${target}"
  fi
  if [[ -n "${output}" ]]; then
    echo "${output}"
    matched=$((matched + 1))
  fi
  # process_file exits 2 when exiftool could not write the change
  if [[ "${rc}" -eq 2 ]]; then
    failed=$((failed + 1))
  fi
done < "${tmpfile}"

log ""
log "Done: ${matched} files with matches, $((total - matched)) without, ${failed} failed"
PS_FAILED=$((PS_FAILED + failed))
ps_exit_status
