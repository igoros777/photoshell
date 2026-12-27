# shellcheck shell=bash
# shellcheck disable=SC2034  # the PS_* globals set here are read by the sourcing scripts
# ----------------------------------------------------------------------------
# PhotoShell shared helpers, sourced by the photo scripts:
#
#   source "$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)/lib/common.sh"
#
# Environment
#   ps_check_env MAJOR MINOR   1 (+ hint on stderr) if bash < 4.4 or date is not GNU
#   ps_require_env             runs ps_check_env for this shell; exits 1 on failure
# Messages
#   ps_log MSG / ps_warn MSG / ps_die MSG   stdout / "Warning:" stderr / "Error:" + exit 1
# Options shared by the photo scripts
#   ps_take_common_flag ALLOWED ARGS...
#       ALLOWED: subset of "recursive types dry_run files_from".
#       -r/--recursive, --no-recursive, -t/--types CSV, -n/--dry-run, --files-from LIST
#       Returns 0 and sets PS_RECURSIVE / PS_TYPES / PS_DRY_RUN / PS_FILES_FROM and
#       PS_SHIFT (args consumed) for a common flag; 1 for anything else.
# Files
#   PS_PHOTO_TYPES             superset of photo extensions (scripts keep own defaults)
#   ps_discover_files OUT DIR TYPES_CSV RECURSIVE [LIST]
#       Writes one path per line to OUT and sets PS_FOUND. With LIST, reads paths
#       from it (relative to the list's folder; blank lines and #comments ignored);
#       missing entries count as failed, other types as skipped.
# Results
#   ps_ok / ps_skip / ps_fail  count files (PS_OK / PS_SKIPPED / PS_FAILED)
#   ps_exit_status             exit 3 if any file failed, else 0
#   ps_progress I N FILE       "@@progress {...}" line when PHOTOSHELL_PROGRESS=1
#
# Exit codes used by the scripts: 0 ok, 1 fatal or usage error,
# 3 finished but some files failed.
# ----------------------------------------------------------------------------

# Written in syntax old bash can parse, so the environment check below can run
# and explain the problem instead of failing on a later line.
if [ -n "${PS_COMMON_LOADED:-}" ]; then
  return 0
fi
PS_COMMON_LOADED=1

ps_check_env() {
  local major="$1" minor="$2"
  if [ "${major}" -lt 4 ] || { [ "${major}" -eq 4 ] && [ "${minor}" -lt 4 ]; } \
     || ! date -d @0 >/dev/null 2>&1; then
    echo "PhotoShell scripts need bash 4.4+ and GNU coreutils." \
         "On macOS: brew install bash coreutils gawk" \
         "(and put Homebrew's gnubin folder first in PATH)." >&2
    return 1
  fi
  return 0
}

ps_require_env() {
  ps_check_env "${BASH_VERSINFO[0]}" "${BASH_VERSINFO[1]}" || exit 1
}

ps_require_env

# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------

ps_log() { printf '%s\n' "$*"; }
ps_warn() { printf 'Warning: %s\n' "$*" >&2; }
ps_die() { printf 'Error: %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------------------
# Shared state (read by the sourcing scripts)
# ---------------------------------------------------------------------------

_PS_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"     # (geonames.py, ingest.py)
PS_PHOTO_TYPES="jpg,jpeg,jpe,png,tif,tiff,heic,heif,webp,bmp,gif,dng,arw,cr2,cr3,nef,nrw,orf,raf,rw2,pef,srw,x3f"
PS_RECURSIVE=0
PS_TYPES=""
PS_DRY_RUN=0
PS_FILES_FROM=""
PS_SHIFT=0
PS_OK=0
PS_SKIPPED=0
PS_FAILED=0
PS_FOUND=0

# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------

ps_take_common_flag() {
  local allowed=" $1 " flag="${2:-}" name
  PS_SHIFT=0
  case "${flag}" in
    -r|--recursive|--no-recursive) name="recursive" ;;
    -t|--types) name="types" ;;
    -n|--dry-run) name="dry_run" ;;
    --files-from) name="files_from" ;;
    *) return 1 ;;
  esac
  if [[ "${allowed}" != *" ${name} "* ]]; then
    ps_die "${flag} is not supported by $(basename "$0")"
  fi
  case "${flag}" in
    -r|--recursive) PS_RECURSIVE=1; PS_SHIFT=1 ;;
    --no-recursive) PS_RECURSIVE=0; PS_SHIFT=1 ;;
    -n|--dry-run) PS_DRY_RUN=1; PS_SHIFT=1 ;;
    *)
      if [[ $# -lt 3 || -z "${3}" ]]; then
        ps_die "${flag} requires a value"
      fi
      if [[ "${name}" == "types" ]]; then
        local wanted="${3//[[:space:],]/}"
        [[ -n "${wanted}" ]] || ps_die "${flag} needs at least one file type"
        PS_TYPES="$3"
      else
        PS_FILES_FROM="$3"
      fi
      PS_SHIFT=2
      ;;
  esac
  return 0
}

# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

# True if FILE's extension is in TYPES_CSV (case-insensitive; empty = any).
_ps_type_allowed() {
  local name="$1" types="$2" ext want
  [[ -z "${types}" ]] && return 0
  [[ "${name}" == *.* ]] || return 1
  ext="${name##*.}"
  ext="${ext,,}"
  local -a wanted=()
  IFS=',' read -r -a wanted <<< "${types}"
  for want in "${wanted[@]}"; do
    want="${want//[[:space:]]/}"
    [[ "${want,,}" == "${ext}" ]] && return 0
  done
  return 1
}

ps_discover_files() {
  local out="$1" dir="$2" types="$3" recursive="${4:-0}" list="${5:-}"
  : > "${out}"
  PS_FOUND=0

  if [[ -n "${list}" ]]; then
    [[ -f "${list}" ]] || ps_die "file list not found: ${list}"
    local list_dir entry path
    local -A seen=()
    list_dir="$(cd "$(dirname "${list}")" && pwd)"
    while IFS= read -r entry || [[ -n "${entry}" ]]; do
      entry="${entry%$'\r'}"
      entry="${entry#$'\xef\xbb\xbf'}"             # UTF-8 byte-order mark (Windows editors)
      entry="${entry#"${entry%%[![:space:]]*}"}"   # trim leading whitespace
      entry="${entry%"${entry##*[![:space:]]}"}"   # trim trailing whitespace
      [[ -z "${entry}" || "${entry}" == \#* ]] && continue
      if [[ "${entry}" == /* ]]; then
        path="${entry}"
      else
        # Absolute paths keep names such as "-n.jpg" from reading as options
        path="${list_dir}/${entry#./}"
      fi
      path="${path//\/.\//\/}"
      [[ -n "${seen[${path}]:-}" ]] && continue
      seen["${path}"]=1
      if [[ ! -f "${path}" ]]; then
        ps_warn "listed file not found: ${entry}"
        ps_fail
        continue
      fi
      if ! _ps_type_allowed "${path##*/}" "${types}"; then
        ps_log "  SKIP  ${path##*/} (type not handled)"
        ps_skip
        continue
      fi
      printf '%s\n' "${path}" >> "${out}"
      PS_FOUND=$((PS_FOUND + 1))
    done < "${list}"
    return 0
  fi

  _ps_find_args "${dir}" "${types}" "${recursive}"
  find "${PS_FIND_ARGS[@]}" -print 2>/dev/null | LC_ALL=C sort >> "${out}" || true
  PS_FOUND="$(wc -l < "${out}")"
  PS_FOUND="${PS_FOUND//[[:space:]]/}"
}

# Prints NUL-separated find arguments that leave a shoot's reference
# originals below DIR out — folders named "originals" beside a folder named
# "processed" (Create Project Folders' layout) — when the web UI asks for it
# (PHOTOSHELL_SKIP_ORIGINALS=1). Splice them in right after DIR (and any
# -maxdepth): "-path P -prune -o" per folder. Prints nothing otherwise, so the
# command line behaves as before.
#   PHOTOSHELL_SKIP_ORIGINALS=ci: the volume folds letter case, so any
#   spelling (Originals, PROCESSED…) counts.
# PHOTOSHELL_SKIP_REJECTS=1|ci (the web UI sets it for every run) also leaves
# the Cull's _rejects folders below DIR out.
ps_originals_prune_args() {
  local dir="$1" found match rmatch
  [[ "${dir}" == -* ]] && dir="./${dir}"
  case "${PHOTOSHELL_SKIP_REJECTS:-0}" in
    1) rmatch=-name ;;
    ci) rmatch=-iname ;;
    *) rmatch="" ;;
  esac
  if [[ -n "${rmatch}" ]]; then
    while IFS= read -r -d '' found; do
      printf '%s\0' -path "$(_ps_glob_quote "${found}")" -prune -o
    done < <(find "${dir}" -mindepth 1 -name .photoshell -prune -o -type d "${rmatch}" _rejects -print0 -prune 2>/dev/null)
  fi
  case "${PHOTOSHELL_SKIP_ORIGINALS:-0}" in
    1) match=-name ;;
    ci) match=-iname ;;
    *) return 0 ;;
  esac
  # A reference originals/ (a processed/ beside it) is printed and not walked
  # into; any other folder of that name is searched like the rest.
  local beside='[[ -n "$(find "${1%/*}" -mindepth 1 -maxdepth 1 -type d "$2" processed -print -quit 2>/dev/null)" ]]'
  while IFS= read -r -d '' found; do
    printf '%s\0' -path "$(_ps_glob_quote "${found}")" -prune -o
  done < <(find "${dir}" -mindepth 1 -name .photoshell -prune -o -type d "${match}" originals \
             -exec bash -c "${beside}" _ {} "${match}" \; -print0 -prune 2>/dev/null)
}

# PATH with find's -path pattern characters ([ ] * ? \) escaped, so it matches only itself.
_ps_glob_quote() {
  local s="$1"
  s="${s//\\/\\\\}"
  s="${s//\[/\\[}"
  s="${s//\]/\\]}"
  s="${s//\*/\\*}"
  s="${s//\?/\\?}"
  printf '%s' "${s}"
}

# Sets PS_FIND_ARGS: find arguments (add -print/-print0) for DIR's files of
# TYPES_CSV (any if empty). .photoshell folders (run records, kept Sync
# exports) are never searched, nor (when the web UI asks) a shoot's
# reference originals.
_ps_find_args() {
  local dir="$1" types="$2" recursive="${3:-0}"
  local -a prune=()
  [[ "${dir}" == -* ]] && dir="./${dir}"
  PS_FIND_ARGS=("${dir}")
  [[ "${recursive}" -eq 1 ]] || PS_FIND_ARGS+=(-maxdepth 1)
  [[ "${recursive}" -eq 1 ]] && mapfile -d '' -t prune < <(ps_originals_prune_args "${dir}")
  PS_FIND_ARGS+=("${prune[@]}" -name .photoshell -prune -o -type f)
  if [[ -n "${types}" ]]; then
    local -a wanted=() clause=()
    local want
    IFS=',' read -r -a wanted <<< "${types}"
    for want in "${wanted[@]}"; do
      want="${want//[[:space:]]/}"
      [[ -z "${want}" ]] && continue
      [[ "${#clause[@]}" -gt 0 ]] && clause+=(-o)
      clause+=(-iname "*.${want}")
    done
    [[ "${#clause[@]}" -gt 0 ]] && PS_FIND_ARGS+=(\( "${clause[@]}" \))
  fi
}

# ps_discover_files0 OUTFILE DIR TYPES_CSV RECURSIVE [FILES_FROM]: like
# ps_discover_files, but NUL-separated, so a file name may contain a line
# break (a --files-from list is line-based and can't name such files).
ps_discover_files0() {
  local out="$1" dir="$2" types="$3" recursive="${4:-0}" list="${5:-}"
  if [[ -n "${list}" ]]; then
    ps_discover_files "${out}" "${dir}" "${types}" "${recursive}" "${list}"
    local lines="${out}.lines"
    mv -f -- "${out}" "${lines}"
    tr '\n' '\0' < "${lines}" > "${out}"
    rm -f -- "${lines}"
    return 0
  fi
  : > "${out}"
  _ps_find_args "${dir}" "${types}" "${recursive}"
  find "${PS_FIND_ARGS[@]}" -print0 2>/dev/null | LC_ALL=C sort -z >> "${out}" || true
  PS_FOUND="$(tr -cd '\0' < "${out}" | wc -c)"
  PS_FOUND="${PS_FOUND//[[:space:]]/}"
}

# ---------------------------------------------------------------------------
# Results and progress
# ---------------------------------------------------------------------------

ps_ok() { PS_OK=$((PS_OK + 1)); }
ps_skip() { PS_SKIPPED=$((PS_SKIPPED + 1)); }
ps_fail() { PS_FAILED=$((PS_FAILED + 1)); }

ps_exit_status() {
  if [[ "${PS_FAILED}" -gt 0 ]]; then
    exit 3
  fi
  exit 0
}

# Prints S as a JSON string literal (quotes included); json.loads gives S back.
_ps_json_str() {
  local s="$1" out="" c i
  s="${s//\\/\\\\}"
  s="${s//\"/\\\"}"
  s="${s//$'\t'/\\t}"
  s="${s//$'\n'/\\n}"
  s="${s//$'\r'/\\r}"
  if [[ "${s}" == *[[:cntrl:]]* ]]; then
    # Rare: any other control character becomes \u00XX (byte-wise, C locale)
    local LC_ALL=C
    for ((i = 0; i < ${#s}; i++)); do
      c="${s:i:1}"
      [[ "${c}" == [[:cntrl:]] ]] && printf -v c '\\u%04x' "'${c}"
      out+="${c}"
    done
    s="${out}"
  fi
  printf '"%s"' "${s}"
}

# Prints PATH made absolute (symlinks are not resolved; PATH need not exist).
ps_abspath() {
  local p="$1" dir
  if [[ "${p}" == /* ]]; then
    printf '%s' "${p}"
    return 0
  fi
  dir="$(dirname -- "${p}")"
  if [[ -d "${dir}" ]]; then
    printf '%s/%s' "$(CDPATH='' cd -- "${dir}" && pwd)" "$(basename -- "${p}")"
  else
    printf '%s/%s' "${PWD}" "${p#./}"
  fi
}

_ps_machine_lines() { [[ "${PHOTOSHELL_PROGRESS:-}" == "1" ]]; }

# ps_suggest FILE FIELD VALUE CURRENT MODEL PROMPT: a suggested VALUE for
# FILE's FIELD (caption, keywords, headline) for the web UI's AI inbox, which
# shows it beside CURRENT (the field's value now); nothing is written to the
# photo. MODEL and PROMPT say where it came from. Keywords are ", "-joined.
ps_suggest() {
  _ps_machine_lines || return 0
  printf '@@suggest {"file":%s,"field":%s,"value":%s,"current":%s,"model":%s,"prompt":%s}\n' \
    "$(_ps_json_str "$(ps_abspath "$1")")" "$(_ps_json_str "$2")" "$(_ps_json_str "$3")" \
    "$(_ps_json_str "$4")" "$(_ps_json_str "$5")" "$(_ps_json_str "$6")"
}

ps_progress() {
  _ps_machine_lines || return 0
  printf '@@progress {"i":%d,"n":%d,"file":%s}\n' "$1" "$2" "$(_ps_json_str "${3##*/}")"
}

# ---------------------------------------------------------------------------
# Preview and undo support (printed only when PHOTOSHELL_PROGRESS=1)
#   ps_plan FILE TAG VALUE      a dry run would write TAG=VALUE to FILE
#   ps_plan_delete FILE TAG     ... would delete TAG
#   ps_plan_ai FILE TAG         ... would write a model-generated TAG
#   ps_plan_note FILE NOTE      ... would change FILE as NOTE describes
#   ps_renamed OLD NEW          OLD was (or, in a dry run, would be) renamed to NEW
# TAG is the name the script writes with (e.g. IPTC:Caption-Abstract).
# ---------------------------------------------------------------------------

ps_plan() {
  _ps_machine_lines || return 0
  printf '@@plan {"file":%s,"tag":%s,"new":%s}\n' \
    "$(_ps_json_str "$(ps_abspath "$1")")" "$(_ps_json_str "$2")" "$(_ps_json_str "$3")"
}

ps_plan_delete() {
  _ps_machine_lines || return 0
  printf '@@plan {"file":%s,"tag":%s,"new":null}\n' \
    "$(_ps_json_str "$(ps_abspath "$1")")" "$(_ps_json_str "$2")"
}

ps_plan_ai() {
  _ps_machine_lines || return 0
  printf '@@plan {"file":%s,"tag":%s,"new":null,"ai":true}\n' \
    "$(_ps_json_str "$(ps_abspath "$1")")" "$(_ps_json_str "$2")"
}

ps_plan_note() {
  _ps_machine_lines || return 0
  printf '@@plan {"file":%s,"tag":"*","new":null,"note":%s}\n' \
    "$(_ps_json_str "$(ps_abspath "$1")")" "$(_ps_json_str "$2")"
}

# ps_gps_args LAT LON: prints, one per line, the exiftool arguments that put
# signed decimal degrees LAT,LON into EXIF (unsigned values plus N/S/E/W
# references) and drop any XMP copy, so there's one location to read.
ps_gps_args() {
  local lat="$1" lon="$2" lat_ref=N lon_ref=E
  [[ "${lat}" == -* ]] && lat_ref=S
  [[ "${lon}" == -* ]] && lon_ref=W
  printf '%s\n' "-GPSLatitude=${lat#-}" "-GPSLatitudeRef=${lat_ref}" \
    "-GPSLongitude=${lon#-}" "-GPSLongitudeRef=${lon_ref}" "-XMP:GPSLatitude=" "-XMP:GPSLongitude="
}

# ps_write_gps FILE LAT LON: write signed decimal degrees to FILE's EXIF GPS;
# where EXIF can't be written (multi-segment EXIF), to XMP instead, whose
# coordinates carry their own sign, and the EXIF copy of an older position is
# removed so the two don't disagree. Returns 0 (EXIF), 2 (XMP), 3 (XMP, but
# the EXIF still holds an older position that couldn't be removed) or 1 (failed).
ps_write_gps() {
  local file="$1" lat="$2" lon="$3"
  local -a args=()
  mapfile -t args < <(ps_gps_args "${lat}" "${lon}")
  if exiftool -q -q -overwrite_original -n "${args[@]}" "${file}" >/dev/null 2>&1; then
    return 0
  fi
  if ! exiftool -q -q -m -overwrite_original -n "-XMP:GPSLatitude=${lat}" "-XMP:GPSLongitude=${lon}" \
    "${file}" >/dev/null 2>&1; then
    return 1
  fi
  [[ -z "$(exiftool -q -q -s3 -GPS:GPSLatitude "${file}" 2>/dev/null)" ]] && return 2
  exiftool -q -q -m -overwrite_original -GPS:GPSLatitude= -GPS:GPSLatitudeRef= -GPS:GPSLongitude= \
    -GPS:GPSLongitudeRef= "${file}" >/dev/null 2>&1 || true
  [[ -z "$(exiftool -q -q -s3 -GPS:GPSLatitude "${file}" 2>/dev/null)" ]] && return 2
  return 3
}

# ---------------------------------------------------------------------------
# XMP sidecars for proprietary RAW
#   ps_is_raw FILE           a proprietary camera RAW (NEF, CR3, ARW...; not DNG)
#   ps_sidecar_of FILE       prints FILE's existing sidecar (<base>.xmp beside it)
#   ps_ingested FILE         the shot came in through ingest_card.sh (its shoot's
#                            .photoshell/ingested.jsonl names it)
#   ps_edit_target FILE [--plan]
#       prints where PhotoShell's edit of FILE goes: an existing sidecar; else,
#       for a RAW PhotoShell ingested (PHOTOSHELL_RAW_EDITS other than
#       "inside"), a new sidecar started from the RAW's own XMP (not created
#       with --plan); else FILE itself. Lightroom may know a RAW PhotoShell
#       didn't ingest: a sidecar without its develop settings could reset them.
# ---------------------------------------------------------------------------

ps_is_raw() {
  [[ "$1" == *.* ]] || return 1
  local ext="${1##*.}"
  case "${ext,,}" in
    nef|nrw|cr2|cr3|arw|orf|raf|rw2|pef|srw|x3f) return 0 ;;
  esac
  return 1
}

ps_sidecar_of() {
  local side="${1%.*}.xmp"
  [[ -f "${side}" ]] || return 1
  printf '%s' "${side}"
}

ps_ingested() {
  command -v python3 >/dev/null 2>&1 || return 1
  python3 -I "${_PS_LIB_DIR}/ingest.py" ingested "$1" >/dev/null 2>&1
}

ps_edit_target() {
  local file="$1" plan="${2:-}" side
  if ! ps_is_raw "${file}"; then
    printf '%s' "${file}"
    return 0
  fi
  if side="$(ps_sidecar_of "${file}")"; then
    printf '%s' "${side}"
    return 0
  fi
  if [[ "${PHOTOSHELL_RAW_EDITS:-sidecar}" != "inside" ]] && ps_ingested "${file}"; then
    side="${file%.*}.xmp"
    if [[ "${plan}" != "--plan" ]]; then
      # From the RAW's own XMP, so nothing the camera or another app wrote is
      # lost; a RAW without XMP gets its sidecar from the edit's write
      exiftool -q -q -tagsFromFile "${file}" -xmp:all -o "${side}" "${file}" >/dev/null 2>&1 || true
    fi
    printf '%s' "${side}"
    return 0
  fi
  printf '%s' "${file}"
}

# ps_move_with_sidecar SRC DST: rename the file SRC to DST and, for a RAW, its
# sidecar to DST's name with .xmp; one @@rename line each. Refuses (returns 1,
# moving nothing) when that sidecar name is taken by another file, so a RAW
# and its sidecar are never parted.
ps_move_with_sidecar() {
  local src="$1" dst="$2" side="" side_dst=""
  if ps_is_raw "${src}" && side="$(ps_sidecar_of "${src}")"; then
    side_dst="${dst%.*}.xmp"
    if [[ -e "${side_dst}" && ! "${side_dst}" -ef "${side}" ]]; then
      ps_warn "${src##*/} not moved: ${side_dst##*/} (its sidecar's new name) is taken"
      return 1
    fi
  fi
  mv -- "${src}" "${dst}" || return 1
  ps_renamed "${src}" "${dst}"
  # (its "Hidden in PhotoShell" markers go with it: Protect RAW originals)
  if [[ -f "$(dirname -- "${src}")/.photoshell/hidden.json" ]]; then
    python3 -I "${_PS_LIB_DIR}/raw_protect.py" rename "${src}" "${dst}" || true
  fi
  if [[ -n "${side}" ]]; then
    if ! mv -- "${side}" "${side_dst}"; then
      ps_warn "${src##*/} was moved but its sidecar ${side##*/} wasn't"
      return 1
    fi
    ps_renamed "${side}" "${side_dst}"
  fi
  return 0
}

# ps_plan_move_with_sidecar SRC DST: the @@rename lines of a dry run's move
ps_plan_move_with_sidecar() {
  local side
  ps_renamed "$1" "$2"
  if ps_is_raw "$1" && side="$(ps_sidecar_of "$1")"; then
    ps_renamed "${side}" "${2%.*}.xmp"
  fi
}

# ps_gps_of FILE: "LAT,LON" (signed decimal degrees) of FILE, its sidecar's
# position winning for a RAW that has one; nothing when there is none.
ps_gps_of() {
  local file="$1" side out=""
  local position='^-?[0-9]+([.][0-9]+)?,-?[0-9]+([.][0-9]+)?$'
  ps_hidden "${file}" gps && return 0      # (hidden in PhotoShell: no position)
  if ps_is_raw "${file}" && side="$(ps_sidecar_of "${file}")"; then
    out="$(exiftool -q -m -n -p '$XMP-exif:GPSLatitude,$XMP-exif:GPSLongitude' "${side}" 2>/dev/null || true)"
    if [[ "${out}" =~ ${position} ]]; then
      printf '%s' "${out}"
      return 0
    fi
  fi
  # (exiftool -m prints "," for a file without a position)
  out="$(exiftool -q -m -n -p '$GPSLatitude,$GPSLongitude' "${file}" 2>/dev/null || true)"
  [[ "${out}" =~ ${position} ]] && printf '%s' "${out}"
  return 0
}

# ps_value_of FILE TAG SIDECAR_TAG [SEP]: FILE's value of TAG as PhotoShell
# sees it: for a RAW whose sidecar has SIDECAR_TAG, the sidecar's (lists
# joined with SEP, default ", "). The steps' "already filled" checks use it, so
# a value that lives only in the sidecar counts.
ps_value_of() {
  local file="$1" tag="$2" side_tag="$3" sep="${4:-, }" side value="" field
  field="$(_ps_field_of_tag "${side_tag}")"
  if [[ -n "${field}" ]] && ps_hidden "${file}" "${field}"; then
    return 0                               # (hidden in PhotoShell: empty)
  fi
  if ps_is_raw "${file}" && side="$(ps_sidecar_of "${file}")"; then
    value="$(exiftool -q -q -s3 -sep "${sep}" "-${side_tag}" "${side}" 2>/dev/null || true)"
    if [[ -n "${value//[[:space:]]/}" ]]; then
      printf '%s' "${value}"
      return 0
    fi
  fi
  exiftool -q -q -s3 -sep "${sep}" "-${tag}" "${file}" 2>/dev/null || true
}

# ps_hidden FILE FIELD: whether FIELD is "Hidden in PhotoShell" for FILE
# (Protect RAW originals' markers, scripts/lib/raw_protect.py). Quick when the
# folder has no markers, or none for FILE.
ps_hidden() {
  local file="$1" field="$2" dir name
  dir="$(dirname -- "${file}")"
  name="$(basename -- "${file}")"
  local journals=0
  compgen -G "${dir}/.photoshell/pending/*.json" >/dev/null 2>&1 && journals=1
  [[ -f "${dir}/.photoshell/hidden.json" || "${journals}" -eq 1 ]] || return 1
  if [[ "${name}" != *'"'* && "${name}" != *'\'* && "${journals}" -eq 0 ]]; then
    grep -qF "\"${name}\": {" "${dir}/.photoshell/hidden.json" 2>/dev/null || return 1
  fi
  python3 -I "${_PS_LIB_DIR}/raw_protect.py" hidden "${file}" "${field}" >/dev/null 2>&1
}

# The field a sidecar tag holds (raw_protect.py's names), or nothing
_ps_field_of_tag() {
  case "$1" in
    XMP-dc:Description) echo caption ;;
    XMP-photoshop:Headline) echo headline ;;
    XMP-dc:Subject) echo keywords ;;
    XMP-xmp:Rating) echo rating ;;
    XMP-exif:GPSLatitude|XMP-exif:GPSLongitude) echo gps ;;
    XMP-photoshop:City) echo city ;;
    XMP-photoshop:State) echo state ;;
    XMP-photoshop:Country) echo country ;;
    XMP-dc:Rights) echo copyright ;;
    XMP-dc:Creator) echo creator ;;
    XMP-photoshop:Credit) echo credit ;;
    XMP-dc:Title) echo title ;;
    XMP-photoshop:Source) echo source ;;
    XMP-iptcCore:CreatorContactInfo) echo creator_contact ;;
    XMP-iptcCore:AltTextAccessibility) echo alt_text ;;
    XMP-iptcCore:Location) echo sublocation ;;
  esac
}

# A field's tags: "SIDECAR_TAG SOURCE_TAG..." (the last source the RAW has wins)
_ps_sidecar_twins() {
  case "$1" in
    caption) echo "XMP-dc:Description XMP-dc:Description IPTC:Caption-Abstract" ;;
    headline) echo "XMP-photoshop:Headline XMP-photoshop:Headline IPTC:Headline" ;;
    keywords) echo "XMP-dc:Subject XMP-dc:Subject IPTC:Keywords" ;;
    rating) echo "XMP-xmp:Rating XMP-xmp:Rating" ;;
    gps) echo "XMP-exif:GPSLatitude XMP-exif:GPSLatitude Composite:GPSLatitude"
         echo "XMP-exif:GPSLongitude XMP-exif:GPSLongitude Composite:GPSLongitude" ;;
    city) echo "XMP-photoshop:City XMP-photoshop:City IPTC:City" ;;
    state) echo "XMP-photoshop:State XMP-photoshop:State IPTC:Province-State" ;;
    country) echo "XMP-photoshop:Country XMP-photoshop:Country IPTC:Country-PrimaryLocationName" ;;
    copyright) echo "XMP-dc:Rights XMP-dc:Rights EXIF:Copyright IPTC:CopyrightNotice" ;;
    creator) echo "XMP-dc:Creator XMP-dc:Creator EXIF:Artist IPTC:By-line" ;;
    credit) echo "XMP-photoshop:Credit XMP-photoshop:Credit IPTC:Credit" ;;
  esac
}

# ps_sidecar_sync FILE FIELD...: after a step wrote FIELDs of the RAW FILE in
# place, its existing sidecar gets the same values (a field the RAW no longer
# has is removed there), so what PhotoShell shows, what Lightroom imports and
# what the step did agree. Fields: caption headline keywords rating gps city
# state country copyright creator credit. No sidecar, or not a RAW: nothing
# (steps never create one). Everything else in the sidecar is kept.
ps_sidecar_sync() {
  local file="$1" side field dst src srcs_line
  shift
  ps_is_raw "${file}" || return 0
  side="$(ps_sidecar_of "${file}")" || return 0
  local -a clear=() copy=() srcs=()
  for field in "$@"; do
    while read -r dst srcs_line; do
      [[ -n "${dst}" ]] || continue
      clear+=("-${dst}=")
      read -r -a srcs <<< "${srcs_line}"
      for src in "${srcs[@]}"; do
        copy+=("-${dst}<${src}")
      done
    done < <(_ps_sidecar_twins "${field}")
  done
  [[ "${#copy[@]}" -gt 0 ]] || return 0
  exiftool -q -q -overwrite_original "${clear[@]}" -tagsFromFile "${file}" "${copy[@]}" "${side}" >/dev/null 2>&1
}

# Protect RAW originals (scripts/lib/raw_protect.py), for the batch steps:
#   target="$(ps_write_begin FILE)" || ...   the file a step writes into: FILE
#       itself, or for a protected RAW a metadata-only shadow (.exv) of it as
#       PhotoShell shows it; 4 when refused (the reason on stderr)
#   ps_write_commit FILE TARGET FIELD...     after the step's write: FILE itself
#       → its sidecar follows as before (ps_sidecar_sync); a shadow → what
#       changed goes to the sidecar (a cleared value the RAW holds is hidden in
#       PhotoShell), the shadow is removed; prints "skipped FIELD" for a field
#       with no sidecar twin (usercomment, imagedescription)
#   ps_refuse_check LISTFILE                 @@refused lines for the camera
#       files the write rule refuses; 4 when there are any
_ps_is_camera_file() {
  local ext="${1##*.}"
  ps_is_raw "$1" || [[ "${ext,,}" == "dng" ]]
}

ps_write_begin() {
  local file="$1"
  if ! _ps_is_camera_file "${file}" && ! ps_is_raw "${file}"; then
    printf '%s' "${file}"
    return 0
  fi
  python3 -I "${_PS_LIB_DIR}/raw_protect.py" begin "${file}" | tr -d '\n'
  return "${PIPESTATUS[0]}"
}

ps_write_commit() {
  local file="$1" target="$2"
  shift 2
  if [[ "${target}" == "${file}" ]]; then
    ps_sidecar_sync "${file}" "$@" || true
    if [[ -f "$(dirname -- "${file}")/.photoshell/hidden.json" ]]; then
      python3 -I "${_PS_LIB_DIR}/raw_protect.py" written "${file}" "$@" || true
    fi
    return 0
  fi
  python3 -I "${_PS_LIB_DIR}/raw_protect.py" commit-shadow "${file}" "${target}" "$@"
}

# ps_write_abort FILE TARGET: a step's write failed: the shadow (if any) goes
ps_write_abort() {
  local file="$1" target="$2"
  [[ "${target}" != "${file}" && "$(basename -- "$(dirname -- "${target}")")" == ps-shadow-* ]] || return 0
  rm -rf -- "$(dirname -- "${target}")"
}

# ps_preserve_name FILE: before a rename, FILE's name (without extension) as
# XMP-xmpMM:PreservedFileName: in the file, or for a protected camera file in
# its sidecar (skipped, with a line, where none may be written)
ps_preserve_name() {
  local file="$1" kind
  kind="$(ps_write_kind "${file}")"
  case "${kind}" in
    sidecar) python3 -I "${_PS_LIB_DIR}/raw_protect.py" preserve-name "${file}" >/dev/null 2>&1 || true ;;
    refuse) echo "NOTE $(basename -- "${file}"): its old name isn't recorded (Protect RAW originals)" ;;
    *) exiftool -P -overwrite_original_in_place \
         '-XMP-xmpMM:PreservedFileName<${filename;s/\.[^.]*$//}' "${file}" >/dev/null 2>&1 || true ;;
  esac
}

# ps_write_kind FILE: where a step's write of FILE goes: file, sidecar or refuse
ps_write_kind() {
  if [[ "${PHOTOSHELL_RAW_PROTECT:-}" == "0" ]] || ! _ps_is_camera_file "$1"; then
    echo file
    return 0
  fi
  python3 -I "${_PS_LIB_DIR}/raw_protect.py" kind "$1" 2>/dev/null || echo refuse
}

ps_refuse_check() {
  python3 -I "${_PS_LIB_DIR}/raw_protect.py" check --files-from "$1"
}

# ps_refuse_gate ARRAY_NAME [DRY_RUN]: before a step's first write, the camera
# files in the array (paths) that Protect RAW originals refuses. None: 0. Some:
# a "REFUSED name: reason" line and an @@refused line each, then 4 — or, in a
# dry run or with PHOTOSHELL_RAW_LEAVE_OUT=1 (the web UI's "Leave these out and
# run"), they are taken out of the array and the step goes on with the rest.
# ps_refuse_gate_file LISTFILE [DRY_RUN]: the same over a ps_discover_files list
# (rewritten without the files left out; PS_FOUND updated)
ps_refuse_gate_file() {
  local list="$1" dry="${2:-0}" rc=0
  local -a _ps_gate_list=()
  mapfile -t _ps_gate_list < "${list}"
  ps_refuse_gate _ps_gate_list "${dry}" || rc=$?
  [[ "${rc}" -eq 0 ]] || return "${rc}"
  printf '%s\n' "${_ps_gate_list[@]+"${_ps_gate_list[@]}"}" | grep -v '^$' > "${list}" || true
  PS_FOUND="${#_ps_gate_list[@]}"
}

ps_refuse_gate() {
  local -n _ps_gate_files="$1"
  local dry="${2:-0}" mode="${3:-}" f any=0 list out rc=0 line
  [[ "${PHOTOSHELL_RAW_PROTECT:-}" == "0" ]] && return 0
  for f in "${_ps_gate_files[@]+"${_ps_gate_files[@]}"}"; do
    if _ps_is_camera_file "${f}"; then any=1; break; fi
  done
  [[ "${any}" -eq 1 ]] || return 0
  list="$(mktemp)"
  printf '%s\n' "${_ps_gate_files[@]}" > "${list}"
  out="$(python3 -I "${_PS_LIB_DIR}/raw_protect.py" check ${mode:+"${mode}"} --files-from "${list}")" || rc=$?
  rm -f "${list}"
  [[ "${rc}" -eq 0 ]] && return 0
  if [[ "${rc}" -ne 4 ]]; then
    echo "Error: couldn't check which camera files may be changed (Protect RAW originals)" >&2
    return 1
  fi
  local -A refused=()
  while IFS= read -r line; do
    [[ "${line}" == "@@refused "* ]] || continue
    f="$(jq -r '.given // .file' <<< "${line#@@refused }")"
    refused["${f}"]=1
    printf 'REFUSED %s: %s\n' "$(basename -- "${f}")" "$(jq -r '.reason' <<< "${line#@@refused }")"
    printf '%s\n' "${line}"
  done <<< "${out}"
  if [[ "${dry}" -eq 1 || "${PHOTOSHELL_RAW_LEAVE_OUT:-}" == "1" ]]; then
    local -a kept=()
    for f in "${_ps_gate_files[@]}"; do
      [[ -n "${refused[${f}]:-}" ]] || kept+=("${f}")
    done
    _ps_gate_files=("${kept[@]+"${kept[@]}"}")
    echo "Left out ${#refused[@]} protected camera file(s)."
    return 0
  fi
  echo "Nothing written: ${#refused[@]} camera file(s) are protected (Protect RAW originals)." >&2
  return 4
}

# ps_clear_gps FILE: remove FILE's GPS coordinates (EXIF and XMP).
ps_clear_gps() {
  exiftool -q -q -overwrite_original -GPS:GPSLatitude= -GPS:GPSLatitudeRef= -GPS:GPSLongitude= \
    -GPS:GPSLongitudeRef= -XMP:GPSLatitude= -XMP:GPSLongitude= "$1" >/dev/null 2>&1 \
    || exiftool -q -q -m -overwrite_original -XMP:GPSLatitude= -XMP:GPSLongitude= "$1" >/dev/null 2>&1
}

# ps_plan_args FILE ARGS...: one plan line per exiftool "-TAG=VALUE" argument
# (an empty VALUE plans a deletion). Other arguments (options, "-TAG<SRC"
# copies, "+=" or "-=" edits, -codedcharacterset) are ignored.
ps_plan_args() {
  _ps_machine_lines || return 0
  local file="$1" arg tag value
  shift
  for arg in "$@"; do
    [[ "${arg}" == -?*=* ]] || continue
    tag="${arg%%=*}"
    tag="${tag#-}"
    value="${arg#*=}"
    [[ "${tag}" == *[\<\>+-] || "${tag,,}" == "codedcharacterset" ]] && continue
    if [[ -z "${value}" ]]; then
      ps_plan_delete "${file}" "${tag}"
    else
      ps_plan "${file}" "${tag}" "${value}"
    fi
  done
}

ps_renamed() {
  _ps_machine_lines || return 0
  printf '@@rename {"from":%s,"to":%s}\n' \
    "$(_ps_json_str "$(ps_abspath "$1")")" "$(_ps_json_str "$(ps_abspath "$2")")"
}

# ---------------------------------------------------------------------------
# Metadata writes
#   ps_iptc_utf8 FILE             recode existing IPTC to UTF-8 (no-op if already)
#   ps_exiftool_write FILE ARGS   IPTC-aware write: recode, then write with
#                                 CodedCharacterSet=UTF8; one retry with -m.
#                                 Use it for writes that touch IPTC; pure EXIF or
#                                 XMP writes can call exiftool directly.
# ---------------------------------------------------------------------------

# Without the recode, Latin-1 values written by older versions or other tools
# (a copyright sign, accented names) would be relabelled as UTF-8 and garbled.
ps_iptc_utf8() {
  local file="$1"
  [[ "$(exiftool -s3 -IPTC:CodedCharacterSet "${file}" 2>/dev/null)" == "UTF8" ]] && return 0
  exiftool -q -q -m -overwrite_original -tagsfromfile @ -iptc:all -codedcharacterset=utf8 \
    "${file}" >/dev/null 2>&1
}

ps_exiftool_write() {
  local file="$1"
  shift
  ps_iptc_utf8 "${file}" || return 1
  exiftool -q -q -overwrite_original -codedcharacterset=utf8 "$@" "${file}" >/dev/null 2>&1 \
    && return 0
  exiftool -q -q -m -overwrite_original -codedcharacterset=utf8 "$@" "${file}" >/dev/null 2>&1
}

# ---------------------------------------------------------------------------
# Geocod.io lookups with a local cache, and the offline places (below)
#   ps_geocode_reverse LAT LON   prints the address
#   ps_geocode_forward QUERY     prints "lat lng accuracy" (and the place found)
#   Return: 0 found, 1 nothing there, 2 request failed, 3 no place source.
#   Cache: $PHOTOSHELL_CACHE_DIR (default ~/.cache/photoshell), tab-separated;
#   PHOTOSHELL_GEOCODE_CACHE=0 disables it. Failed requests are never cached.
# ---------------------------------------------------------------------------

PS_GEOCODIO_BASE="https://api.geocod.io/v1.7"
PS_CACHE_DIR="${PHOTOSHELL_CACHE_DIR:-${XDG_CACHE_HOME:-${HOME}/.cache}/photoshell}"

# Prints the API key; fails when it is unset or the documentation placeholder.
_ps_geocodio_key() {
  local key="${GEOCODIO_API_KEY:-}"
  [[ -z "${key}" || "${key}" == *geocod.io* || "${key}" == *"Get your"* ]] && return 1
  printf '%s' "${key}"
}

_ps_cache_enabled() { [[ "${PHOTOSHELL_GEOCODE_CACHE:-1}" != "0" ]]; }

# Prints the cached value for KEY (possibly empty = "nothing there").
# Lines are "key<TAB>value<TAB>epoch" (1.8.0 wrote "key<TAB>value"); the last
# match wins. A found value never expires; a "nothing there" entry counts
# for PS_CACHE_NONE_MAX_AGE seconds (180 days), and one without a time is
# treated as expired. The key goes through ENVIRON so backslashes stay literal.
PS_CACHE_NONE_MAX_AGE=$((180 * 86400))
_ps_cache_get() {
  local file="$1" key="$2" now
  [[ -f "${file}" ]] || return 1
  printf -v now '%(%s)T' -1
  PS_CACHE_KEY="${key}" PS_NOW="${now}" PS_MAX_AGE="${PS_CACHE_NONE_MAX_AGE}" LC_ALL=C awk -F'\t' '
    BEGIN { k = ENVIRON["PS_CACHE_KEY"]; now = ENVIRON["PS_NOW"] + 0; max = ENVIRON["PS_MAX_AGE"] + 0 }
    (NF == 2 || NF == 3) && $1 == k {
      if ($2 != "") { v = $2; found = 1 }
      else if (NF == 3 && $3 ~ /^[0-9]+$/ && now - $3 <= max) { v = ""; found = 1 }
      else { found = 0 }
    }
    END { if (!found) exit 1; printf "%s", v }' "${file}"
}

_ps_cache_put() {
  local file="$1" key="$2" value="$3" now
  value="${value//[$'\t\r\n']/ }"
  printf -v now '%(%s)T' -1
  mkdir -p "$(dirname "${file}")" 2>/dev/null || return 0
  printf '%s\t%s\t%s\n' "${key}" "${value}" "${now}" >> "${file}" 2>/dev/null || true
}

# ---------------------------------------------------------------------------
# Place names: Geocod.io, and the offline places (GeoNames, downloaded from
# Settings › Places into $PHOTOSHELL_DATA_DIR/geonames). PHOTOSHELL_PLACES:
# "auto" (default: Geocod.io, offline when it has no key, fails or finds
# nothing) or "offline" (offline only). Offline answers are never cached, so
# a key added later gets Geocod.io's precise address.
# ---------------------------------------------------------------------------

_ps_places_dir() { printf '%s/geonames' "${PHOTOSHELL_DATA_DIR:-${HOME}/.local/share/photoshell}"; }
_ps_offline_places() { [[ -f "$(_ps_places_dir)/index.json" ]] && command -v python3 >/dev/null 2>&1; }
_ps_geonames() { python3 -I "${_PS_LIB_DIR}/geonames.py" "$@"; }
_ps_offline_only() { [[ "${PHOTOSHELL_PLACES:-auto}" == "offline" ]]; }

# ps_geocode_reverse LAT LON: prints the place at LAT LON ("Lewes, DE 19958",
# or offline "Lewes, DE, USA"). Returns 0 found, 1 nothing there, 2 request
# failed, 3 no place source (no key, no offline places).
ps_geocode_reverse() {
  local lat="$1" lon="$2" address rc=3 orc=0
  local number='^-?[0-9]+([.][0-9]+)?$'
  # Empty or non-numeric coordinates: nothing to look up (and nothing to cache)
  [[ "${lat}" =~ ${number} && "${lon}" =~ ${number} ]] || return 1
  if ! _ps_offline_only; then
    rc=0
    address="$(_ps_geocodio_reverse "${lat}" "${lon}")" || rc=$?
    if [[ "${rc}" -eq 0 ]]; then
      printf '%s\n' "${address}"
      return 0
    fi
  fi
  _ps_offline_places || return "${rc}"
  address="$(_ps_geonames reverse "$(_ps_places_dir)" "${lat}" "${lon}" 2>/dev/null)" || orc=$?
  if [[ "${orc}" -eq 0 && -n "${address}" ]]; then
    printf '%s\n' "${address}"
    return 0
  fi
  # nothing offline: "nothing there", unless Geocod.io couldn't be asked (a retry may find it)
  if [[ "${orc}" -eq 1 ]]; then
    [[ "${rc}" -eq 2 ]] && return 2
    return 1
  fi
  return "${rc}"
}

_ps_geocodio_reverse() {
  local lat="$1" lon="$2" api_key key response address query
  local cache="${PS_CACHE_DIR}/geocode-reverse.tsv"
  api_key="$(_ps_geocodio_key)" || return 3
  # ~11 m precision: nearby photos share one lookup
  key="$(LC_ALL=C printf '%.4f,%.4f' "${lat}" "${lon}" 2>/dev/null)" || return 1
  if _ps_cache_enabled && address="$(_ps_cache_get "${cache}" "${key}")"; then
    [[ -n "${address}" ]] || return 1
    printf '%s\n' "${address}"
    return 0
  fi
  # Retry once with one decimal less when there is no address at full precision
  for query in "${key}" "$(LC_ALL=C printf '%.3f,%.3f' "${lat}" "${lon}")"; do
    response="$(curl -sS --fail --max-time 15 \
      "${PS_GEOCODIO_BASE}/reverse?q=${query}&api_key=${api_key}&limit=1")" || return 2
    address="$(printf '%s' "${response}" | jq -r '.results[0].formatted_address // empty')" \
      || return 2
    [[ -n "${address}" ]] && break
  done
  _ps_cache_enabled && _ps_cache_put "${cache}" "${key}" "${address}"
  [[ -n "${address}" ]] || return 1
  printf '%s\n' "${address}"
}

# ps_geocode_forward QUERY: prints "LAT LNG ACCURACY", then (when known) a
# second line naming the place found and its source ("Zürich, Zürich,
# Switzerland (offline places)"), so a namesake shows. A query naming a
# country other than the US or Canada goes to the offline places first
# (Geocod.io would answer with a US namesake). Returns as ps_geocode_reverse.
ps_geocode_forward() {
  local query="$1" result rc=3 orc=1 first=0
  if _ps_offline_only; then
    first=1
  elif _ps_offline_places && _ps_geonames foreign "${query}" "$(_ps_places_dir)" >/dev/null 2>&1; then
    first=1
  fi
  if [[ "${first}" -eq 1 ]] && _ps_offline_places; then
    orc=0
    result="$(_ps_offline_forward "${query}")" || orc=$?
    if [[ "${orc}" -eq 0 ]]; then
      printf '%s\n' "${result}"
      return 0
    fi
  fi
  if _ps_offline_only; then
    [[ "${orc}" -eq 1 ]] && _ps_offline_places && return 1
    return 3
  fi
  rc=0
  result="$(_ps_geocodio_forward "${query}")" || rc=$?
  if [[ "${rc}" -eq 0 ]]; then
    printf '%s\n' "${result}"
    return 0
  fi
  if [[ "${first}" -eq 0 ]] && _ps_offline_places; then
    orc=0
    result="$(_ps_offline_forward "${query}")" || orc=$?
    if [[ "${orc}" -eq 0 ]]; then
      printf '%s\n' "${result}"
      return 0
    fi
  fi
  [[ "${orc}" -eq 1 ]] && _ps_offline_places && [[ "${rc}" -ne 2 ]] && return 1
  return "${rc}"
}

_ps_offline_forward() {
  local out line coords="" label="" note=""
  out="$(_ps_geonames forward "$(_ps_places_dir)" "$1" 2>&1)" || return $?
  while IFS= read -r line; do
    if [[ "${line}" == *$'\t'* ]]; then
      coords="${line%%$'\t'*}"
      label="${line#*$'\t'}"
    elif [[ "${line}" == *"places named"* ]]; then
      note="; the biggest of ${line##*, of }"
    fi
  done <<< "${out}"
  [[ -n "${coords}" ]] || return 1
  printf '%s\n%s (offline places%s)\n' "${coords}" "${label}" "${note}"
}

_ps_geocodio_forward() {
  local query="$1" api_key key encoded response result
  local cache="${PS_CACHE_DIR}/geocode-forward.tsv"
  api_key="$(_ps_geocodio_key)" || return 3
  key="${query,,}"
  key="${key//[$'\t\r\n']/ }"
  if ! { _ps_cache_enabled && result="$(_ps_cache_get "${cache}" "${key}")"; }; then
    encoded="$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "${query}")" \
      || return 2
    response="$(curl -sS --fail --max-time 20 \
      "${PS_GEOCODIO_BASE}/geocode?q=${encoded}&api_key=${api_key}&limit=1")" || return 2
    # "LAT LNG ACCURACY ADDRESS..." (cached as one line)
    result="$(printf '%s' "${response}" | python3 -c '
import json, sys
results = json.load(sys.stdin).get("results") or []
if results:
    r = results[0]
    address = " ".join(str(r.get("formatted_address") or "").split())
    print(("%s %s %s %s" % (r["location"]["lat"], r["location"]["lng"], r.get("accuracy_type", "unknown"),
                            address)).strip())
')" || return 2
    _ps_cache_enabled && _ps_cache_put "${cache}" "${key}" "${result}"
  fi
  [[ -n "${result}" ]] || return 1
  local lat lng accuracy address
  read -r lat lng accuracy address <<< "${result}"
  printf '%s %s %s\n' "${lat}" "${lng}" "${accuracy}"
  [[ -n "${address}" ]] && printf '%s (Geocod.io)\n' "${address}"
  return 0
}
