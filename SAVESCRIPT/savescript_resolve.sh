# savescript_resolve.sh: save-path resolvers for SaveScript. Sourced by the
# control script; POSIX sh (dash, mksh, toybox), no GNU-only tools.
#
# A spec of @<name> in an EMU_ line calls `sb_res_<name> <package>`, which
# prints zero or more absolute DEVICE paths, one per line (no SB_ROOT prefix),
# and always returns 0. No output means the location isn't configured. A line
# "-<path>" names a file or folder inside those paths to leave out.
# Files are read as "$SB_ROOT/<path>". Internal storage is read through
# /data/media/0, SD cards through /storage/<uuid>. Paths can contain spaces.
# Helpers are prefixed sbr_ and their variables _sbr_ to stay out of the
# caller's way.

SBR_MEDIA=/data/media/0

# Hex digit to its value.
sbr_hexval() {
  case $1 in
    [0-9]) echo "$1" ;;
    [Aa]) echo 10 ;; [Bb]) echo 11 ;; [Cc]) echo 12 ;;
    [Dd]) echo 13 ;; [Ee]) echo 14 ;; [Ff]) echo 15 ;;
  esac
}

# Percent-decode $1. Malformed escapes and %00 are kept as they are.
sbr_pct_decode() {
  _sbr_s=$1 _sbr_o=
  while :; do
    case $_sbr_s in *%*) ;; *) break ;; esac
    _sbr_o=$_sbr_o${_sbr_s%%\%*}
    _sbr_s=${_sbr_s#*%}
    _sbr_h=${_sbr_s%"${_sbr_s#??}"}
    case $_sbr_h in
      [0-9A-Fa-f][0-9A-Fa-f]) ;;
      *) _sbr_o=$_sbr_o% ; continue ;;
    esac
    _sbr_s=${_sbr_s#??}
    case $_sbr_h in
      2[Ff]) _sbr_o=$_sbr_o/ ;;
      3[Aa]) _sbr_o=$_sbr_o: ;;
      20) _sbr_o="$_sbr_o " ;;
      00) _sbr_o=$_sbr_o%00 ;;
      *)
        _sbr_n=$(( $(sbr_hexval "${_sbr_h%?}") * 16 + $(sbr_hexval "${_sbr_h#?}") ))
        _sbr_o=$_sbr_o$(printf "\\$((_sbr_n / 64))$((_sbr_n / 8 % 8))$((_sbr_n % 8))")
        ;;
    esac
  done
  printf '%s\n' "$_sbr_o$_sbr_s"
}

# Map an app-visible path to the path root reads (/sdcard -> /data/media/0).
sbr_dev_path() {
  case $1 in
    /storage/emulated/0|/storage/emulated/0/*) _sbr_p=$SBR_MEDIA${1#/storage/emulated/0} ;;
    /storage/self/primary|/storage/self/primary/*) _sbr_p=$SBR_MEDIA${1#/storage/self/primary} ;;
    /sdcard|/sdcard/*) _sbr_p=$SBR_MEDIA${1#/sdcard} ;;
    /mnt/sdcard|/mnt/sdcard/*) _sbr_p=$SBR_MEDIA${1#/mnt/sdcard} ;;
    /*) _sbr_p=$1 ;;
    *) return 1 ;;
  esac
  while :; do
    case $_sbr_p in */) _sbr_p=${_sbr_p%/} ;; *) break ;; esac
  done
  printf '%s\n' "${_sbr_p:-/}"
}

# SAF tree URI (content://<authority>/tree/<volume>%3A<path>[/document/...])
# or a plain path to a device path. Prints nothing if it can't be mapped.
sbr_saf_path() {
  case $1 in
    content://*/tree/*) ;;
    /*) sbr_dev_path "$1"; return ;;
    *) return 1 ;;
  esac
  _sbr_t=${1#content://*/tree/}
  _sbr_t=$(sbr_pct_decode "${_sbr_t%%/document/*}")
  case $_sbr_t in *:*) ;; *) return 1 ;; esac
  _sbr_v=${_sbr_t%%:*} _sbr_r=${_sbr_t#*:}
  case $_sbr_v in
    primary) _sbr_b=$SBR_MEDIA ;;
    home) _sbr_b=$SBR_MEDIA/Documents ;;
    raw) sbr_dev_path "$_sbr_r"; return ;;
    ''|*[!0-9A-Fa-f-]*) return 1 ;;
    *) _sbr_b=/storage/$_sbr_v ;;
  esac
  sbr_dev_path "$_sbr_b/$_sbr_r"
}

# Value of <string name="$2"> in the app's shared_prefs; the default
# <pkg>_preferences.xml first, then any other file.
sbr_pref_string() {
  for _sbr_f in "${SB_ROOT:-}/data/data/$1/shared_prefs/$1_preferences.xml" \
      "${SB_ROOT:-}/data/data/$1/shared_prefs/"*.xml; do
    [ -f "$_sbr_f" ] || continue
    _sbr_x=$(sed -n "s|.*<string name=\"$2\">\([^<]*\)</string>.*|\1|p" "$_sbr_f" | head -n 1)
    [ -n "$_sbr_x" ] || continue
    printf '%s\n' "$_sbr_x" | sed 's/&amp;/\&/g; s/&quot;/"/g; s/&apos;/'"'"'/g; s/&lt;/</g; s/&gt;/>/g'
    return 0
  done
  return 1
}

# First <string> of <set name="$2"> in the app's shared_prefs.
sbr_pref_set_first() {
  for _sbr_f in "${SB_ROOT:-}/data/data/$1/shared_prefs/$1_preferences.xml" \
      "${SB_ROOT:-}/data/data/$1/shared_prefs/"*.xml; do
    [ -f "$_sbr_f" ] || continue
    _sbr_x=$(sed -n "/<set name=\"$2\">/,/<\/set>/s|.*<string>\([^<]*\)</string>.*|\1|p" "$_sbr_f" | head -n 1)
    [ -n "$_sbr_x" ] || continue
    printf '%s\n' "$_sbr_x" | sed 's/&amp;/\&/g'
    return 0
  done
  return 1
}

# value attribute of <boolean name="$2" .../> (true/false), empty if unset.
sbr_pref_bool() {
  for _sbr_f in "${SB_ROOT:-}/data/data/$1/shared_prefs/$1_preferences.xml" \
      "${SB_ROOT:-}/data/data/$1/shared_prefs/"*.xml; do
    [ -f "$_sbr_f" ] || continue
    _sbr_x=$(sed -n "s|.*<boolean name=\"$2\" value=\"\([a-z]*\)\".*|\1|p" "$_sbr_f" | head -n 1)
    [ -n "$_sbr_x" ] && { echo "$_sbr_x"; return 0; }
  done
  return 1
}

# ---- PPSSPP (Gold, Duo, free): memstick from files/memstick_dir.txt --------

sbr_ppsspp_memstick() {
  _sbr_m="${SB_ROOT:-}/data/data/$1/files/memstick_dir.txt"
  if [ -f "$_sbr_m" ]; then
    sbr_saf_path "$(tr -d '\r\n' < "$_sbr_m")"
  elif [ -d "${SB_ROOT:-}$SBR_MEDIA/Android/data/$1/files/PSP" ] &&
      [ ! -d "${SB_ROOT:-}$SBR_MEDIA/PSP" ]; then
    echo "$SBR_MEDIA/Android/data/$1/files"
  else
    echo "$SBR_MEDIA"
  fi
}

sb_res_ppsspp_saves() {
  _sbr_ms=$(sbr_ppsspp_memstick "$1")
  [ -n "$_sbr_ms" ] && echo "${_sbr_ms%/}/PSP/SAVEDATA"
  return 0
}

sb_res_ppsspp_states() {
  _sbr_ms=$(sbr_ppsspp_memstick "$1")
  [ -n "$_sbr_ms" ] && echo "${_sbr_ms%/}/PSP/PPSSPP_STATE"
  return 0
}

# ---- Azahar / Azahar Plus / Lime3DS: user dir from CITRA_DIRECTORY ---------

sbr_azahar_userdir() {
  _sbr_u=$(sbr_pref_string "$1" CITRA_DIRECTORY) ||
    _sbr_u=$(sbr_pref_string "$1" LIME3DS_DIRECTORY) || return 1
  sbr_saf_path "$_sbr_u"
}

# Prints "-$1/<name>" for each entry of folder $1 that isn't one of $2...
sbr_skip_except() {
  _sbr_sk=$1; shift
  ls -A "${SB_ROOT:-}$_sbr_sk" 2>/dev/null | while IFS= read -r _sbr_e; do
    for _sbr_k; do [ "$_sbr_e" = "$_sbr_k" ] && continue 2; done
    printf '%s\n' "-$_sbr_sk/$_sbr_e"
  done
}

# sdmc holds the 3DS SD card. Saves live in "Nintendo 3DS" (title/<high>/<low>/data
# and extdata; source: Azahar archive_source_sd_savedata.cpp, archive_extsavedata.cpp),
# for the CTGP-7 mod in CTGP-7/savefs and the copy it keeps in CTGP-7savebak, and for
# the Mario Kart 64 port in 3ds/MK64/eeprom.bin (all seen on the user's Thor; the
# port's ROM and assets next to it stay out). Everything else there is homebrew, mods
# or LayeredFS files (3ds, luma, cias, mod repos) and is printed as "-<path>" to leave
# it out, unless AZAHAR_FULL_SDMC=1. nand keeps system saves and shared extdata
# (nand/data/<id0>/sysdata and extdata, archive_systemsavedata.cpp).
sbr_azahar_sdmc_skip() {
  [ "${AZAHAR_FULL_SDMC:-0}" = 1 ] && return 0
  sbr_skip_except "$1" 'Nintendo 3DS' CTGP-7 CTGP-7savebak 3ds
  sbr_skip_except "$1/CTGP-7" savefs
  sbr_skip_except "$1/3ds" MK64
  sbr_skip_except "$1/3ds/MK64" eeprom.bin
}

sb_res_azahar_saves() {
  _sbr_ud=$(sbr_azahar_userdir "$1")
  [ -n "$_sbr_ud" ] || return 0
  echo "$_sbr_ud/sdmc"
  echo "$_sbr_ud/nand"
  sbr_azahar_sdmc_skip "$_sbr_ud/sdmc"
  return 0
}

sb_res_azahar_states() {
  _sbr_ud=$(sbr_azahar_userdir "$1")
  [ -n "$_sbr_ud" ] && echo "$_sbr_ud/states"
  return 0
}

# ---- melonDS: app saves folder plus sram_dir when use_rom_dir is false -----

sb_res_melonds_saves() {
  _sbr_in=$SBR_MEDIA/Android/data/$1/files/saves
  echo "$_sbr_in"
  [ "$(sbr_pref_bool "$1" use_rom_dir)" = false ] || return 0
  _sbr_sd=$(sbr_pref_set_first "$1" sram_dir) || return 0
  _sbr_sd=$(sbr_saf_path "$_sbr_sd") && [ -n "$_sbr_sd" ] &&
    [ "$_sbr_sd" != "$_sbr_in" ] && echo "$_sbr_sd"
  return 0
}

# States share the save folder unless save_state_location is internal_dir.
sb_res_melonds_states() {
  [ "$(sbr_pref_string "$1" save_state_location)" = internal_dir ] &&
    echo "$SBR_MEDIA/Android/data/$1/files/savestates"
  return 0
}

# ---- Dolphin: GC + Wii saves, StateSaves; legacy /sdcard/dolphin-emu -------

sbr_dolphin_base() {
  _sbr_db=$SBR_MEDIA/Android/data/$1/files
  if [ ! -d "${SB_ROOT:-}$_sbr_db" ] && [ -d "${SB_ROOT:-}$SBR_MEDIA/dolphin-emu" ]; then
    _sbr_db=$SBR_MEDIA/dolphin-emu
  fi
  echo "$_sbr_db"
}

sb_res_dolphin_saves() {
  _sbr_db=$(sbr_dolphin_base "$1")
  echo "$_sbr_db/GC"
  echo "$_sbr_db/Wii"
}

sb_res_dolphin_states() {
  echo "$(sbr_dolphin_base "$1")/StateSaves"
}

# ---- RetroArch: savefile_directory / savestate_directory from retroarch.cfg

# Last value of key $2 in cfg $1, quotes stripped.
sbr_cfg_value() {
  sed -n "s/^[[:space:]]*$2[[:space:]]*=[[:space:]]*//p" "$1" | tail -n 1 |
    sed 's/[[:space:]]*$//; s/^"\(.*\)"$/\1/' | tr -d '\r'
}

# $1 package, $2 cfg key, $3 default subfolder (saves|states).
sbr_retroarch_dir() {
  _sbr_v=
  for _sbr_c in "$SBR_MEDIA/Android/data/$1/files/retroarch.cfg" \
      "$SBR_MEDIA/RetroArch/retroarch.cfg"; do
    if [ -f "${SB_ROOT:-}$_sbr_c" ]; then
      _sbr_v=$(sbr_cfg_value "${SB_ROOT:-}$_sbr_c" "$2")
      break
    fi
  done
  # "default", empty, ":" (app dir) and "~" fall back like RetroArch does;
  # it also ignores a value that isn't an existing directory.
  case $_sbr_v in
    ''|default|:*|'~'*) _sbr_v= ;;
    *) _sbr_v=$(sbr_dev_path "$_sbr_v") && [ -d "${SB_ROOT:-}$_sbr_v" ] || _sbr_v= ;;
  esac
  if [ -n "$_sbr_v" ]; then echo "$_sbr_v"; return 0; fi
  _sbr_n=0
  for _sbr_d in "$SBR_MEDIA/RetroArch/$3" "$SBR_MEDIA/Android/data/$1/files/$3"; do
    [ -d "${SB_ROOT:-}$_sbr_d" ] && { echo "$_sbr_d"; _sbr_n=1; }
  done
  [ "$_sbr_n" = 1 ] || echo "$SBR_MEDIA/RetroArch/$3"
}

sb_res_retroarch_saves() { sbr_retroarch_dir "$1" savefile_directory saves; }

sb_res_retroarch_states() { sbr_retroarch_dir "$1" savestate_directory states; }
