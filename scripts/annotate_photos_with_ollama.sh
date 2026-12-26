#!/usr/bin/env bash
#
#                                      |
#                                  ___/"\___
#                          __________/ o \__________
#                            (I) (G) \___/ (O) (R)
#                                Igor Oseledko
#                               igor@igoros.com
#                                 2026-02-19
# ----------------------------------------------------------------------------
# Generate photo metadata with Ollama using one of three workflows:
#   1) Description workflow: replace EXIF ImageDescription and IPTC Caption-Abstract
#   2) Keywords workflow: populate IPTC Keywords only when currently empty
#   3) Headline workflow: populate IPTC Headline only when currently empty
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
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SOURCE_DIR="."
RECURSIVE=0
MODEL="gemma3:27b"
SINGLE_FILE=""
LIST_FILE=""
WORKFLOW="description"
WORKFLOW_EXPLICIT=0
SELECTED_PROMPT_ID=""
LIST_PROMPTS_ONLY=0
PRINT_PROMPT=0         # --print-prompt: print the prompt this run would use, and exit
PROMPT_FILE_OVERRIDE=""
OVERWRITE=0
SUGGEST=0              # --suggest: print @@suggest lines (the web UI's inbox), write nothing
EXCLUDE_FROM=""        # --exclude-from FILE: leave the listed photos out
PROMPT_LABEL="default" # which prompt the text came from (for the inbox)
DRY_RUN=0
OK_COUNT=0
SKIPPED_COUNT=0
FAILED=0
STAGE_DIR=""

DESCRIPTION_DEFAULT_PROMPT_TEXT="Provide a concise description about the scene and photographic aspects. Include some details about the photo's location: LOCATION. Do not include any formatting or commentary."
KEYWORDS_DEFAULT_PROMPT_TEXT="Generate 8 to 15 concise, search-friendly keywords for this photo. Focus on subject, scene type, location, lighting, weather, mood, and photographic technique. Incorporate the location naturally: LOCATION. Return keywords only as a comma-separated list. No numbering, quotes, or commentary."
HEADLINE_DEFAULT_PROMPT_TEXT="Write a short, punchy headline (8 words max) for this photo. Capture the essence of the scene in the style of a newspaper photo caption. Location context: LOCATION. Return only the headline text — no quotes, no commentary."
DESCRIPTION_PROMPT_FILE_DEFAULT="${SCRIPT_DIR}/annotate_photos_with_ollama.prompts.txt"
KEYWORDS_PROMPT_FILE_DEFAULT="${SCRIPT_DIR}/annotate_photos_with_ollama.keywords.prompts.txt"
HEADLINE_PROMPT_FILE_DEFAULT="${SCRIPT_DIR}/annotate_photos_with_ollama.headline.prompts.txt"
LOCATION_PLACEHOLDER="LOCATION"
LOCATION_FALLBACK_TEXT="not available"

WORKFLOW_LABEL="description"
DEFAULT_PROMPT_TEXT="${DESCRIPTION_DEFAULT_PROMPT_TEXT}"
PROMPT_TEXT="${DEFAULT_PROMPT_TEXT}"
PROMPT_FILE="${DESCRIPTION_PROMPT_FILE_DEFAULT}"

declare -a IMAGE_FILES=()
declare -a PROMPT_IDS=()
declare -a PROMPT_VALUES=()
declare -a GENERATED_KEYWORDS=()

usage() {
  cat <<EOF
Usage:
  ${SCRIPT_NAME} [options] [DIRECTORY]

Purpose:
  Find image files (directory scan, single file, or list file) and, for each file:
    1) Run one workflow at a time (description or keywords)
    2) Description workflow (default):
       - Generate concise technical description with Ollama
       - Replace EXIF ImageDescription and IPTC Caption-Abstract
       - Leave EXIF UserComment unchanged
    3) Keywords workflow (--keywords):
       - Skip files with populated IPTC Keywords
       - Generate keywords with Ollama
       - Populate IPTC Keywords when empty
    4) Headline workflow (--headline):
       - Skip files with populated IPTC Headline
       - Generate a short headline with Ollama
       - Populate IPTC Headline when empty

Options:
  -r, --recursive            Include subfolders
      --no-recursive         Current folder only (default)
  -f, --file FILE            Process exactly one image file
  -n, --dry-run              Show what would be annotated; no model calls, no writes
      --files-from FILE      Same as --list
      --suggest              Don't write: print each result as a suggestion for
                             PhotoShell's AI inbox (@@suggest lines, with the
                             field's current value). Photos whose field is
                             already filled are asked about too.
      --exclude-from FILE    Leave out the photos listed in FILE (one path a line)
      --overwrite            Replace existing values (default: skip files that
                             already have a caption, keywords or headline)
  -l, --list FILE            Read image paths from a text file (one per line)
  -m, --model NAME           Ollama model (default: ${MODEL})
      --description          Use description workflow (default)
      --keywords             Use keywords workflow
      --headline             Use headline workflow
  -p, --prompt-id ID         Use prompt ID from active workflow prompt file
                             (0 = built-in fallback)
      --list-prompts         List prompts from active workflow prompt file and exit
      --print-prompt         Print the prompt this run would use, and exit
      --prompt-file FILE     Prompt file path for active workflow
                             (default description: ${DESCRIPTION_PROMPT_FILE_DEFAULT})
                             (default keywords:    ${KEYWORDS_PROMPT_FILE_DEFAULT})
  -h, --help                 Show this help

Prompt file format:
  One prompt per line: <integer>|<prompt text>
  Example: 1|Describe the image...

Examples:
  ${SCRIPT_NAME}
  ${SCRIPT_NAME} -r
  ${SCRIPT_NAME} -r /photos/session42
  ${SCRIPT_NAME} -f /photos/session42/img001.cr3
  ${SCRIPT_NAME} -l /photos/batch_file_list.txt
  ${SCRIPT_NAME} --list-prompts
  ${SCRIPT_NAME} --prompt-id 1 -r /photos/session42
  ${SCRIPT_NAME} --keywords --prompt-id 1 -r /photos/session42
  ${SCRIPT_NAME} -m gemma3:12b /photos
EOF
}

die() {
  echo "Error: $*" >&2
  exit 1
}

log() {
  # (--print-prompt: stdout is the prompt alone)
  if [[ "${PRINT_PROMPT:-0}" -eq 1 ]]; then
    echo "$*" >&2
  else
    echo "$*"
  fi
}

warn() {
  echo "Warning: $*" >&2
}

trim_text() {
  local value="$1"
  value="$(printf '%s' "${value}" | tr '\r\n\t' '   ' | sed -E 's/[[:cntrl:]]//g; s/[[:space:]]+/ /g; s/^[[:space:]]+//; s/[[:space:]]+$//')"
  printf '%s' "${value}"
}

trim_edges() {
  local value="$1"
  value="$(printf '%s' "${value}" | sed -E 's/^[[:space:]]+//; s/[[:space:]]+$//')"
  printf '%s' "${value}"
}

set_workflow_from_flag() {
  local requested="$1"
  if [[ "${WORKFLOW_EXPLICIT}" -eq 1 && "${WORKFLOW}" != "${requested}" ]]; then
    die "--description and --keywords cannot be used together"
  fi
  WORKFLOW="${requested}"
  WORKFLOW_EXPLICIT=1
}

select_workflow_settings() {
  case "${WORKFLOW}" in
    description)
      WORKFLOW_LABEL="description"
      DEFAULT_PROMPT_TEXT="${DESCRIPTION_DEFAULT_PROMPT_TEXT}"
      PROMPT_FILE="${DESCRIPTION_PROMPT_FILE_DEFAULT}"
      ;;
    keywords)
      WORKFLOW_LABEL="keywords"
      DEFAULT_PROMPT_TEXT="${KEYWORDS_DEFAULT_PROMPT_TEXT}"
      PROMPT_FILE="${KEYWORDS_PROMPT_FILE_DEFAULT}"
      ;;
    headline)
      WORKFLOW_LABEL="headline"
      DEFAULT_PROMPT_TEXT="${HEADLINE_DEFAULT_PROMPT_TEXT}"
      PROMPT_FILE="${HEADLINE_PROMPT_FILE_DEFAULT}"
      ;;
    *)
      die "unsupported workflow: ${WORKFLOW}"
      ;;
  esac

  if [[ -n "${PROMPT_FILE_OVERRIDE}" ]]; then
    PROMPT_FILE="${PROMPT_FILE_OVERRIDE}"
  fi

  PROMPT_TEXT="${DEFAULT_PROMPT_TEXT}"
}

load_prompts_file() {
  local file="$1"
  local line trimmed prompt_id prompt_value idx replaced

  PROMPT_IDS=()
  PROMPT_VALUES=()

  [[ -f "${file}" ]] || return 1

  while IFS= read -r line || [[ -n "${line}" ]]; do
    line="${line%$'\r'}"
    trimmed="$(trim_edges "${line}")"

    [[ -z "${trimmed}" ]] && continue
    [[ "${trimmed}" == \#* ]] && continue

    if [[ "${trimmed}" =~ ^([0-9]+)[[:space:]]*\|[[:space:]]*(.+)$ ]]; then
      prompt_id="${BASH_REMATCH[1]}"
      prompt_value="$(trim_text "${BASH_REMATCH[2]}")"
      [[ -z "${prompt_value}" ]] && continue

      replaced=0
      for idx in "${!PROMPT_IDS[@]}"; do
        if [[ "${PROMPT_IDS[$idx]}" == "${prompt_id}" ]]; then
          PROMPT_VALUES[$idx]="${prompt_value}"
          replaced=1
          break
        fi
      done

      if [[ "${replaced}" -eq 0 ]]; then
        PROMPT_IDS+=("${prompt_id}")
        PROMPT_VALUES+=("${prompt_value}")
      fi
    else
      warn "ignoring invalid prompt entry in ${file}: ${trimmed}"
    fi
  done < "${file}"

  [[ "${#PROMPT_IDS[@]}" -gt 0 ]] || return 2
}

find_prompt_text_by_id() {
  local wanted_id="$1"
  local idx

  for idx in "${!PROMPT_IDS[@]}"; do
    if [[ "${PROMPT_IDS[$idx]}" == "${wanted_id}" ]]; then
      printf '%s' "${PROMPT_VALUES[$idx]}"
      return 0
    fi
  done

  return 1
}

list_available_prompts() {
  local idx
  log "Prompt file (${WORKFLOW_LABEL} workflow): ${PROMPT_FILE}"
  for idx in "${!PROMPT_IDS[@]}"; do
    log "  ${PROMPT_IDS[$idx]} | ${PROMPT_VALUES[$idx]}"
  done
  log "  0 | ${DEFAULT_PROMPT_TEXT} (built-in fallback)"
}

configure_prompt() {
  local load_status=0
  local selected_prompt=""

  if load_prompts_file "${PROMPT_FILE}"; then
    load_status=0
  else
    load_status=$?
  fi

  if [[ "${LIST_PROMPTS_ONLY}" -eq 1 ]]; then
    if [[ "${load_status}" -ne 0 ]]; then
      die "prompt file not found or has no valid prompts: ${PROMPT_FILE}"
    fi
    list_available_prompts
    exit 0
  fi

  [[ -n "${PROMPT_FILE_OVERRIDE}" ]] && PROMPT_LABEL="custom"
  if [[ -z "${SELECTED_PROMPT_ID}" ]]; then
    if [[ "${load_status}" -eq 0 ]]; then
      log "Prompt file detected for ${WORKFLOW_LABEL} workflow: ${PROMPT_FILE} (use --list-prompts or --prompt-id ID)"
    fi
    PROMPT_TEXT="${DEFAULT_PROMPT_TEXT}"
    return 0
  fi

  if [[ "${SELECTED_PROMPT_ID}" == "0" ]]; then
    PROMPT_TEXT="${DEFAULT_PROMPT_TEXT}"
    PROMPT_LABEL="0"
    log "Using built-in fallback prompt (ID 0) for ${WORKFLOW_LABEL} workflow"
    return 0
  fi

  if [[ "${load_status}" -ne 0 ]]; then
    warn "prompt file not found or has no valid prompts; using built-in fallback prompt"
    PROMPT_TEXT="${DEFAULT_PROMPT_TEXT}"
    return 0
  fi

  if selected_prompt="$(find_prompt_text_by_id "${SELECTED_PROMPT_ID}")"; then
    PROMPT_TEXT="${selected_prompt}"
    [[ -n "${PROMPT_FILE_OVERRIDE}" ]] && PROMPT_LABEL="custom ${SELECTED_PROMPT_ID}" || PROMPT_LABEL="${SELECTED_PROMPT_ID}"
    log "Using prompt ID ${SELECTED_PROMPT_ID} from ${PROMPT_FILE}"
  else
    warn "prompt ID ${SELECTED_PROMPT_ID} not found in ${PROMPT_FILE}; using built-in fallback prompt"
    PROMPT_TEXT="${DEFAULT_PROMPT_TEXT}"
  fi
}

# A cloud model (cloud:<provider>/<model>) is asked through lib/cloud_ai.py,
# with the plan, cache and key PhotoShell's web UI gives the run.
CLOUD_AI="$(cd "$(dirname "${_ps_self}")" && pwd)/lib/cloud_ai.py"
is_cloud_model() { [[ "${MODEL}" == cloud:* ]]; }

cloud_field() {
  case "${WORKFLOW}" in
    description) printf 'caption' ;;
    *) printf '%s' "${WORKFLOW}" ;;
  esac
}

check_requirements() {
  command -v find >/dev/null 2>&1 || die "find is required but not found in PATH"
  if [[ "${DRY_RUN}" -eq 0 ]] && ! is_cloud_model; then
    command -v ollama >/dev/null 2>&1 || die "ollama is required but not found in PATH"
  fi
  if [[ "${DRY_RUN}" -eq 0 ]] && is_cloud_model && [[ ! -f "${PHOTOSHELL_AI_PLAN:-}" ]]; then
    die "${MODEL} runs from PhotoShell's web UI (the run's plan and key come from there)"
  fi
  command -v exiftool >/dev/null 2>&1 || die "exiftool is required but not found in PATH"
}

is_supported_image_file() {
  local file="$1"
  local lower
  lower="$(printf '%s' "${file}" | tr '[:upper:]' '[:lower:]')"

  case "${lower}" in
    *.jpg|*.jpeg|*.jpe|*.png|*.tif|*.tiff|*.heic|*.heif|*.webp|*.bmp|*.gif|*.dng|*.arw|*.cr2|*.cr3|*.nef|*.nrw|*.orf|*.raf|*.rw2|*.pef|*.srw|*.x3f)
      return 0
      ;;
    *)
      return 1
      ;;
  esac
}

collect_images_from_directory() {
  local -a find_args=()

  find_args=("${SOURCE_DIR}")
  if [[ "${RECURSIVE}" -eq 0 ]]; then
    find_args+=(-maxdepth 1)
  else
    local -a prune=()
    mapfile -d '' -t prune < <(ps_originals_prune_args "${SOURCE_DIR}")
    find_args+=("${prune[@]}")
  fi

  # .photoshell holds run records and kept Sync exports: never photos to process
  find_args+=(
    -name .photoshell -prune -o
    -type f
    \(
      -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.jpe' -o
      -iname '*.png' -o -iname '*.tif' -o -iname '*.tiff' -o
      -iname '*.heic' -o -iname '*.heif' -o -iname '*.webp' -o
      -iname '*.bmp' -o -iname '*.gif' -o -iname '*.dng' -o
      -iname '*.arw' -o -iname '*.cr2' -o -iname '*.cr3' -o
      -iname '*.nef' -o -iname '*.nrw' -o -iname '*.orf' -o
      -iname '*.raf' -o -iname '*.rw2' -o -iname '*.pef' -o
      -iname '*.srw' -o -iname '*.x3f'
    \)
    -print0
  )

  mapfile -d '' -t IMAGE_FILES < <(find "${find_args[@]}" | LC_ALL=C sort -z)

  if [[ "${#IMAGE_FILES[@]}" -eq 0 ]]; then
    die "no supported image files found in ${SOURCE_DIR}"
  fi
}

collect_images_from_single_file() {
  if [[ ! -f "${SINGLE_FILE}" ]]; then
    die "file does not exist: ${SINGLE_FILE}"
  fi

  if ! is_supported_image_file "${SINGLE_FILE}"; then
    die "unsupported image format for --file: ${SINGLE_FILE}"
  fi

  IMAGE_FILES=("${SINGLE_FILE}")
}

collect_images_from_list_file() {
  local list_tmp
  list_tmp="$(mktemp)"
  ps_discover_files "${list_tmp}" "." "${PS_PHOTO_TYPES}" 0 "${LIST_FILE}"
  mapfile -t IMAGE_FILES < "${list_tmp}"
  rm -f "${list_tmp}"
  if [[ "${#IMAGE_FILES[@]}" -eq 0 && "${PS_FAILED}" -eq 0 ]]; then
    die "no supported image files found in list: ${LIST_FILE}"
  fi
}

read_exif_user_comment() {
  local file="$1"
  local value

  if ! value="$(exiftool -s3 "-EXIF:UserComment" "${file}" 2>/dev/null)"; then
    return 1
  fi

  value="$(trim_text "${value}")"
  [[ -n "${value}" ]] || return 1
  printf '%s' "${value}"
}

extract_location_from_user_comment() {
  local file="$1"
  local user_comment location_value

  if ! user_comment="$(read_exif_user_comment "${file}")"; then
    return 1
  fi

  location_value="${user_comment##*|}"
  location_value="$(trim_edges "${location_value}")"
  [[ -n "${location_value}" ]] || return 1
  printf '%s' "${location_value}"
}

# The place of FILE's GPS position from the shared reverse geocoder, or nothing
gps_place() {
  local file="$1" out lat="" lon=""
  out="$(exiftool -q -q -n -s3 -GPSLatitude -GPSLongitude "${file}" 2>/dev/null)" || return 0
  { IFS= read -r lat; IFS= read -r lon; } <<< "${out}" || true
  [[ -n "${lat}" && -n "${lon}" ]] || return 0
  ps_geocode_reverse "${lat}" "${lon}" 2>/dev/null || true
}

render_prompt_for_file() {
  local file="$1"
  # Accept optional pre-read user_comment to avoid redundant exiftool calls
  local cached_comment="${2:-}"
  local rendered_prompt location_value user_comment

  rendered_prompt="${PROMPT_TEXT}"
  if [[ "${rendered_prompt}" == *"${LOCATION_PLACEHOLDER}"* || "${WORKFLOW}" == "keywords" ]]; then
    # Use cached UserComment if provided, otherwise read it once
    if [[ -n "${cached_comment}" ]]; then
      user_comment="${cached_comment}"
    else
      user_comment="$(read_exif_user_comment "${file}" 2>/dev/null)" || user_comment=""
    fi

    # Extract location from the cached user comment
    if [[ -n "${user_comment}" ]]; then
      location_value="${user_comment##*|}"
      location_value="$(trim_edges "${location_value}")"
    fi
    # no photo summary: its GPS through the reverse geocoder (Geocod.io or the offline places)
    [[ -z "${location_value:-}" ]] && location_value="$(gps_place "${file}")"
    [[ -z "${location_value:-}" ]] && location_value="${LOCATION_FALLBACK_TEXT}"
    # The ollama CLI attaches the first "/...jpg" span it finds in the prompt;
    # a "/" in the location would start that span inside the text.
    location_value="${location_value//\// - }"

    if [[ "${rendered_prompt}" == *"${LOCATION_PLACEHOLDER}"* ]]; then
      rendered_prompt="${rendered_prompt//${LOCATION_PLACEHOLDER}/${location_value}}"
    elif [[ "${WORKFLOW}" == "keywords" ]]; then
      rendered_prompt="${rendered_prompt} Use this location context: ${location_value}."
    fi
  fi

  printf '%s' "${rendered_prompt}"
}

# Per-run directory for images handed to the model (removed on exit).
init_stage_dir() {
  STAGE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/photoshell-annotate.XXXXXX")" \
    || die "cannot create a temporary directory"
  trap 'rm -rf "${STAGE_DIR}"' EXIT
}

# Print the path of an image the ollama CLI will actually attach.
# The CLI only attaches paths ending in jpg/jpeg/png/webp and breaks on
# spaces, so every image is staged under STAGE_DIR with a plain name:
# supported formats as a symlink, anything else (RAW, HEIC, TIFF...) as the
# embedded JPEG preview or an ImageMagick conversion. Returns 1 if none works.
stage_model_image() {
  local file="$1"
  local lower ext abs staged tag
  local -a im=(convert)
  command -v magick >/dev/null 2>&1 && im=(magick)

  lower="$(printf '%s' "${file}" | tr '[:upper:]' '[:lower:]')"
  case "${lower}" in
    *.jpg|*.jpeg|*.png|*.webp)
      ext="${lower##*.}"
      abs="$(cd "$(dirname "${file}")" && pwd)/$(basename "${file}")"
      staged="${STAGE_DIR}/img_${BASHPID}.${ext}"
      ln -sf "${abs}" "${staged}" || return 1
      printf '%s' "${staged}"
      return 0
      ;;
  esac

  staged="${STAGE_DIR}/img_${BASHPID}.jpg"
  for tag in JpgFromRaw PreviewImage OtherImage; do
    if exiftool -b "-${tag}" "${file}" > "${staged}" 2>/dev/null && [[ -s "${staged}" ]]; then
      printf '%s' "${staged}"
      return 0
    fi
  done
  if "${im[@]}" "${file}[0]" -auto-orient -resize '2048x2048>' "${staged}" >/dev/null 2>&1 \
     && [[ -s "${staged}" ]]; then
    printf '%s' "${staged}"
    return 0
  fi
  rm -f "${staged}"
  return 1
}

generate_model_output() {
  local file="$1"
  # Accept optional pre-read user_comment to avoid redundant exiftool calls
  local cached_comment="${2:-}"
  local output rendered_prompt staged

  if is_cloud_model; then
    # (asked during the prefetch, all fields in one request; asked now when it failed then)
    "${PHOTOSHELL_PYTHON:-python3}" "${CLOUD_AI}" get --plan "${PHOTOSHELL_AI_PLAN}" \
      --cache "${PHOTOSHELL_AI_CACHE}" --file "${file}" --field "$(cloud_field)"
    return
  fi

  rendered_prompt="$(render_prompt_for_file "${file}" "${cached_comment}")"

  if ! staged="$(stage_model_image "${file}")"; then
    warn "cannot prepare an image the model can read from ${file}"
    return 1
  fi

  if ! output="$(ollama run "${MODEL}" --nowordwrap "${rendered_prompt}" "${staged}" 2>/dev/null | sed 's/\x1b\[[0-9;]*[a-zA-Z]//g')"; then
    rm -f "${staged}"
    return 1
  fi
  rm -f "${staged}"

  output="$(trim_text "${output}")"
  [[ -n "${output}" ]] || return 1
  printf '%s' "${output}"
}

append_description_metadata() {
  local photo="$1"
  local description="$2"
  local file

  # (a protected RAW: its shadow, then its sidecar: Protect RAW originals, common.sh)
  file="$(ps_write_begin "${photo}")" || return 1
  ps_iptc_utf8 "${file}" || { ps_write_abort "${photo}" "${file}"; return 1; }

  # Write AI description to IPTC only.  EXIF:ImageDescription is reserved
  # for the technical photo summary (written by extract_photo_summary.sh).
  if ! exiftool -overwrite_original -codedcharacterset=utf8 \
    "-IPTC:Caption-Abstract=${description}" \
    "${file}" >/dev/null 2>&1; then
    # Fallback for multi-segment EXIF
    exiftool -m -overwrite_original -codedcharacterset=utf8 \
      "-IPTC:Caption-Abstract=${description}" \
      "${file}" >/dev/null 2>&1 || { ps_write_abort "${photo}" "${file}"; return 1; }
  fi
  ps_write_commit "${photo}" "${file}" caption >/dev/null
}

read_existing_iptc_caption() {
  local file="$1"
  local value

  # (a RAW's sidecar caption counts: common.sh)
  value="$(ps_value_of "${file}" "IPTC:Caption-Abstract" "XMP-dc:Description")"

  value="$(trim_text "${value}")"
  printf '%s' "${value}"
}

read_existing_iptc_keywords() {
  local file="$1"
  local value

  value="$(ps_value_of "${file}" "IPTC:Keywords" "XMP-dc:Subject" ", ")"

  value="$(trim_text "${value}")"
  printf '%s' "${value}"
}

split_keywords_from_output() {
  local output="$1"
  local token cleaned normalized seen

  GENERATED_KEYWORDS=()
  seen="|"

  while IFS= read -r token || [[ -n "${token}" ]]; do
    cleaned="$(trim_edges "${token}")"
    cleaned="$(printf '%s' "${cleaned}" | sed -E 's/^[-*]+[[:space:]]*//; s/^[0-9]+[.)][[:space:]]*//')"
    cleaned="${cleaned#\"}"
    cleaned="${cleaned%\"}"
    cleaned="$(trim_edges "${cleaned}")"
    [[ -z "${cleaned}" ]] && continue

    normalized="$(printf '%s' "${cleaned}" | tr '[:upper:]' '[:lower:]')"
    if [[ "${seen}" == *"|${normalized}|"* ]]; then
      continue
    fi

    seen="${seen}${normalized}|"
    GENERATED_KEYWORDS+=("${cleaned}")
  done < <(
    printf '%s' "${output}" \
      | tr '\r' '\n' \
      | sed -E 's/[|;]/,/g' \
      | tr ',' '\n'
  )

  [[ "${#GENERATED_KEYWORDS[@]}" -gt 0 ]]
}

append_keywords_metadata() {
  local file="$1"
  shift
  local -a keywords=("$@")
  local -a exif_args=()
  local keyword

  [[ "${#keywords[@]}" -gt 0 ]] || return 1
  # (a protected RAW: its shadow, then its sidecar: Protect RAW originals, common.sh)
  local photo="${file}"
  file="$(ps_write_begin "${photo}")" || return 1
  ps_iptc_utf8 "${file}" || { ps_write_abort "${photo}" "${file}"; return 1; }

  # Repeating -IPTC:Keywords=VALUE replaces the list ("=" then "+=" would
  # append to the existing keywords).
  exif_args=(-overwrite_original -codedcharacterset=utf8)
  for keyword in "${keywords[@]}"; do
    exif_args+=("-IPTC:Keywords=${keyword}")
  done
  exif_args+=("${file}")

  if ! exiftool "${exif_args[@]}" >/dev/null 2>&1; then
    # Fallback with -m for multi-segment EXIF files
    exif_args[0]="-m"
    exiftool -overwrite_original "${exif_args[@]}" >/dev/null 2>&1 || { ps_write_abort "${photo}" "${file}"; return 1; }
  fi
  ps_write_commit "${photo}" "${file}" keywords >/dev/null
}

# The tag each workflow writes (for the UI preview's @@plan lines)
workflow_tag() {
  case "${WORKFLOW}" in
    keywords) echo "IPTC:Keywords" ;;
    headline) echo "IPTC:Headline" ;;
    *) echo "IPTC:Caption-Abstract" ;;
  esac
}

workflow_field_label() {
  case "${WORKFLOW}" in
    keywords) echo "IPTC Keywords" ;;
    headline) echo "IPTC Headline" ;;
    *) echo "IPTC Caption-Abstract" ;;
  esac
}

process_description_workflow() {
  local file total idx base description cached_comment existing_caption
  total="${#IMAGE_FILES[@]}"
  idx=0

  for file in "${IMAGE_FILES[@]}"; do
    idx=$((idx + 1))
    base="$(basename "${file}")"
    log "[${idx}/${total}] ${base}"
    ps_progress "${idx}" "${total}" "${file}"

    if [[ "${OVERWRITE}" -eq 0 || "${SUGGEST}" -eq 1 ]]; then
      if ! existing_caption="$(read_existing_iptc_caption "${file}")"; then
        warn "skipping ${file}: failed to read IPTC Caption-Abstract"
        FAILED=$((FAILED + 1))
        continue
      fi
      if [[ -n "${existing_caption}" && "${SUGGEST}" -eq 0 ]]; then
        log "  skipped: IPTC Caption-Abstract already populated (use --overwrite to replace)"
        SKIPPED_COUNT=$((SKIPPED_COUNT + 1))
        continue
      fi
    fi

    if [[ "${DRY_RUN}" -eq 1 ]]; then
      log "  PLAN  ${base}: would write $(workflow_field_label)"
      ps_plan_ai "${file}" "$(workflow_tag)"
      OK_COUNT=$((OK_COUNT + 1))
      continue
    fi

    # Cache UserComment once per file to avoid redundant exiftool calls
    cached_comment="$(read_exif_user_comment "${file}" 2>/dev/null)" || cached_comment=""

    if ! description="$(generate_model_output "${file}" "${cached_comment}")"; then
      warn "skipping ${file}: failed to get description from ollama"
      FAILED=$((FAILED + 1))
      continue
    fi

    if [[ "${SUGGEST}" -eq 1 ]]; then
      ps_suggest "${file}" caption "${description}" "${existing_caption:-}" "${MODEL}" "${PROMPT_LABEL}"
      OK_COUNT=$((OK_COUNT + 1))
      log "  suggested a caption (sent to the inbox; the photo is unchanged)"
      continue
    fi

    if ! append_description_metadata "${file}" "${description}"; then
      warn "failed to write metadata for ${file}"
      FAILED=$((FAILED + 1))
      continue
    fi

    OK_COUNT=$((OK_COUNT + 1))
    log "  wrote IPTC Caption-Abstract"
  done
}

process_keywords_workflow() {
  local file total idx base output existing_keywords cached_comment
  total="${#IMAGE_FILES[@]}"
  idx=0

  for file in "${IMAGE_FILES[@]}"; do
    idx=$((idx + 1))
    base="$(basename "${file}")"
    log "[${idx}/${total}] ${base}"
    ps_progress "${idx}" "${total}" "${file}"

    if ! existing_keywords="$(read_existing_iptc_keywords "${file}")"; then
      warn "skipping ${file}: failed to read IPTC Keywords"
      FAILED=$((FAILED + 1))
      continue
    fi

    if [[ -n "${existing_keywords}" && "${OVERWRITE}" -eq 0 && "${SUGGEST}" -eq 0 ]]; then
      log "  skipped: IPTC Keywords already populated (use --overwrite to replace)"
      SKIPPED_COUNT=$((SKIPPED_COUNT + 1))
      continue
    fi

    if [[ "${DRY_RUN}" -eq 1 ]]; then
      log "  PLAN  ${base}: would write $(workflow_field_label)"
      ps_plan_ai "${file}" "$(workflow_tag)"
      OK_COUNT=$((OK_COUNT + 1))
      continue
    fi

    # Cache UserComment once per file to avoid redundant exiftool calls
    cached_comment="$(read_exif_user_comment "${file}" 2>/dev/null)" || cached_comment=""

    if ! output="$(generate_model_output "${file}" "${cached_comment}")"; then
      warn "skipping ${file}: failed to get keywords from ollama"
      FAILED=$((FAILED + 1))
      continue
    fi

    if ! split_keywords_from_output "${output}"; then
      warn "skipping ${file}: ollama returned no valid keywords"
      FAILED=$((FAILED + 1))
      continue
    fi

    if [[ "${SUGGEST}" -eq 1 ]]; then
      local joined
      joined="$(printf '%s, ' "${GENERATED_KEYWORDS[@]}")"
      ps_suggest "${file}" keywords "${joined%, }" "${existing_keywords}" "${MODEL}" "${PROMPT_LABEL}"
      OK_COUNT=$((OK_COUNT + 1))
      log "  suggested ${#GENERATED_KEYWORDS[@]} keyword(s) (sent to the inbox; the photo is unchanged)"
      continue
    fi

    if ! append_keywords_metadata "${file}" "${GENERATED_KEYWORDS[@]}"; then
      warn "failed to write IPTC Keywords for ${file}"
      FAILED=$((FAILED + 1))
      continue
    fi

    OK_COUNT=$((OK_COUNT + 1))
    log "  populated IPTC Keywords with ${#GENERATED_KEYWORDS[@]} keyword(s)"
  done
}

read_existing_iptc_headline() {
  local file="$1"
  local value

  value="$(ps_value_of "${file}" "IPTC:Headline" "XMP-photoshop:Headline")"

  value="$(trim_text "${value}")"
  printf '%s' "${value}"
}

append_headline_metadata() {
  local photo="$1"
  local headline="$2"
  local file

  # (a protected RAW: its shadow, then its sidecar: Protect RAW originals, common.sh)
  file="$(ps_write_begin "${photo}")" || return 1
  ps_iptc_utf8 "${file}" || { ps_write_abort "${photo}" "${file}"; return 1; }

  if ! exiftool -overwrite_original -codedcharacterset=utf8 \
    "-IPTC:Headline=${headline}" \
    "${file}" >/dev/null 2>&1; then
    # Fallback for multi-segment EXIF
    exiftool -m -overwrite_original -codedcharacterset=utf8 \
      "-IPTC:Headline=${headline}" \
      "-XMP:Headline=${headline}" \
      "${file}" >/dev/null 2>&1 || { ps_write_abort "${photo}" "${file}"; return 1; }
  fi
  ps_write_commit "${photo}" "${file}" headline >/dev/null
}

process_headline_workflow() {
  local file total idx base headline existing_headline cached_comment
  total="${#IMAGE_FILES[@]}"
  idx=0

  for file in "${IMAGE_FILES[@]}"; do
    idx=$((idx + 1))
    base="$(basename "${file}")"
    log "[${idx}/${total}] ${base}"
    ps_progress "${idx}" "${total}" "${file}"

    if ! existing_headline="$(read_existing_iptc_headline "${file}")"; then
      warn "skipping ${file}: failed to read IPTC Headline"
      FAILED=$((FAILED + 1))
      continue
    fi

    if [[ -n "${existing_headline}" && "${OVERWRITE}" -eq 0 && "${SUGGEST}" -eq 0 ]]; then
      log "  skipped: IPTC Headline already populated (use --overwrite to replace)"
      SKIPPED_COUNT=$((SKIPPED_COUNT + 1))
      continue
    fi

    if [[ "${DRY_RUN}" -eq 1 ]]; then
      log "  PLAN  ${base}: would write $(workflow_field_label)"
      ps_plan_ai "${file}" "$(workflow_tag)"
      OK_COUNT=$((OK_COUNT + 1))
      continue
    fi

    # Cache UserComment once per file to avoid redundant exiftool calls
    cached_comment="$(read_exif_user_comment "${file}" 2>/dev/null)" || cached_comment=""

    if ! headline="$(generate_model_output "${file}" "${cached_comment}")"; then
      warn "skipping ${file}: failed to get headline from ollama"
      FAILED=$((FAILED + 1))
      continue
    fi

    if [[ "${SUGGEST}" -eq 1 ]]; then
      ps_suggest "${file}" headline "${headline}" "${existing_headline}" "${MODEL}" "${PROMPT_LABEL}"
      OK_COUNT=$((OK_COUNT + 1))
      log "  suggested a headline (sent to the inbox; the photo is unchanged)"
      continue
    fi

    if ! append_headline_metadata "${file}" "${headline}"; then
      warn "failed to write IPTC Headline for ${file}"
      FAILED=$((FAILED + 1))
      continue
    fi

    OK_COUNT=$((OK_COUNT + 1))
    log "  populated IPTC Headline"
  done
}

process_images() {
  case "${WORKFLOW}" in
    description)
      process_description_workflow
      ;;
    keywords)
      process_keywords_workflow
      ;;
    headline)
      process_headline_workflow
      ;;
    *)
      die "unsupported workflow: ${WORKFLOW}"
      ;;
  esac
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -r|--recursive)
      RECURSIVE=1
      shift
      ;;
    --no-recursive)
      RECURSIVE=0
      shift
      ;;
    -n|--dry-run)
      DRY_RUN=1
      shift
      ;;
    --overwrite)
      OVERWRITE=1
      shift
      ;;
    --suggest)
      SUGGEST=1
      shift
      ;;
    --exclude-from)
      [[ $# -lt 2 ]] && die "missing value for $1"
      EXCLUDE_FROM="$2"
      shift 2
      ;;
    -f|--file)
      [[ $# -lt 2 ]] && die "missing value for $1"
      SINGLE_FILE="$2"
      shift 2
      ;;
    -l|--list|--files-from)
      [[ $# -lt 2 ]] && die "missing value for $1"
      LIST_FILE="$2"
      shift 2
      ;;
    -m|--model)
      [[ $# -lt 2 ]] && die "missing value for $1"
      MODEL="$2"
      shift 2
      ;;
    --description)
      set_workflow_from_flag "description"
      shift
      ;;
    --keywords)
      set_workflow_from_flag "keywords"
      shift
      ;;
    --headline)
      set_workflow_from_flag "headline"
      shift
      ;;
    -p|--prompt-id)
      [[ $# -lt 2 ]] && die "missing value for $1"
      SELECTED_PROMPT_ID="$2"
      shift 2
      ;;
    --list-prompts)
      LIST_PROMPTS_ONLY=1
      shift
      ;;
    --print-prompt)
      PRINT_PROMPT=1
      shift
      ;;
    --prompt-file)
      [[ $# -lt 2 ]] && die "missing value for $1"
      PROMPT_FILE_OVERRIDE="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      die "unknown option: $1"
      ;;
    *)
      if [[ "${SOURCE_DIR}" != "." ]]; then
        die "only one DIRECTORY argument is supported"
      fi
      SOURCE_DIR="$1"
      shift
      ;;
  esac
done

if [[ -n "${SELECTED_PROMPT_ID}" && ! "${SELECTED_PROMPT_ID}" =~ ^[0-9]+$ ]]; then
  die "prompt ID must be a non-negative integer: ${SELECTED_PROMPT_ID}"
fi

select_workflow_settings

configure_prompt
if [[ "${PRINT_PROMPT}" -eq 1 ]]; then
  printf '%s\n' "${PROMPT_TEXT}"
  exit 0
fi

check_requirements

if [[ -n "${SINGLE_FILE}" && -n "${LIST_FILE}" ]]; then
  die "--file and --list cannot be used together"
fi

if [[ -n "${SINGLE_FILE}" || -n "${LIST_FILE}" ]]; then
  [[ "${SOURCE_DIR}" == "." ]] || die "DIRECTORY argument cannot be used with --file or --list"
fi

if [[ -n "${SINGLE_FILE}" ]]; then
  if [[ "${RECURSIVE}" -eq 1 ]]; then
    warn "--recursive is ignored when --file is used"
  fi
  log "Using single image file: ${SINGLE_FILE}"
  collect_images_from_single_file
elif [[ -n "${LIST_FILE}" ]]; then
  if [[ "${RECURSIVE}" -eq 1 ]]; then
    warn "--recursive is ignored when --list is used"
  fi
  log "Reading image list from: ${LIST_FILE}"
  collect_images_from_list_file
else
  [[ -d "${SOURCE_DIR}" ]] || die "source directory does not exist: ${SOURCE_DIR}"
  log "Scanning for image files in: ${SOURCE_DIR}"
  collect_images_from_directory
fi

if [[ -n "${EXCLUDE_FROM}" ]]; then
  [[ -f "${EXCLUDE_FROM}" ]] || die "--exclude-from: no such file: ${EXCLUDE_FROM}"
  declare -A _excluded=()
  while IFS= read -r _line || [[ -n "${_line}" ]]; do
    [[ -n "${_line}" ]] && _excluded["$(ps_abspath "${_line}")"]=1
  done < "${EXCLUDE_FROM}"
  _kept=()
  for _f in "${IMAGE_FILES[@]}"; do
    [[ -n "${_excluded[$(ps_abspath "${_f}")]+_}" ]] || _kept+=("${_f}")
  done
  if [[ "${#_kept[@]}" -lt "${#IMAGE_FILES[@]}" ]]; then
    log "Leaving out $(( ${#IMAGE_FILES[@]} - ${#_kept[@]} )) listed photo(s) (--exclude-from)"
  fi
  IMAGE_FILES=("${_kept[@]+"${_kept[@]}"}")
fi
# Protect RAW originals: refused camera files stop the step before its first write (suggestions write nothing)
if [[ "${SUGGEST}" -eq 0 ]]; then
  ps_refuse_gate IMAGE_FILES "${DRY_RUN}" || exit $?
fi
log "Found ${#IMAGE_FILES[@]} image(s)"
log "Model: ${MODEL}"
log "Workflow: ${WORKFLOW_LABEL}"

if [[ "${DRY_RUN}" -eq 1 ]]; then
  log "Dry run: no model calls, nothing written"
elif [[ "${SUGGEST}" -eq 1 ]]; then
  log "Suggestions only: the model's text goes to the AI inbox; no photo is written"
fi
# A cloud model: every photo asked first, a few at a time, all the run's fields
# in one request; the loop below then takes each answer from the cache.
cloud_prefetch() {
  is_cloud_model || return 0
  [[ "${DRY_RUN}" -eq 0 && "${#IMAGE_FILES[@]}" -gt 0 ]] || return 0
  local list rc=0
  list="$(mktemp)"
  printf '%s\n' "${IMAGE_FILES[@]}" > "${list}"
  "${PHOTOSHELL_PYTHON:-python3}" "${CLOUD_AI}" prefetch --plan "${PHOTOSHELL_AI_PLAN}" \
    --cache "${PHOTOSHELL_AI_CACHE}" --files-from "${list}" || rc=$?
  rm -f "${list}"
  case "${rc}" in
    0|3) return 0 ;;                  # (3: the photos that failed are asked again below)
    143) exit 143 ;;
    *) die "${MODEL} couldn't be asked (see above)" ;;
  esac
}

init_stage_dir
cloud_prefetch
process_images
FAILED=$((FAILED + PS_FAILED))

if [[ "${DRY_RUN}" -eq 1 ]]; then
  log "Done. planned=${OK_COUNT} skipped=${SKIPPED_COUNT} failed=${FAILED}"
else
  log "Done. ok=${OK_COUNT} skipped=${SKIPPED_COUNT} failed=${FAILED}"
fi
if [[ "${FAILED}" -gt 0 ]]; then
  exit 3
fi
