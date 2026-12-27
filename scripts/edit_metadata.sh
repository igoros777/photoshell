#!/usr/bin/env bash
# ----------------------------------------------------------------------------
# Edit a photo's headline, caption, keywords, star rating and GPS position in place.
#
# Each field is written to its IPTC and XMP twins, so Lightroom, Bridge and
# PhotoShell agree; only the fields given are touched. The web UI's viewer
# runs this as its "Edit metadata" step, so every edit is a recorded run.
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
  ${SCRIPT_NAME} [field options] [-n] (--files-from LIST | FILE...)

Purpose:
  Set a photo's headline, caption, keywords and star rating. Each field is
  written to both its IPTC and XMP tags; an empty value removes the field.
  Fields not given are left as they are.

Field options:
  --headline TEXT     IPTC:Headline and XMP-photoshop:Headline
  --caption TEXT      IPTC:Caption-Abstract and XMP-dc:Description
                      (EXIF:ImageDescription, which holds the technical
                      summary, is never touched)
  --keywords "a, b"   IPTC:Keywords and XMP-dc:Subject (the list is replaced;
                      keywords are separated by commas)
  --rating N          XMP-xmp:Rating: 1-5 stars, 0 none, -1 rejected
  --gps LAT,LON       GPS position in signed decimal degrees (south and west
                      negative), rounded to 6 decimals: EXIF GPS, or XMP
                      where the file's EXIF can't be written
  --clear-gps         Remove the GPS position (EXIF and XMP)
  --values-from FILE  Different values for each photo, instead of the field
                      options: one JSON object per line, {"file": PATH,
                      "headline"?, "caption"?, "keywords"? (a list),
                      "rating"?, "gps"? ([lat, lon] or null to remove)}.
                      The photos are the ones listed (FILE... or
                      --files-from), or else the entries' files.

Options:
  -n, --dry-run       Show what would change; write nothing
  --files-from LIST   Edit the files listed in LIST (one path per line)
  -h, --help          Show this help

After writing, each file is read back: a field the file format can't hold
(for example IPTC in WebP or GIF) is reported and counted as a failure.

Exit status: 0 all edited, 1 usage error, 3 some files failed.

Examples:
  ${SCRIPT_NAME} --rating 4 IMG_0001.jpg IMG_0002.jpg
  ${SCRIPT_NAME} --headline "Sunrise" --keywords "beach, sunrise" DSCF1397.jpg
  ${SCRIPT_NAME} --caption "" IMG_0003.jpg          # remove the caption
EOF
}

SET_HEADLINE=0; HEADLINE=""
SET_CAPTION=0; CAPTION=""
SET_KEYWORDS=0; KEYWORDS=""
SET_RATING=0; RATING=""
SET_GPS=0; GPS_LAT=""; GPS_LON=""   # SET_GPS: 1 set, 2 clear
VALUES_FROM=""
MARKER_OP=""; MARKER_FIELD=""; MARKER_CHOICE=""    # --restore FIELD | --conflict FIELD keep|use
FILES=()

while [[ $# -gt 0 ]]; do
  if ps_take_common_flag "dry_run files_from" "$1" "${2:-}"; then
    shift "${PS_SHIFT}"
    continue
  fi
  case "$1" in
    --headline|--caption|--keywords|--rating)
      [[ $# -ge 2 ]] || ps_die "$1 requires a value"
      case "$1" in
        --headline) SET_HEADLINE=1; HEADLINE="$2" ;;
        --caption) SET_CAPTION=1; CAPTION="$2" ;;
        --keywords) SET_KEYWORDS=1; KEYWORDS="$2" ;;
        --rating) SET_RATING=1; RATING="$2" ;;
      esac
      shift 2
      ;;
    --gps)
      [[ $# -ge 2 ]] || ps_die "--gps requires LAT,LON"
      SET_GPS=1; GPS_LAT="${2%%,*}"; GPS_LON="${2#*,}"
      [[ "$2" == *,* ]] || GPS_LON=""
      shift 2
      ;;
    --clear-gps) SET_GPS=2; shift ;;
    --restore)
      [[ $# -ge 2 ]] || ps_die "--restore requires a field"
      MARKER_OP=restore; MARKER_FIELD="$2"
      shift 2
      ;;
    --conflict)
      [[ $# -ge 3 && ( "$3" == keep || "$3" == use ) ]] || ps_die "--conflict requires a field and keep or use"
      MARKER_OP=conflict; MARKER_FIELD="$2"; MARKER_CHOICE="$3"
      shift 3
      ;;
    --values-from)
      [[ $# -ge 2 ]] || ps_die "--values-from requires a file"
      VALUES_FROM="$2"
      shift 2
      ;;
    -h|--help) usage; exit 0 ;;
    --) shift; FILES+=("$@"); break ;;
    -*) ps_die "unknown option: $1 (see --help)" ;;
    *) FILES+=("$1"); shift ;;
  esac
done

# Checks the field values set (SET_* and theirs) and normalizes GPS; WHERE
# (e.g. "line 3") says which entry of --values-from a problem is in.
check_fields() {
  local where="${1:+$1: }"
  if [[ $((SET_HEADLINE + SET_CAPTION + SET_KEYWORDS + SET_RATING + SET_GPS)) -eq 0 ]]; then
    ps_die "${where}nothing to edit: give --headline, --caption, --keywords, --rating or --gps"
  fi
  if [[ "${SET_GPS}" -eq 1 ]]; then
    local num='^[[:space:]]*-?[0-9]+(\.[0-9]+)?[[:space:]]*$'
    [[ "${GPS_LAT}" =~ ${num} && "${GPS_LON}" =~ ${num} ]] \
      && awk -v a="${GPS_LAT}" -v o="${GPS_LON}" 'BEGIN { exit !(a >= -90 && a <= 90 && o >= -180 && o <= 180) }' \
      || ps_die "${where}--gps must be LAT,LON in decimal degrees: latitude -90 to 90, longitude -180 to 180"
    GPS_LAT="$(awk -v v="${GPS_LAT}" 'BEGIN { printf "%.6f", v }')"
    GPS_LON="$(awk -v v="${GPS_LON}" 'BEGIN { printf "%.6f", v }')"
  fi
  if [[ "${SET_RATING}" -eq 1 ]]; then
    [[ "${RATING}" =~ ^-?[0-9]+$ ]] && (( RATING >= -1 && RATING <= 5 )) \
      || ps_die "${where}--rating must be a whole number from -1 to 5"
  fi
  return 0
}

no_fields() {
  SET_HEADLINE=0; HEADLINE=""; SET_CAPTION=0; CAPTION=""; SET_KEYWORDS=0; KEYWORDS=""
  SET_RATING=0; RATING=""; SET_GPS=0; GPS_LAT=""; GPS_LON=""
}

US=$'\x1f'
RS=$'\x1e'
ARGS=()
TAGS=()
EXPECT=()
USES_IPTC=0
TARGET=""
SIDE=0
T_ARGS=()
T_TAGS=()
T_EXPECT=()
T_IPTC=0

# The tags to write, in pairs; EXPECT holds what each must read back as
# (keywords joined with the unit separator), "" when the field is removed.
add_pair() {
  local value="$1" tag
  shift
  for tag in "$@"; do
    ARGS+=("-${tag}=${value}")
    TAGS+=("${tag}")
    EXPECT+=("${value}")
  done
}
build_args() {
  ARGS=(); TAGS=(); EXPECT=()
  [[ "${SET_HEADLINE}" -eq 1 ]] && add_pair "${HEADLINE}" IPTC:Headline XMP-photoshop:Headline
  [[ "${SET_CAPTION}" -eq 1 ]] && add_pair "${CAPTION}" IPTC:Caption-Abstract XMP-dc:Description
  if [[ "${SET_KEYWORDS}" -eq 1 ]]; then
    WORDS=()
    IFS=',' read -r -a _raw <<< "${KEYWORDS}"
    for word in "${_raw[@]}"; do
      word="${word#"${word%%[![:space:]]*}"}"
      word="${word%"${word##*[![:space:]]}"}"
      [[ -n "${word}" ]] && WORDS+=("${word}")
    done
    joined=""
    for tag in IPTC:Keywords XMP-dc:Subject; do
      if [[ "${#WORDS[@]}" -eq 0 ]]; then
        ARGS+=("-${tag}=")
      else
        for word in "${WORDS[@]}"; do ARGS+=("-${tag}=${word}"); done
      fi
      joined="$(IFS="${US}"; printf '%s' "${WORDS[*]:-}")"
      TAGS+=("${tag}")
      EXPECT+=("${joined}")
    done
  fi
  [[ "${SET_RATING}" -eq 1 ]] && add_pair "${RATING}" XMP-xmp:Rating
  USES_IPTC=0
  local t
  for t in "${TAGS[@]+"${TAGS[@]}"}"; do [[ "${t}" == IPTC:* ]] && USES_IPTC=1; done
  return 0
}

# --values-from: each file's fields, keyed by its absolute path; the value
# of an unset field is not stored (V_SET lists the fields an entry sets)
declare -A V_SET=() V_HEADLINE=() V_CAPTION=() V_KEYWORDS=() V_RATING=() V_GPS=()
VALUE_FILES=()
load_values() {
  local file key value n=0 path
  [[ -f "${VALUES_FROM}" ]] || ps_die "--values-from: no such file: ${VALUES_FROM}"
  command -v python3 >/dev/null 2>&1 || ps_die "--values-from needs python3"
  local parsed
  parsed="$(mktemp)"
  # file NUL (key NUL value NUL)... NUL per entry; python checks the JSON
  if ! python3 - "${VALUES_FROM}" > "${parsed}" <<'PY'
import json, math, sys
out = sys.stdout.buffer
for n, line in enumerate(open(sys.argv[1], encoding="utf-8", errors="surrogateescape"), 1):
    if not line.strip():
        continue
    try:
        entry = json.loads(line)
    except ValueError:
        sys.exit("--values-from line %d: not JSON" % n)
    if not isinstance(entry, dict) or not isinstance(entry.get("file"), str) or not entry["file"] or "\0" in entry["file"]:
        sys.exit("--values-from line %d: needs a \"file\"" % n)
    fields = []
    for key, value in entry.items():
        if key == "file":
            continue
        if key in ("headline", "caption") and isinstance(value, str) and "\0" not in value:
            fields.append((key, value))
        elif key == "keywords" and isinstance(value, list) and all(isinstance(w, str) and "," not in w and "\0" not in w for w in value):
            fields.append((key, ", ".join(value)))
        elif key == "rating" and isinstance(value, int) and not isinstance(value, bool):
            fields.append((key, str(value)))
        elif key == "gps" and value is None:
            fields.append(("gps", ""))
        elif (key == "gps" and isinstance(value, list) and len(value) == 2
              and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in value)):
            fields.append(("gps", "%.6f,%.6f" % tuple(value)))
        else:
            sys.exit("--values-from line %d: bad value for %s" % (n, key))
    out.write(entry["file"].encode("utf-8", "surrogateescape") + b"\0")
    for key, value in fields:
        out.write(key.encode() + b"\0" + value.encode("utf-8", "surrogateescape") + b"\0")
    out.write(b"\0")
PY
  then
    rm -f -- "${parsed}"
    ps_die "--values-from: can't use ${VALUES_FROM}"
  fi
  while IFS= read -r -d '' file; do
    n=$((n + 1))
    no_fields
    while IFS= read -r -d '' key && [[ -n "${key}" ]]; do
      IFS= read -r -d '' value || true
      case "${key}" in
        headline) SET_HEADLINE=1; HEADLINE="${value}" ;;
        caption) SET_CAPTION=1; CAPTION="${value}" ;;
        keywords) SET_KEYWORDS=1; KEYWORDS="${value}" ;;
        rating) SET_RATING=1; RATING="${value}" ;;
        gps) if [[ -z "${value}" ]]; then SET_GPS=2; else SET_GPS=1; GPS_LAT="${value%%,*}"; GPS_LON="${value#*,}"; fi ;;
      esac
    done
    check_fields "${VALUES_FROM##*/} entry ${n} (${file##*/})"
    path="$(ps_abspath "${file}")"
    [[ -z "${V_SET[${path}]+_}" ]] || ps_die "--values-from lists ${file##*/} twice"
    VALUE_FILES+=("${path}")
    V_SET["${path}"]="${SET_HEADLINE}${SET_CAPTION}${SET_KEYWORDS}${SET_RATING}${SET_GPS}"
    V_HEADLINE["${path}"]="${HEADLINE}"; V_CAPTION["${path}"]="${CAPTION}"; V_KEYWORDS["${path}"]="${KEYWORDS}"
    V_RATING["${path}"]="${RATING}"; V_GPS["${path}"]="${GPS_LAT},${GPS_LON}"
  done < "${parsed}"
  rm -f -- "${parsed}"
  [[ "${n}" -gt 0 ]] || ps_die "--values-from: ${VALUES_FROM} has no entries"
}

# Sets the fields from FILE's --values-from entry; 1 if it has none
use_values() {
  local path="$1" set
  [[ -n "${V_SET[${path}]+_}" ]] || return 1
  set="${V_SET[${path}]}"
  SET_HEADLINE="${set:0:1}"; SET_CAPTION="${set:1:1}"; SET_KEYWORDS="${set:2:1}"
  SET_RATING="${set:3:1}"; SET_GPS="${set:4:1}"
  HEADLINE="${V_HEADLINE[${path}]}"; CAPTION="${V_CAPTION[${path}]}"; KEYWORDS="${V_KEYWORDS[${path}]}"
  RATING="${V_RATING[${path}]}"; GPS_LAT="${V_GPS[${path}]%%,*}"; GPS_LON="${V_GPS[${path}]#*,}"
  build_args
}

if [[ -n "${MARKER_OP}" ]]; then
  # Protect RAW originals' markers only: nothing is written to a photo
  [[ $((SET_HEADLINE + SET_CAPTION + SET_KEYWORDS + SET_RATING + SET_GPS)) -eq 0 && -z "${VALUES_FROM}" ]] \
    || ps_die "--restore and --conflict change nothing else: don't add field options"
  case "${MARKER_FIELD}" in
    caption|headline|keywords|rating|gps|city|state|country|copyright|creator|credit|title|source|creator_contact|alt_text|sublocation) ;;
    *) ps_die "unknown field: ${MARKER_FIELD}" ;;
  esac
  if [[ -z "${PS_FILES_FROM}" && "${#FILES[@]}" -eq 0 ]]; then
    ps_die "name the photos (FILE... or --files-from LIST)"
  fi
elif [[ -n "${VALUES_FROM}" ]]; then
  [[ $((SET_HEADLINE + SET_CAPTION + SET_KEYWORDS + SET_RATING + SET_GPS)) -eq 0 ]] \
    || ps_die "--values-from gives each photo its values: don't add field options"
  command -v exiftool >/dev/null 2>&1 || ps_die "exiftool is not installed"
  load_values
else
  check_fields ""
  if [[ -z "${PS_FILES_FROM}" && "${#FILES[@]}" -eq 0 ]]; then
    ps_die "name the photos to edit (FILE... or --files-from LIST)"
  fi
  command -v exiftool >/dev/null 2>&1 || ps_die "exiftool is not installed"
  build_args
fi

# IPTC has byte limits (Headline 256, Caption 2000, a keyword 64): a longer
# value is cut there, XMP keeps it whole. _byte_cut VALUE MAX: the first MAX
# bytes of VALUE, without a character cut in two.
_byte_cut() {
  local value="$1" max="$2" cut
  cut="$(LC_ALL=C; printf '%s' "${value:0:max}")"
  [[ "${cut}" == "${value}" ]] && { printf '%s' "${cut}"; return; }
  # (iconv -c drops the cut character's first bytes, and exits 1 when it did)
  command -v iconv >/dev/null 2>&1 && cut="$(printf '%s' "${cut}" | iconv -c -f UTF-8 -t UTF-8 2>/dev/null || true)"
  printf '%s' "${cut}"
}

# Whether GOT is VALUE as IPTC's MAX-byte cut left it: exactly the cut, or
# (when the cut fell inside a character) the cut and one stand-in for it.
_cut_matches() {
  local got="$1" value="$2" max="$3" cut
  cut="$(_byte_cut "${value}" "${max}")"
  [[ "${got}" == "${cut}" ]] && return 0
  [[ "${cut}" != "${value}" && "${#got}" -eq $((${#cut} + 1)) && "${got:0:${#cut}}" == "${cut}" ]]
}

# Whether TAG read back as GOT holds VALUE cut at IPTC's length limit
iptc_was_cut() {
  local tag="$1" got="$2" value="$3" i
  [[ -n "${got}" ]] || return 1
  case "${tag}" in
    IPTC:Headline) _cut_matches "${got}" "${value}" 256 ;;
    IPTC:Caption-Abstract) _cut_matches "${got}" "${value}" 2000 ;;
    IPTC:Keywords)
      local -a gw=() vw=()
      IFS="${US}" read -r -a gw <<< "${got}"
      IFS="${US}" read -r -a vw <<< "${value}"
      [[ "${#gw[@]}" -eq "${#vw[@]}" ]] || return 1
      for i in "${!vw[@]}"; do
        _cut_matches "${gw[i]}" "${vw[i]}" 64 || return 1
      done ;;
    *) return 1 ;;
  esac
}

# Read FILE's tags back; print the ones that don't hold what was written
# ("long TAG" for an IPTC value cut at IPTC's length limit).
MISSING=$'\x1d'      # what exiftool prints for a tag the file doesn't have
not_stored() {
  local file="$1" fmt="" i got
  for i in "${!T_TAGS[@]}"; do
    fmt+="\$${T_TAGS[i]}${RS}"
  done
  local line
  line="$(exiftool -q -q -f -api "MissingTagValue=${MISSING}" -sep "${US}" -p "${fmt}" "${file}" 2>/dev/null || true)"
  local -a values=()
  IFS="${RS}" read -r -d '' -a values < <(printf '%s' "${line}") || true
  for i in "${!T_TAGS[@]}"; do
    got="${values[i]:-}"
    [[ "${got}" == "${MISSING}" ]] && got=""
    [[ "${got}" == "${T_EXPECT[i]}" ]] && continue
    if iptc_was_cut "${T_TAGS[i]}" "${got}" "${T_EXPECT[i]}"; then
      printf 'long %s\n' "${T_TAGS[i]}"
    else
      printf '%s\n' "${T_TAGS[i]}"
    fi
  done
}

# Where FILE's edit goes (common.sh's ps_edit_target: an XMP sidecar for a
# RAW, else the file): sets TARGET, SIDE (1 for a sidecar) and T_ARGS,
# T_TAGS, T_EXPECT, T_IPTC for it. A sidecar holds XMP only, so a field's
# IPTC twin is left out there. MODE "--plan": a sidecar isn't created yet.
choose_target() {
  local file="$1" mode="${2:-}" i
  if [[ "${PROTECTED}" -eq 1 ]] && ps_is_raw "${file}"; then
    # Protect RAW originals: a RAW's edits go to its sidecar (the refused were stopped before the loop)
    if ! TARGET="$(ps_sidecar_of "${file}")"; then
      TARGET="${file%.*}.xmp"
      if [[ "${mode}" != "--plan" ]]; then
        exiftool -q -q -tagsFromFile "${file}" -xmp:all -o "${TARGET}" "${file}" >/dev/null 2>&1 || true
      fi
    fi
  else
    TARGET="$(ps_edit_target "${file}" ${mode:+"${mode}"})"
  fi
  T_ARGS=(); T_TAGS=(); T_EXPECT=()
  if [[ "${TARGET}" == "${file}" ]]; then
    SIDE=0
    T_ARGS=("${ARGS[@]+"${ARGS[@]}"}")
    T_TAGS=("${TAGS[@]+"${TAGS[@]}"}")
    T_EXPECT=("${EXPECT[@]+"${EXPECT[@]}"}")
    T_IPTC="${USES_IPTC}"
    return 0
  fi
  SIDE=1
  T_IPTC=0
  for i in "${!ARGS[@]}"; do
    [[ "${ARGS[i]}" == -IPTC:* ]] || T_ARGS+=("${ARGS[i]}")
  done
  for i in "${!TAGS[@]}"; do
    [[ "${TAGS[i]}" == IPTC:* ]] && continue
    T_TAGS+=("${TAGS[i]}")
    T_EXPECT+=("${EXPECT[i]}")
  done
}

# A field an edit of a RAW's sidecar clears (an empty value, --clear-gps) must
# not come back from the RAW itself, whose values show wherever its sidecar
# has none: raw_clear_args prints, one per line, the deletions the RAW needs
# ("-TAG=" for the tags it holds; "gps" when it has a position).
raw_clear_args() {
  local file="$1" i
  local -a tags=()
  [[ "${SET_HEADLINE}" -eq 1 && -z "${HEADLINE}" ]] && tags+=(IPTC:Headline XMP-photoshop:Headline)
  [[ "${SET_CAPTION}" -eq 1 && -z "${CAPTION}" ]] && tags+=(IPTC:Caption-Abstract XMP-dc:Description)
  [[ "${SET_KEYWORDS}" -eq 1 && "${#WORDS[@]}" -eq 0 ]] && tags+=(IPTC:Keywords XMP-dc:Subject)
  if [[ "${#tags[@]}" -gt 0 ]]; then
    local -a have=()
    local -a reads=()
    for i in "${tags[@]}"; do reads+=("-${i}"); done
    mapfile -t have < <(exiftool -q -q -s3 -f "${reads[@]}" "${file}" 2>/dev/null || true)
    for i in "${!tags[@]}"; do
      [[ -n "${have[i]:-}" && "${have[i]}" != "-" ]] && printf '%s\n' "-${tags[i]}="
    done
  fi
  if [[ "${SET_GPS}" -eq 2 && -n "$(exiftool -q -q -n -s3 -GPSLatitude "${file}" 2>/dev/null)" ]]; then
    printf 'gps\n'
  fi
  return 0
}

# Removes those from the RAW; RAW_NOTE says it did. 1 if the RAW can't be written.
RAW_NOTE=""
clear_in_raw() {
  local file="$1" arg gps=0
  local -a dels=()
  RAW_NOTE=""
  while IFS= read -r arg; do
    if [[ "${arg}" == gps ]]; then
      gps=1
    elif [[ -n "${arg}" ]]; then
      dels+=("${arg}")
    fi
  done < <(raw_clear_args "${file}")
  [[ "${#dels[@]}" -gt 0 || "${gps}" -eq 1 ]] || return 0
  if [[ "${#dels[@]}" -gt 0 ]]; then
    exiftool -q -q -overwrite_original "${dels[@]}" "${file}" >/dev/null 2>&1 \
      || exiftool -q -q -m -overwrite_original "${dels[@]}" "${file}" >/dev/null 2>&1 || return 1
  fi
  if [[ "${gps}" -eq 1 ]]; then
    ps_clear_gps "${file}" || return 1
  fi
  [[ -z "$(raw_clear_args "${file}")" ]] || return 1
  RAW_NOTE="; cleared in the RAW file too"
}

# GPS_NOTE says where the position went (set by write_gps)
GPS_NOTE=""
write_gps() {
  local file="$1" rc=0
  GPS_NOTE=""
  if [[ "${SIDE}" -eq 1 ]]; then
    # a sidecar's position is XMP's, signed
    if [[ "${SET_GPS}" -eq 2 ]]; then
      exiftool -q -q -overwrite_original -XMP:GPSLatitude= -XMP:GPSLongitude= "${file}" >/dev/null 2>&1
    else
      exiftool -q -q -overwrite_original -n "-XMP:GPSLatitude=${GPS_LAT}" "-XMP:GPSLongitude=${GPS_LON}" \
        "${file}" >/dev/null 2>&1
    fi
    return
  fi
  if [[ "${SET_GPS}" -eq 2 ]]; then
    ps_clear_gps "${file}"
    return
  fi
  ps_write_gps "${file}" "${GPS_LAT}" "${GPS_LON}" || rc=$?
  [[ "${rc}" -eq 2 ]] && GPS_NOTE=" (GPS in XMP: this file's EXIF can't be written)"
  [[ "${rc}" -eq 3 ]] && GPS_NOTE="GPS in XMP; the file's EXIF still holds an older position"
  [[ "${rc}" -ne 1 ]]
}

# Whether FILE reads back the GPS position written (or none, when cleared)
gps_stored() {
  local file="$1" lat="" lon="" out
  out="$(exiftool -q -q -n -f -s3 -GPSLatitude -GPSLongitude "${file}" 2>/dev/null || true)"
  { IFS= read -r lat; IFS= read -r lon; } <<< "${out}" || true
  [[ "${lat}" == "-" ]] && lat=""
  [[ "${lon}" == "-" ]] && lon=""
  if [[ "${SET_GPS}" -eq 2 ]]; then
    [[ -z "${lat}" && -z "${lon}" ]]
    return
  fi
  [[ -n "${lat}" && -n "${lon}" ]] || return 1
  awk -v a="${lat}" -v o="${lon}" -v wa="${GPS_LAT}" -v wo="${GPS_LON}" \
    'BEGIN { d1 = a - wa; d2 = o - wo; exit !(d1 < 1e-6 && d1 > -1e-6 && d2 < 1e-6 && d2 > -1e-6) }'
}

write_file() {
  local file="$1"
  [[ "${#T_ARGS[@]}" -gt 0 ]] || return 0
  if [[ "${T_IPTC}" -eq 1 ]]; then
    ps_exiftool_write "${file}" "${T_ARGS[@]}"
  else
    exiftool -q -q -overwrite_original "${T_ARGS[@]}" "${file}" >/dev/null 2>&1 \
      || exiftool -q -q -m -overwrite_original "${T_ARGS[@]}" "${file}" >/dev/null 2>&1
  fi
}

LIST="$(mktemp)"
trap 'rm -f -- "${LIST}"' EXIT
if [[ -n "${PS_FILES_FROM}" ]]; then
  ps_discover_files "${LIST}" "." "" 0 "${PS_FILES_FROM}"
elif [[ -n "${VALUES_FROM}" && "${#FILES[@]}" -eq 0 ]]; then
  : > "${LIST}"
  for file in "${VALUE_FILES[@]}"; do
    if [[ -f "${file}" ]]; then
      printf '%s\n' "${file}" >> "${LIST}"
    else
      ps_warn "file not found: ${file}"
      ps_fail
    fi
  done
else
  : > "${LIST}"
  for file in "${FILES[@]}"; do
    if [[ -f "${file}" ]]; then
      printf '%s\n' "$(ps_abspath "${file}")" >> "${LIST}"
    else
      ps_warn "file not found: ${file}"
      ps_fail
    fi
  done
fi

# Protect RAW originals: on (1) or off; a refused camera file stops the edit before its first write
PROTECTED=0
if [[ "${PHOTOSHELL_RAW_PROTECT:-}" == "1" ]] \
  || { [[ "${PHOTOSHELL_RAW_PROTECT:-}" != "0" ]] && python3 -I "${_PS_LIB_DIR}/raw_protect.py" protected; }; then
  PROTECTED=1
fi
if [[ -z "${MARKER_OP}" ]]; then
  ps_refuse_gate_file "${LIST}" "${PS_DRY_RUN}" || exit $?
fi

# The fields an edit sets and clears (raw_protect.py's names), for the markers
edit_fields() {
  local -a set=() clear=()
  if [[ "${SET_HEADLINE}" -eq 1 ]]; then [[ -n "${HEADLINE}" ]] && set+=(headline) || clear+=(headline); fi
  if [[ "${SET_CAPTION}" -eq 1 ]]; then [[ -n "${CAPTION}" ]] && set+=(caption) || clear+=(caption); fi
  if [[ "${SET_KEYWORDS}" -eq 1 ]]; then [[ "${#WORDS[@]}" -gt 0 ]] && set+=(keywords) || clear+=(keywords); fi
  [[ "${SET_RATING}" -eq 1 ]] && set+=(rating)
  [[ "${SET_GPS}" -eq 1 ]] && set+=(gps)
  [[ "${SET_GPS}" -eq 2 ]] && clear+=(gps)
  printf '%s\n%s\n' "$(IFS=,; echo "${set[*]}")" "$(IFS=,; echo "${clear[*]}")"
}

TOTAL="$(wc -l < "${LIST}")"
TOTAL="${TOTAL//[[:space:]]/}"
N=0
[[ "${PS_DRY_RUN}" -eq 1 ]] && ps_log "Dry run: nothing is written"
while IFS= read -r file; do
  N=$((N + 1))
  ps_progress "${N}" "${TOTAL}" "${file}"
  if [[ -n "${MARKER_OP}" ]]; then
    if [[ "${PS_DRY_RUN}" -eq 1 ]]; then
      ps_log "  PLAN  ${file##*/} (${MARKER_OP} ${MARKER_FIELD})"
    elif python3 -I "${_PS_LIB_DIR}/raw_protect.py" "${MARKER_OP}" "${file}" "${MARKER_FIELD}" \
         ${MARKER_CHOICE:+"${MARKER_CHOICE}"}; then
      case "${MARKER_OP}${MARKER_CHOICE}" in
        restore) ps_log "  OK    ${file##*/} (${MARKER_FIELD}: the camera file's value shows again)" ;;
        conflictkeep) ps_log "  OK    ${file##*/} (${MARKER_FIELD}: still hidden in PhotoShell)" ;;
        conflictuse) ps_log "  OK    ${file##*/} (${MARKER_FIELD}: the new value shows)" ;;
      esac
    else
      ps_log "  FAIL  ${file##*/} (${MARKER_OP} ${MARKER_FIELD})"
      ps_fail
      continue
    fi
    ps_ok
    continue
  fi
  if [[ -n "${VALUES_FROM}" ]] && ! use_values "$(ps_abspath "${file}")"; then
    ps_log "  SKIP  ${file##*/} (no values given for it)"
    ps_skip
    continue
  fi
  if [[ "${PS_DRY_RUN}" -eq 1 ]]; then
    choose_target "${file}" --plan
    IN=""
    [[ "${SIDE}" -eq 1 ]] && IN=" (in ${TARGET##*/})"
    [[ "${#T_ARGS[@]}" -gt 0 ]] && ps_plan_args "${TARGET}" "${T_ARGS[@]}"
    if [[ "${SET_GPS}" -eq 1 && "${SIDE}" -eq 1 ]]; then
      ps_plan_args "${TARGET}" "-XMP:GPSLatitude=${GPS_LAT}" "-XMP:GPSLongitude=${GPS_LON}"
    elif [[ "${SET_GPS}" -eq 1 ]]; then
      mapfile -t _gps_args < <(ps_gps_args "${GPS_LAT}" "${GPS_LON}")
      ps_plan_args "${file}" "${_gps_args[@]:0:4}"
    elif [[ "${SET_GPS}" -eq 2 ]]; then
      ps_plan_args "${TARGET}" -GPS:GPSLatitude= -GPS:GPSLongitude=
    fi
    if [[ "${SIDE}" -eq 1 && "${PROTECTED}" -eq 1 ]]; then
      mapfile -t _ef < <(edit_fields)
      [[ -n "${_ef[1]}" ]] && IN="${IN%)}; hidden in PhotoShell where the RAW holds it: ${_ef[1]//,/, })"
    elif [[ "${SIDE}" -eq 1 ]]; then
      # (and from the RAW itself, where it holds a field the edit clears)
      while IFS= read -r _del; do
        if [[ "${_del}" == gps ]]; then
          ps_plan_args "${file}" -GPS:GPSLatitude= -GPS:GPSLongitude=
        elif [[ -n "${_del}" ]]; then
          ps_plan_args "${file}" "${_del}"
        fi
      done < <(raw_clear_args "${file}")
    fi
    ps_log "  PLAN  ${file##*/}${IN}"
    ps_ok
    continue
  fi
  choose_target "${file}"
  IN=""
  [[ "${SIDE}" -eq 1 ]] && IN=" (in ${TARGET##*/})"
  # (a protected camera file is only ever written through its sidecar, whatever reached this loop)
  if [[ "${PROTECTED}" -eq 1 && "${SIDE}" -eq 0 ]] && _ps_is_camera_file "${file}" \
     && [[ "$(ps_write_kind "${file}")" != "file" ]]; then
    ps_log "  FAIL  ${file##*/} (a protected camera file: Protect RAW originals)"
    ps_fail
    continue
  fi
  # Protect RAW originals: the markers' change is journaled before the sidecar write, made current after
  JOURNAL=0
  if [[ "${PROTECTED}" -eq 1 && "${SIDE}" -eq 1 ]]; then
    mapfile -t _ef < <(edit_fields)
    if ! HIDING="$(python3 -I "${_PS_LIB_DIR}/raw_protect.py" stage-edit "${file}" "${_ef[0]}" "${_ef[1]}")"; then
      ps_log "  FAIL  ${file##*/}${IN} (its markers couldn't be changed)"
      ps_fail
      continue
    fi
    JOURNAL=1
  fi
  if ! write_file "${TARGET}"; then
    [[ "${JOURNAL}" -eq 1 ]] && python3 -I "${_PS_LIB_DIR}/raw_protect.py" abort "${file}"
    ps_log "  FAIL  ${file##*/}${IN} (exiftool could not write it)"
    ps_fail
    continue
  fi
  if [[ "${SET_GPS}" -ne 0 ]] && ! write_gps "${TARGET}"; then
    [[ "${JOURNAL}" -eq 1 ]] && python3 -I "${_PS_LIB_DIR}/raw_protect.py" abort "${file}"
    ps_log "  FAIL  ${file##*/}${IN} (exiftool could not write its GPS position)"
    ps_fail
    continue
  fi
  if [[ "${JOURNAL}" -eq 1 ]]; then
    python3 -I "${_PS_LIB_DIR}/raw_protect.py" commit "${file}"
    [[ -n "${HIDING}" ]] && IN=" (in ${TARGET##*/}; hidden in PhotoShell: ${HIDING// /, })"
  elif [[ -f "$(dirname -- "${file}")/.photoshell/hidden.json" ]]; then
    # (not protected: the edit's values are the photo's own now, and its markers for those fields go)
    mapfile -t _ef < <(edit_fields)
    python3 -I "${_PS_LIB_DIR}/raw_protect.py" written "${file}" ${_ef[0]//,/ } ${_ef[1]//,/ } || true
  fi
  if [[ "${SIDE}" -eq 1 && "${PROTECTED}" -eq 0 ]]; then
    if ! clear_in_raw "${file}"; then
      ps_log "  FAIL  ${file##*/}${IN} (a cleared field couldn't be removed from the RAW file itself)"
      ps_fail
      continue
    fi
    [[ -n "${RAW_NOTE}" ]] && IN=" (in ${TARGET##*/}${RAW_NOTE})"
  fi
  if [[ "${GPS_NOTE}" == "GPS in XMP;"* ]]; then
    # written (and undoable), but the file now holds two positions
    ps_log "  FAIL  ${file##*/}: ${GPS_NOTE}"
    ps_fail
    continue
  fi
  missing=""
  long=""
  if [[ "${#T_TAGS[@]}" -gt 0 ]]; then
    report="$(not_stored "${TARGET}")"
    missing="$(grep -v '^long ' <<< "${report}" || true)"
    long="$(grep '^long ' <<< "${report}" | sed 's/^long //' || true)"
  fi
  if [[ "${SET_GPS}" -ne 0 ]] && ! gps_stored "${TARGET}"; then
    missing="${missing:+${missing}$'\n'}GPS position"
  fi
  if [[ -n "${missing}" ]]; then
    ps_log "  FAIL  ${file##*/}${IN}: not stored (the file type can't hold it): ${missing//$'\n'/, }"
    ps_fail
    continue
  fi
  if [[ -n "${long}" ]]; then
    ps_log "  OK    ${file##*/}${IN}${GPS_NOTE}; too long for IPTC (kept whole in XMP): ${long//$'\n'/, }"
  else
    ps_log "  OK    ${file##*/}${IN}${GPS_NOTE}"
  fi
  ps_ok
done < "${LIST}"

ps_log "Edited: ${PS_OK}, failed: ${PS_FAILED}"
ps_exit_status
