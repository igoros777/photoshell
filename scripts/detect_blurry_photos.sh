#!/usr/bin/env bash
#
#                                      |
#                                  ___/"\___
#                          __________/ o \__________
#                            (I) (G) \___/ (O) (R)
#                                   Igor Os
#                              igor@igoros.com
#                                 2026-02-15
# ----------------------------------------------------------------------------
# Detect blurry photos in a directory using ImageMagick.
# ----------------------------------------------------------------------------
# Change Log:
# ****************************************************************************
# 2026-02-15	igor@igoros.com	Wrote this script
# 2026-02-15	igor@igoros.com	Added visual similarity scene split controls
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
ANALYZED_DIR="./analyzed"
SCENES_DIR="./scenes"
SELECTED_DIR="./selected"
TIME_GAP=5
WINDOW="5x5"
MODE="all"
DRY_RUN=0
CLEAN_OUTPUT=0
USE_VISUAL=1
VISUAL_THRESHOLD="0.10"
THUMB_SIZE=256
PARALLEL_JOBS=0  # 0 = auto: min(nproc, available memory / 768 MB)
SCORE_FAILURES=0  # images that could not be scored (unreadable/corrupt)
declare -A SCORE_FAILED_SEEN=()  # counted once even when both passes hit them
BLUR_MAX_EDGE=2048  # score on a copy no larger than this (bounded memory)

declare -a IMAGES=()
declare -a SCENE_DIRS=()
declare -A SCENE_IMAGES=()

IDENTIFY_CMD=()
CONVERT_CMD=()
COMPARE_CMD=()

usage() {
  cat <<EOF
Usage:
  ${SCRIPT_NAME} [options]

Purpose:
  Detect blur level in photo files using ImageMagick StandardDeviation.
  Can also split images into scenes by EXIF time gap plus visual-change
  analysis and select one sharpest image per scene.

  Supports JPG, JPEG, PNG, TIFF, HEIC, HEIF, WebP, and common RAW formats
  (DNG, NEF, CR2, CR3, ARW, ORF, RW2, SRW, RAF, PEF).

Modes:
  analyze   Score all images and copy to analyzed dir as <score>_<filename>
  select    Split into scenes, score each scene, copy best of each to selected
  all       Run analyze + select (default)

Options:
  -i, --input DIR            Input directory (default: .)
  --analyzed-dir DIR         Output dir for scored copies (default: ./analyzed)
  --scenes-dir DIR           Output dir for scenes (default: ./scenes)
  --selected-dir DIR         Output dir for chosen images (default: ./selected)
  -t, --time-gap SECONDS     New scene gap threshold (default: 5)
  --no-visual                Disable visual similarity checks for scene split
  --visual-threshold FLOAT   New-scene threshold for visual delta (default: 0.10)
  --thumb-size PX            Comparison thumbnail edge size (default: 256)
  -w, --window WxH           Statistic window size (default: 5x5)
  -m, --mode MODE            analyze | select | all (default: all)
  -j, --jobs N               Parallel workers (default: auto-detect nproc)
  --clean                    Remove output dirs before running
  -n, --dry-run              Print actions without writing files
      --types LIST           File types to score (comma-separated)
      --files-from FILE      Only the images listed in FILE (one per line)
  -h, --help                 Show this help

Examples:
  ${SCRIPT_NAME} --mode analyze
  ${SCRIPT_NAME} --mode select --time-gap 8
  ${SCRIPT_NAME} --mode select --time-gap 8 --visual-threshold 0.12
  ${SCRIPT_NAME} --mode all --input "./trip" --clean
EOF
}

die() {
  echo "Error: $*" >&2
  exit 1
}

log() {
  echo "$*"
}

prepare_dir() {
  local dir="$1"

  if [[ -z "${dir}" || "${dir}" == "/" || "${dir}" == "." ]]; then
    die "refusing to clean unsafe output path: ${dir}"
  fi

  if [[ "${CLEAN_OUTPUT}" -eq 1 ]]; then
    if [[ -d "${dir}" ]]; then
      if [[ "${DRY_RUN}" -eq 1 ]]; then
        log "[plan] rm -rf \"${dir}\""
      else
        rm -rf "${dir}"
      fi
    fi
    if [[ "${DRY_RUN}" -eq 1 ]]; then
      log "[plan] mkdir -p \"${dir}\""
      return 0
    fi
  fi

  if [[ -d "${dir}" ]]; then
    if find "${dir}" -mindepth 1 -print -quit | grep -q .; then
      die "output directory is not empty: ${dir} (use --clean to reset it)"
    fi
  else
    if [[ "${DRY_RUN}" -eq 1 ]]; then
      log "[plan] mkdir -p \"${dir}\""
    else
      mkdir -p "${dir}"
    fi
  fi
}

copy_file() {
  local src="$1"
  local dst="$2"
  local dst_dir

  dst_dir="$(dirname "${dst}")"
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    log "[plan] cp -p \"${src}\" \"${dst}\""
    return 0
  fi

  mkdir -p "${dst_dir}"
  cp -p "${src}" "${dst}"
}

detect_imagemagick() {
  if command -v magick >/dev/null 2>&1; then
    IDENTIFY_CMD=(magick identify)
    CONVERT_CMD=(magick)
    COMPARE_CMD=(magick compare)
    return 0
  fi

  if command -v identify >/dev/null 2>&1 && command -v convert >/dev/null 2>&1; then
    IDENTIFY_CMD=(identify)
    CONVERT_CMD=(convert)
    if command -v compare >/dev/null 2>&1; then
      COMPARE_CMD=(compare)
    fi
    return 0
  fi

  die "ImageMagick not found. Install IM7 (magick) or IM6 (identify + convert)."
}

BLUR_TYPES="jpg,jpeg,png,tif,tiff,heic,heif,webp,dng,nef,cr2,cr3,arw,orf,rw2,srw,raf,pef"

list_images() {
  local list_tmp
  list_tmp="$(mktemp)"
  # NUL-separated, so a name containing a line break stays one file
  ps_discover_files0 "${list_tmp}" "${INPUT_DIR}" "${PS_TYPES:-${BLUR_TYPES}}" 0 "${PS_FILES_FROM}"
  mapfile -d '' -t IMAGES < "${list_tmp}"
  rm -f "${list_tmp}"

  if [[ "${#IMAGES[@]}" -eq 0 ]]; then
    die "no supported image files found in ${INPUT_DIR}"
  fi
}

# Score one image: prints a 4-digit score (higher = sharper) or "ERR".
# Decodes at reduced size (jpeg:size hint + resize) under ImageMagick
# memory limits, so many workers on 24-45 MP files cannot exhaust RAM.
# Uses BLUR_CONVERT_STR because bash cannot export the CONVERT_CMD array.
blur_score() {
  local image="$1"
  local raw
  local -a cmd
  read -r -a cmd <<< "${BLUR_CONVERT_STR:-${CONVERT_CMD[*]}}"

  # -limit thread 1: parallelism is per file (xargs); ImageMagick's default
  # one thread per core costs ~880 MB per call on a 30-core machine.
  raw="$("${cmd[@]}" -limit thread 1 -limit memory 256MiB -limit map 512MiB \
    -define "jpeg:size=${BLUR_MAX_EDGE}x${BLUR_MAX_EDGE}" "${image}[0]" \
    -auto-orient -resize "${BLUR_MAX_EDGE}x${BLUR_MAX_EDGE}>" -colorspace Gray \
    -statistic StandardDeviation "${WINDOW}" -format "%[fx:maxima]" info: 2>/dev/null)" || raw=""

  awk -v v="${raw}" '
    BEGIN {
      if (v !~ /^[0-9]*\.?[0-9]+([eE][-+]?[0-9]+)?$/) {
        print "ERR";
        exit;
      }
      n = int((v * 10000) + 0.5);
      if (n < 0) n = 0;
      if (n > 9999) n = 9999;
      printf "%04d\n", n;
    }
  '
}

# Worker function for parallel blur scoring.
# Outputs "score\tfilepath" per image ("ERR\tfilepath" if unscorable).
# Each worker writes its record to a file of its own: bash's printf writes a
# record containing a line break in two pieces, so records appended to one
# shared file could interleave. ".part" files are renamed to ".rec" when
# complete, which is what the progress watcher counts.
_blur_score_worker() {
  local image="$1"
  local score part
  score="$(blur_score "${image}")"
  part="$(mktemp "${BLUR_PARTS_DIR}/XXXXXXXX.part")" || return 1
  printf '%s\t%s\0' "${score}" "${image}" > "${part}" && mv -- "${part}" "${part%.part}.rec"
}

# Score images in parallel; appends NUL-terminated "score\tfilepath" records
# to $1 (a file name may contain a line break). $BLUR_PARTS_DIR (an empty
# temporary folder) collects the workers' records first.
_score_images_parallel() {
  local out_file="$1"
  shift
  BLUR_CONVERT_STR="${CONVERT_CMD[*]}"
  export BLUR_CONVERT_STR WINDOW BLUR_MAX_EDGE BLUR_PARTS_DIR
  export -f blur_score _blur_score_worker
  printf '%s\0' "$@" | xargs -0 -P "$(_get_parallel_jobs)" -I{} \
    bash -c '_blur_score_worker "$1"' _ {}
  find "${BLUR_PARTS_DIR}" -maxdepth 1 -name '*.rec' -print0 | xargs -0 -r cat >> "${out_file}"
}

# Score into $1 using a fresh parts folder (removed afterwards); with
# "@@progress" lines (_score_images) or without (_score_images_quietly,
# for per-scene scoring, which reports progress by scene).
_score_images() {
  local out_file="$1"
  shift
  BLUR_PARTS_DIR="$(mktemp -d)" || die "Failed to create temp folder"
  _score_images_with_progress "${out_file}" "$@"
  rm -rf -- "${BLUR_PARTS_DIR}"
}

_score_images_quietly() {
  local out_file="$1"
  shift
  BLUR_PARTS_DIR="$(mktemp -d)" || die "Failed to create temp folder"
  _score_images_parallel "${out_file}" "$@"
  rm -rf -- "${BLUR_PARTS_DIR}"
}

# Same, reporting "@@progress" (scored so far / total) while the parallel
# workers run: the workers can't count, so the main shell watches the
# results file. A final line is always printed when the scoring is done.
_score_images_with_progress() {
  local out_file="$1"
  shift
  local total="$#" done_count last printed=-1
  if [[ "${PHOTOSHELL_PROGRESS:-}" != "1" ]]; then
    _score_images_parallel "${out_file}" "$@"
    return
  fi
  _score_images_parallel "${out_file}" "$@" &
  local scorer=$!
  while kill -0 "${scorer}" 2>/dev/null; do
    sleep 0.5
    done_count="$(find "${BLUR_PARTS_DIR}" -maxdepth 1 -name '*.rec' | wc -l)"
    done_count="${done_count// /}"
    if [[ "${done_count}" -gt 0 && "${done_count}" -ne "${printed}" ]]; then
      # The newest record names the file just scored (part names are plain)
      last="$(find "${BLUR_PARTS_DIR}" -maxdepth 1 -name '*.rec' -printf '%T@ %p\n' | sort -n | tail -n 1)"
      last="$(tr '\0' '\n' < "${last#* }" 2>/dev/null | head -n 1)"
      ps_progress "${done_count}" "${total}" "${last#*$'\t'}"
      printed="${done_count}"
    fi
  done
  wait "${scorer}" || true
  if [[ "${printed}" -ne "${total}" ]]; then
    last="$(tr '\0' '\n' < "${out_file}" 2>/dev/null | tail -n 1)"
    ps_progress "${total}" "${total}" "${last#*$'\t'}"
  fi
}

# Note an unscorable image (counted for the exit status).
_score_failed() {
  if [[ -z "${SCORE_FAILED_SEEN["$1"]+x}" ]]; then
    SCORE_FAILED_SEEN["$1"]=1
    SCORE_FAILURES=$((SCORE_FAILURES + 1))
  fi
  log "  FAIL  $(basename "$1") (could not score)"
}

_get_parallel_jobs() {
  if [[ "${PARALLEL_JOBS}" -gt 0 ]]; then
    echo "${PARALLEL_JOBS}"
    return
  fi
  local cpus mem_kb by_mem
  cpus="$(nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 4)"
  mem_kb="$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo 2>/dev/null)"
  if [[ -n "${mem_kb}" ]]; then
    by_mem=$(( mem_kb / (768 * 1024) ))
  else
    by_mem=4
  fi
  (( by_mem < 1 )) && by_mem=1
  (( by_mem < cpus )) && cpus="${by_mem}"
  echo "${cpus}"
}

float_gt() {
  local left="$1"
  local right="$2"
  awk -v a="${left}" -v b="${right}" 'BEGIN { if ((a + 0.0) > (b + 0.0)) exit 0; exit 1; }'
}

# Directory for cached thumbnails (created once, cleaned up at end)
_THUMB_CACHE_DIR=""

_init_thumb_cache() {
  if [[ -z "${_THUMB_CACHE_DIR}" ]]; then
    # Prefer /dev/shm (RAM-backed) for faster I/O
    if [[ -d /dev/shm && -w /dev/shm ]]; then
      _THUMB_CACHE_DIR="$(mktemp -d /dev/shm/blur_thumbs.XXXXXX)"
    else
      _THUMB_CACHE_DIR="$(mktemp -d)"
    fi
  fi
}

_cleanup_thumb_cache() {
  if [[ -n "${_THUMB_CACHE_DIR}" && -d "${_THUMB_CACHE_DIR}" ]]; then
    rm -rf "${_THUMB_CACHE_DIR}"
  fi
}
trap _cleanup_thumb_cache EXIT

_get_thumb_path() {
  local image="$1"
  local hash
  hash="$(echo -n "${image}" | md5sum | cut -d' ' -f1)"
  echo "${_THUMB_CACHE_DIR}/${hash}.png"
}

_ensure_thumb() {
  local image="$1"
  local thumb_path
  thumb_path="$(_get_thumb_path "${image}")"
  if [[ ! -f "${thumb_path}" ]]; then
    "${CONVERT_CMD[@]}" "${image}" -auto-orient -colorspace Gray \
      -resize "${THUMB_SIZE}x${THUMB_SIZE}!" "${thumb_path}" >/dev/null 2>&1 || true
  fi
  echo "${thumb_path}"
}

_pregenerate_thumbs() {
  local jobs
  jobs="$(_get_parallel_jobs)"
  _init_thumb_cache
  log "Pre-generating ${#IMAGES[@]} thumbnails (${jobs} workers)..."

  local convert_str="${CONVERT_CMD[*]}"
  printf '%s\0' "${IMAGES[@]}" | xargs -0 -P "${jobs}" -I{} bash -c '
    CONVERT_CMD=('"${convert_str}"')
    image="$1"
    hash="$(echo -n "${image}" | md5sum | cut -d'"'"' '"'"' -f1)"
    thumb="'"${_THUMB_CACHE_DIR}"'/${hash}.png"
    [ -f "${thumb}" ] && exit 0
    "${CONVERT_CMD[@]}" -limit thread 1 -limit memory 256MiB -limit map 512MiB \
      -define jpeg:size=1024x1024 "${image}[0]" -auto-orient -colorspace Gray \
      -resize "'"${THUMB_SIZE}"'x'"${THUMB_SIZE}"'!" "${thumb}" >/dev/null 2>&1 || true
  ' _ {}
}

visual_delta() {
  local image_a="$1"
  local image_b="$2"
  local thumb_a
  local thumb_b
  local out
  local metric

  # Use cached thumbnails
  thumb_a="$(_get_thumb_path "${image_a}")"
  thumb_b="$(_get_thumb_path "${image_b}")"

  # Generate on-demand if not cached (shouldn't happen after pregenerate)
  if [[ ! -f "${thumb_a}" ]]; then
    _ensure_thumb "${image_a}" >/dev/null
  fi
  if [[ ! -f "${thumb_b}" ]]; then
    _ensure_thumb "${image_b}" >/dev/null
  fi

  # If thumbnails failed to generate, assume max delta
  if [[ ! -f "${thumb_a}" || ! -f "${thumb_b}" ]]; then
    echo "1.000000"
    return 0
  fi

  out="$("${COMPARE_CMD[@]}" -metric RMSE "${thumb_a}" "${thumb_b}" null: 2>&1 || true)"

  metric="$(echo "${out}" | awk '
    {
      if (match($0, /\([0-9]+(\.[0-9]+)?\)/)) {
        v = substr($0, RSTART + 1, RLENGTH - 2);
        print v;
        exit;
      }
      if (match($0, /^[0-9]+(\.[0-9]+)?$/)) {
        print $0;
        exit;
      }
    }
  ')"

  if [[ -z "${metric}" ]]; then
    metric="1.0"
  fi

  awk -v v="${metric}" 'BEGIN {
    n = v + 0.0;
    if (n < 0) n = 0;
    if (n > 1) n = 1;
    printf "%.6f\n", n;
  }'
}

image_epoch() {
  local image="$1"
  local dt
  local normalized
  local epoch

  dt="$("${IDENTIFY_CMD[@]}" -quiet -format '%[EXIF:DateTimeOriginal]' "${image}" 2>/dev/null || true)"
  if [[ -z "${dt}" ]]; then
    dt="$("${IDENTIFY_CMD[@]}" -quiet -format '%[EXIF:DateTime]' "${image}" 2>/dev/null || true)"
  fi

  epoch=""
  if [[ -n "${dt}" ]]; then
    normalized="$(echo "${dt}" | sed -E 's/^([0-9]{4}):([0-9]{2}):([0-9]{2})/\1-\2-\3/')"
    epoch="$(date -d "${normalized}" +%s 2>/dev/null || true)"
  fi

  if [[ -z "${epoch}" ]]; then
    epoch="$(stat -c %Y "${image}" 2>/dev/null || true)"
  fi

  if [[ -z "${epoch}" ]]; then
    epoch=0
  fi

  echo "${epoch}"
}

run_analyze() {
  local jobs
  local score_file
  local score
  local image
  local name

  prepare_dir "${ANALYZED_DIR}"
  jobs="$(_get_parallel_jobs)"
  log "Scoring ${#IMAGES[@]} image(s) into ${ANALYZED_DIR} (${jobs} workers)"

  # Score all images in parallel, collect results
  score_file="$(mktemp)" || die "Failed to create temp file"
  _score_images "${score_file}" "${IMAGES[@]}"

  # Process results
  while IFS=$'\t' read -r -d '' score image; do
    [[ -z "${image}" ]] && continue
    name="$(basename "${image}")"
    if [[ "${score}" == "ERR" ]]; then
      _score_failed "${image}"
      continue
    fi
    copy_file "${image}" "${ANALYZED_DIR}/${score}_${name}"
    log "  ${score}  ${name}"
  done < "${score_file}"

  rm -f "${score_file}"
}

split_scenes() {
  local map_file
  local sorted_file
  local image
  local epoch
  local prev_epoch=""
  local prev_image=""
  local scene_index=0
  local scene_dir=""
  local line_epoch
  local line_image
  local new_scene=0
  local scene_reason=""
  local delta_seconds=0
  local delta_visual="0.000000"

  prepare_dir "${SCENES_DIR}"

  # Pre-generate thumbnails for visual delta comparison (parallel)
  if [[ "${USE_VISUAL}" -eq 1 ]]; then
    _pregenerate_thumbs
  fi

  # Check mktemp success to fail fast if temp file creation fails
  map_file="$(mktemp)" || { echo "ERROR: Failed to create temp file" >&2; return 1; }
  sorted_file="$(mktemp)" || { echo "ERROR: Failed to create temp file" >&2; rm -f "${map_file}"; return 1; }

  # Batch extract dates with exiftool if available (much faster than per-file identify)
  if command -v exiftool >/dev/null 2>&1; then
    log "Extracting dates with exiftool (batch)..."
    local json_file
    json_file="$(mktemp)" || { echo "ERROR: Failed to create temp file" >&2; return 1; }
    exiftool -json -n -DateTimeOriginal -FileName "${IMAGES[@]}" > "${json_file}" 2>/dev/null || true

    # Parse JSON to epoch\tpath using awk (no jq dependency)
    awk -F'"' '
      /SourceFile/ { src = $4 }
      /DateTimeOriginal/ {
        dto = $4
        # Convert "YYYY:MM:DD HH:MM:SS" to epoch via shell
        if (dto != "" && substr(dto,1,4) != "0000") {
          gsub(/:/, " ", dto)  # make it parseable
          cmd = "date -d \"" dto "\" +%s 2>/dev/null"
          cmd | getline epoch
          close(cmd)
          if (epoch != "") {
            print epoch "\t" src
          } else {
            # Fallback: use file mtime
            cmd2 = "stat -c %Y \"" src "\" 2>/dev/null"
            cmd2 | getline epoch2
            close(cmd2)
            if (epoch2 != "") print epoch2 "\t" src
            else print "0\t" src
          }
        } else {
          cmd3 = "stat -c %Y \"" src "\" 2>/dev/null"
          cmd3 | getline epoch3
          close(cmd3)
          if (epoch3 != "") print epoch3 "\t" src
          else print "0\t" src
        }
      }
    ' "${json_file}" > "${map_file}"

    # Handle files that had no DateTimeOriginal at all (not in awk output)
    local mapped_count
    mapped_count="$(wc -l < "${map_file}")"
    if [[ "${mapped_count}" -lt "${#IMAGES[@]}" ]]; then
      # Fill remaining with file mtime via per-file fallback
      for image in "${IMAGES[@]}"; do
        if ! grep -qF "${image}" "${map_file}" 2>/dev/null; then
          epoch="$(stat -c %Y "${image}" 2>/dev/null || echo 0)"
          printf "%s\t%s\n" "${epoch}" "${image}" >> "${map_file}"
        fi
      done
    fi
    rm -f "${json_file}"
  else
    # Fallback: per-file identify (slow)
    for image in "${IMAGES[@]}"; do
      epoch="$(image_epoch "${image}")"
      printf "%s\t%s\n" "${epoch}" "${image}" >> "${map_file}"
    done
  fi

  sort -n -k1,1 -k2,2 "${map_file}" > "${sorted_file}"

  while IFS=$'\t' read -r line_epoch line_image; do
    [[ -z "${line_image}" ]] && continue

    new_scene=0
    scene_reason=""

    if [[ -z "${prev_epoch}" ]]; then
      new_scene=1
      scene_reason="start"
    else
      delta_seconds=$((line_epoch - prev_epoch))
      if (( delta_seconds > TIME_GAP )); then
        new_scene=1
        scene_reason="time(${delta_seconds}s>${TIME_GAP}s)"
      fi

      if [[ "${USE_VISUAL}" -eq 1 ]]; then
        delta_visual="$(visual_delta "${prev_image}" "${line_image}")"
        if float_gt "${delta_visual}" "${VISUAL_THRESHOLD}"; then
          if [[ -n "${scene_reason}" ]]; then
            scene_reason="${scene_reason}+visual(${delta_visual}>${VISUAL_THRESHOLD})"
          else
            scene_reason="visual(${delta_visual}>${VISUAL_THRESHOLD})"
          fi
          new_scene=1
        fi
      fi
    fi

    if [[ "${new_scene}" -eq 1 ]]; then
      ((scene_index += 1))
      scene_dir="${SCENES_DIR}/scene_$(printf '%010d' "${scene_index}")"
      SCENE_DIRS+=("${scene_dir}")
      if [[ "${DRY_RUN}" -eq 1 ]]; then
        log "[plan] mkdir -p \"${scene_dir}\""
      else
        mkdir -p "${scene_dir}"
      fi
      log "Scene ${scene_index}: ${scene_reason}"
    fi

    if [[ -z "${scene_dir}" ]]; then
      scene_index=1
      scene_dir="${SCENES_DIR}/scene_$(printf '%010d' "${scene_index}")"
      SCENE_DIRS+=("${scene_dir}")
      if [[ "${DRY_RUN}" -eq 1 ]]; then
        log "[plan] mkdir -p \"${scene_dir}\""
      else
        mkdir -p "${scene_dir}"
      fi
    fi

    SCENE_IMAGES["${scene_dir}"]+=$'\n'"${line_image}"
    copy_file "${line_image}" "${scene_dir}/$(basename "${line_image}")"
    prev_epoch="${line_epoch}"
    prev_image="${line_image}"
  done < "${sorted_file}"

  rm -f "${map_file}" "${sorted_file}"
  log "Created ${#SCENE_DIRS[@]} scene(s) in ${SCENES_DIR}"
}

pick_best_per_scene() {
  local scene_dir
  local scene_name
  local scene_analyzed
  local selected_target
  local scene_data
  local scene_images
  local image
  local image_name
  local score
  local best_score=-1
  local best_image=""
  local count

  prepare_dir "${SELECTED_DIR}"

  local scene_idx=0
  for scene_dir in "${SCENE_DIRS[@]}"; do
    scene_idx=$((scene_idx + 1))
    ps_progress "${scene_idx}" "${#SCENE_DIRS[@]}" "${scene_dir}"
    scene_name="$(basename "${scene_dir}")"
    scene_data="${SCENE_IMAGES[${scene_dir}]-}"
    mapfile -t scene_images < <(printf '%s\n' "${scene_data}" | sed '/^$/d')
    count="${#scene_images[@]}"
    if [[ "${count}" -eq 0 ]]; then
      continue
    fi

    best_score=-1
    best_image=""

    if [[ "${count}" -gt 1 ]]; then
      scene_analyzed="${scene_dir}/analyzed"
      if [[ "${DRY_RUN}" -eq 1 ]]; then
        log "[plan] mkdir -p \"${scene_analyzed}\""
      else
        mkdir -p "${scene_analyzed}"
      fi
    fi

    # Score scene images in parallel
    local scene_score_file
    scene_score_file="$(mktemp)" || die "Failed to create temp file"
    _score_images_quietly "${scene_score_file}" "${scene_images[@]}"

    while IFS=$'\t' read -r -d '' score image; do
      [[ -z "${image}" ]] && continue
      image_name="$(basename "${image}")"
      if [[ "${score}" == "ERR" ]]; then
        _score_failed "${image}"
        continue
      fi

      if [[ "${count}" -gt 1 ]]; then
        copy_file "${image}" "${scene_analyzed}/${score}_${image_name}"
      fi

      if (( 10#${score} > best_score )); then
        best_score=$((10#${score}))
        best_image="${image}"
      fi
    done < "${scene_score_file}"
    rm -f "${scene_score_file}"

    if [[ -z "${best_image}" ]]; then
      log "Skipped ${scene_name}: no image could be scored"
      continue
    fi

    selected_target="${SELECTED_DIR}/$(basename "${best_image}")"
    if [[ -e "${selected_target}" ]]; then
      selected_target="${SELECTED_DIR}/${scene_name}__$(basename "${best_image}")"
    fi

    copy_file "${best_image}" "${selected_target}"
    log "Selected ${scene_name}: score ${best_score} -> $(basename "${selected_target}")"
  done
}

run_select() {
  split_scenes
  pick_best_per_scene
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      -i|--input)
        [[ $# -lt 2 ]] && die "$1 requires a directory path"
        INPUT_DIR="$2"
        shift 2
        ;;
      --analyzed-dir)
        [[ $# -lt 2 ]] && die "$1 requires a directory path"
        ANALYZED_DIR="$2"
        shift 2
        ;;
      --scenes-dir)
        [[ $# -lt 2 ]] && die "$1 requires a directory path"
        SCENES_DIR="$2"
        shift 2
        ;;
      --selected-dir)
        [[ $# -lt 2 ]] && die "$1 requires a directory path"
        SELECTED_DIR="$2"
        shift 2
        ;;
      -t|--time-gap)
        [[ $# -lt 2 ]] && die "$1 requires seconds"
        TIME_GAP="$2"
        shift 2
        ;;
      --no-visual)
        USE_VISUAL=0
        shift
        ;;
      --visual-threshold)
        [[ $# -lt 2 ]] && die "$1 requires a decimal value"
        VISUAL_THRESHOLD="$2"
        shift 2
        ;;
      --thumb-size)
        [[ $# -lt 2 ]] && die "$1 requires a positive integer"
        THUMB_SIZE="$2"
        shift 2
        ;;
      -w|--window)
        [[ $# -lt 2 ]] && die "$1 requires a window size (e.g., 5x5)"
        WINDOW="$2"
        shift 2
        ;;
      -m|--mode)
        [[ $# -lt 2 ]] && die "$1 requires a mode (analyze|select|all)"
        MODE="$2"
        shift 2
        ;;
      -j|--jobs)
        [[ $# -lt 2 ]] && die "$1 requires a positive integer"
        PARALLEL_JOBS="$2"
        shift 2
        ;;
      --clean)
        CLEAN_OUTPUT=1
        shift
        ;;
      -n|--dry-run)
        DRY_RUN=1
        shift
        ;;
      -h|--help)
        usage
        exit 0
        ;;
      *)
        if ps_take_common_flag "types files_from" "$@"; then
          shift "${PS_SHIFT}"
        else
          die "unknown option: $1"
        fi
        ;;
    esac
  done

  if [[ ! -d "${INPUT_DIR}" ]]; then
    die "input directory not found: ${INPUT_DIR}"
  fi

  if [[ ! "${TIME_GAP}" =~ ^[0-9]+$ ]]; then
    die "time gap must be a non-negative integer"
  fi

  if [[ ! "${THUMB_SIZE}" =~ ^[1-9][0-9]*$ ]]; then
    die "thumb size must be a positive integer"
  fi

  if [[ ! "${VISUAL_THRESHOLD}" =~ ^([0-9]+([.][0-9]+)?|[.][0-9]+)$ ]]; then
    die "visual threshold must be a decimal value between 0 and 1"
  fi

  if float_gt "${VISUAL_THRESHOLD}" "1"; then
    die "visual threshold must be between 0 and 1"
  fi

  case "${MODE}" in
    analyze|select|all) ;;
    *)
      die "invalid mode: ${MODE} (use analyze|select|all)"
      ;;
  esac
}

main() {
  parse_args "$@"
  detect_imagemagick

  if [[ "${USE_VISUAL}" -eq 1 && "${MODE}" != "analyze" && "${#COMPARE_CMD[@]}" -eq 0 ]]; then
    die "visual scene split requires ImageMagick compare command (install compare or use --no-visual)"
  fi

  list_images

  log "Mode: ${MODE}"
  log "Input: ${INPUT_DIR}"
  log "Images found: ${#IMAGES[@]}"
  if [[ "${MODE}" != "analyze" ]]; then
    log "Scene split: time-gap=${TIME_GAP}s visual=$([[ "${USE_VISUAL}" -eq 1 ]] && echo "on(thr=${VISUAL_THRESHOLD},thumb=${THUMB_SIZE})" || echo "off")"
  fi
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    log "Dry run: yes"
  fi
  log

  case "${MODE}" in
    analyze)
      run_analyze
      ;;
    select)
      run_select
      ;;
    all)
      run_analyze
      run_select
      ;;
  esac

  log
  SCORE_FAILURES=$((SCORE_FAILURES + PS_FAILED))
  if (( SCORE_FAILURES > 0 )); then
    log "Done. ${SCORE_FAILURES} image(s) could not be scored."
    exit 3
  fi
  log "Done."
}

main "$@"
