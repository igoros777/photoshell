#!/usr/bin/env bash
# ----------------------------------------------------------------------------
# Move rejected shots out of a shoot, to <root>/_rejects/<the same path>.
#
# A shot is a RAW and its JPG (and the RAW's XMP sidecar); it moves whole or
# not at all. Nothing is overwritten and nothing is deleted. The web UI's Cull
# runs this as its "Move rejects" step, so every move is a recorded run that
# Runs › Undo moves back.
# ----------------------------------------------------------------------------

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

usage() {
  cat <<EOF
Usage:
  ${SCRIPT_NAME} --root DIR --shots-from FILE [--files-from LIST] [-n]

Purpose:
  Move each shot listed in FILE to DIR/_rejects/, keeping its path below DIR
  (DIR/originals/.../jpg/DSC_1.JPG goes to DIR/_rejects/originals/.../jpg/DSC_1.JPG).
  A RAW's XMP sidecar (DSC_1.xmp) moves with it. A shot moves whole or not
  at all: if any of its files can't be moved, the ones already moved go back.

Options:
  --root DIR          The shoot (or folder) the shots are in; _rejects/ is made in it
  --shots-from FILE   One shot per line: its files' paths, separated by a TAB
  --files-from LIST   Only shots whose files are all listed in LIST (one path per line)
  -n, --dry-run       Show what would move; move nothing
  -h, --help          Show this help

A shot isn't moved (and is reported) when a file is missing or outside DIR,
when it's already in _rejects/, or when a name it needs in _rejects/ is taken.

Exit codes:
  0  every shot was moved
  1  usage error
  3  some shots weren't moved (see the [FAIL] lines)
EOF
}

ROOT=""
SHOTS=""
LIST=""
DRY=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --root) [[ $# -ge 2 ]] || ps_die "--root needs a folder"; ROOT="$2"; shift 2 ;;
    --shots-from) [[ $# -ge 2 ]] || ps_die "--shots-from needs a file"; SHOTS="$2"; shift 2 ;;
    --files-from) [[ $# -ge 2 ]] || ps_die "--files-from needs a file"; LIST="$2"; shift 2 ;;
    -n|--dry-run) DRY=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; ps_die "unknown option: $1" ;;
  esac
done
[[ -n "${ROOT}" ]] || { usage >&2; ps_die "--root is required"; }
[[ -n "${SHOTS}" ]] || { usage >&2; ps_die "--shots-from is required"; }
[[ -d "${ROOT}" ]] || ps_die "not a folder: ${ROOT}"
[[ -f "${SHOTS}" ]] || ps_die "can't read ${SHOTS}"
[[ -z "${LIST}" || -f "${LIST}" ]] || ps_die "can't read ${LIST}"
ROOT="$(cd -- "${ROOT}" && pwd -P)"
REJECTS="${ROOT}/_rejects"

declare -A LISTED=()
if [[ -n "${LIST}" ]]; then
  while IFS= read -r line || [[ -n "${line}" ]]; do
    [[ -n "${line}" ]] && LISTED["$(realpath -m -- "${line}")"]=1
  done < "${LIST}"
fi

STOP=0
trap 'STOP=1' TERM INT

MOVED_FROM=()
MOVED_TO=()

# Puts back what this shot moved so far (the newest first), reporting each move back.
roll_back() {
  local i
  for ((i = ${#MOVED_TO[@]} - 1; i >= 0; i--)); do
    if mv -- "${MOVED_TO[i]}" "${MOVED_FROM[i]}"; then
      ps_renamed "${MOVED_TO[i]}" "${MOVED_FROM[i]}"
    else
      printf '[FAIL] %s could not be moved back from %s\n' "${MOVED_FROM[i]#"${ROOT}"/}" "${MOVED_TO[i]#"${ROOT}"/}"
    fi
  done
}

fail_shot() {
  printf '[FAIL] %s not moved: %s\n' "$1" "$2"
  ps_fail
}

move_shot() {
  local line="$1" files=() srcs=() dsts=() f real rel dst side i
  IFS=$'\t' read -r -a files <<< "${line}"
  local label="${files[0]##*/}"
  for f in "${files[@]}"; do
    [[ -n "${f}" ]] || continue
    if [[ ! -f "${f}" ]]; then
      fail_shot "${label}" "${f##*/} is missing"
      return 0
    fi
    real="$(realpath -- "${f}")"
    if [[ "${real}" != "${ROOT}/"* ]]; then
      fail_shot "${label}" "${f##*/} is outside ${ROOT}"
      return 0
    fi
    rel="${real#"${ROOT}"/}"
    if [[ "${rel}" == _rejects/* || "${rel,,}" == _rejects/* ]]; then
      fail_shot "${label}" "${rel} is already in _rejects"
      return 0
    fi
    if [[ -n "${LIST}" && -z "${LISTED[${real}]:-}" ]]; then
      fail_shot "${label}" "${f##*/} wasn't selected with the rest of the shot"
      return 0
    fi
    srcs+=("${real}")
    dsts+=("${REJECTS}/${rel}")
    if ps_is_raw "${real}" && side="$(ps_sidecar_of "${real}")"; then
      srcs+=("${side}")
      dsts+=("${REJECTS}/${side#"${ROOT}"/}")
    fi
  done
  [[ ${#srcs[@]} -gt 0 ]] || return 0
  for dst in "${dsts[@]}"; do
    if [[ -e "${dst}" || -L "${dst}" ]]; then
      fail_shot "${label}" "${dst#"${REJECTS}"/} is already taken in _rejects"
      return 0
    fi
  done
  if [[ "${DRY}" -eq 1 ]]; then
    for i in "${!srcs[@]}"; do
      printf 'Would move %s -> _rejects/%s\n' "${srcs[i]#"${ROOT}"/}" "${dsts[i]#"${REJECTS}"/}"
      ps_renamed "${srcs[i]}" "${dsts[i]}"
    done
    ps_ok
    return 0
  fi
  MOVED_FROM=()
  MOVED_TO=()
  for i in "${!srcs[@]}"; do
    if ! mkdir -p -- "${dsts[i]%/*}" || [[ -e "${dsts[i]}" ]] || ! mv -- "${srcs[i]}" "${dsts[i]}"; then
      roll_back
      fail_shot "${label}" "${srcs[i]##*/} couldn't be moved to _rejects (the shot was put back)"
      return 0
    fi
    MOVED_FROM+=("${srcs[i]}")
    MOVED_TO+=("${dsts[i]}")
    ps_renamed "${srcs[i]}" "${dsts[i]}"
  done
  # (their "Hidden in PhotoShell" markers go with them: Protect RAW originals)
  for i in "${!MOVED_FROM[@]}"; do
    if [[ -f "$(dirname -- "${MOVED_FROM[i]}")/.photoshell/hidden.json" ]]; then
      python3 -I "${_PS_LIB_DIR}/raw_protect.py" rename "${MOVED_FROM[i]}" "${MOVED_TO[i]}" || true
    fi
  done
  printf 'Moved %s -> _rejects/ (%d file%s)\n' "${label}" "${#srcs[@]}" "$([[ ${#srcs[@]} -eq 1 ]] && echo "" || echo s)"
  ps_ok
}

mapfile -t LINES < <(grep -v '^[[:space:]]*$' "${SHOTS}" || true)
N=${#LINES[@]}
I=0
for line in "${LINES[@]}"; do
  if [[ "${STOP}" -eq 1 ]]; then
    printf 'Stopped: %d of %d shots done; the rest stay where they are\n' "${I}" "${N}"
    exit 143
  fi
  I=$((I + 1))
  first="${line%%$'\t'*}"
  ps_progress "${I}" "${N}" "${first}"
  move_shot "${line}"
done

printf '\n%d shot(s) %s, %d not moved\n' "${PS_OK}" "$([[ "${DRY}" -eq 1 ]] && echo "would move" || echo moved)" "${PS_FAILED}"
ps_exit_status
