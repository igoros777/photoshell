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
    list_dir="$(cd "$(dirname "${list}")" && pwd)"
    while IFS= read -r entry || [[ -n "${entry}" ]]; do
      entry="${entry%$'\r'}"
      entry="${entry#"${entry%%[![:space:]]*}"}"   # trim leading whitespace
      entry="${entry%"${entry##*[![:space:]]}"}"   # trim trailing whitespace
      [[ -z "${entry}" || "${entry}" == \#* ]] && continue
      if [[ "${entry}" == /* ]]; then
        path="${entry}"
      else
        # Absolute paths keep names such as "-n.jpg" from reading as options
        path="${list_dir}/${entry}"
      fi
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

  [[ "${dir}" == -* ]] && dir="./${dir}"
  local -a find_args=("${dir}")
  [[ "${recursive}" -eq 1 ]] || find_args+=(-maxdepth 1)
  find_args+=(-type f)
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
    [[ "${#clause[@]}" -gt 0 ]] && find_args+=(\( "${clause[@]}" \))
  fi
  find "${find_args[@]}" 2>/dev/null | LC_ALL=C sort >> "${out}" || true
  PS_FOUND="$(wc -l < "${out}")"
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

ps_progress() {
  [[ "${PHOTOSHELL_PROGRESS:-}" == "1" ]] || return 0
  local name="${3##*/}"
  name="${name//\\/\\\\}"
  name="${name//\"/\\\"}"
  name="${name//[[:cntrl:]]/ }"
  printf '@@progress {"i":%d,"n":%d,"file":"%s"}\n' "$1" "$2" "${name}"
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
# Geocod.io lookups with a local cache
#   ps_geocode_reverse LAT LON   prints the address
#   ps_geocode_forward QUERY     prints "lat lng accuracy"
#   Return: 0 found, 1 nothing there, 2 request failed, 3 no API key.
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
# Only well-formed "key<TAB>value" lines count; the last match wins.
_ps_cache_get() {
  local file="$1" key="$2"
  [[ -f "${file}" ]] || return 1
  LC_ALL=C awk -F'\t' -v k="${key}" \
    'NF == 2 && $1 == k { v = $2; found = 1 } END { if (!found) exit 1; printf "%s", v }' "${file}"
}

_ps_cache_put() {
  local file="$1" key="$2" value="$3"
  value="${value//[$'\t\r\n']/ }"
  mkdir -p "$(dirname "${file}")" 2>/dev/null || return 0
  printf '%s\t%s\n' "${key}" "${value}" >> "${file}" 2>/dev/null || true
}

ps_geocode_reverse() {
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

ps_geocode_forward() {
  local query="$1" api_key key encoded response result
  local cache="${PS_CACHE_DIR}/geocode-forward.tsv"
  api_key="$(_ps_geocodio_key)" || return 3
  key="${query,,}"
  key="${key//[$'\t\r\n']/ }"
  if _ps_cache_enabled && result="$(_ps_cache_get "${cache}" "${key}")"; then
    [[ -n "${result}" ]] || return 1
    printf '%s\n' "${result}"
    return 0
  fi
  encoded="$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "${query}")" \
    || return 2
  response="$(curl -sS --fail --max-time 20 \
    "${PS_GEOCODIO_BASE}/geocode?q=${encoded}&api_key=${api_key}&limit=1")" || return 2
  result="$(printf '%s' "${response}" | python3 -c '
import json, sys
results = json.load(sys.stdin).get("results") or []
if results:
    r = results[0]
    print("%s %s %s" % (r["location"]["lat"], r["location"]["lng"], r.get("accuracy_type", "unknown")))
')" || return 2
  _ps_cache_enabled && _ps_cache_put "${cache}" "${key}" "${result}"
  [[ -n "${result}" ]] || return 1
  printf '%s\n' "${result}"
}
