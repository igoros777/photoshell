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
      [[ -z "${entry//[[:space:]]/}" || "${entry}" == \#* ]] && continue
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
