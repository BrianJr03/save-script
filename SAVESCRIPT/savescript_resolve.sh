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

# ---- Peanuts Native, Banana Native: Android/data/<pkg>/files/saves ---------
# Each game's save is saves/<title id> (seen on the user's Thor). The <name>.lock
# files beside them aren't data and are left out. The games (.nup files in
# ROMs/switch*), the apps' packs and anything else in files/ are never listed.
sb_res_nxnative_saves() {
  _sbr_ns=$SBR_MEDIA/Android/data/$1/files/saves
  echo "$_sbr_ns"
  for _sbr_nl in "${SB_ROOT:-}$_sbr_ns"/*.lock; do
    [ -f "$_sbr_nl" ] || continue
    case ${_sbr_nl##*/} in *[][*?\\]*) continue ;; esac
    printf '%s\n' "-$_sbr_ns/${_sbr_nl##*/}"
  done
  return 0
}

# ---- Game scanners (the games command) -------------------------------------
#
# sb_games_<name> <package> <saves|states> <folder> lists the units in one of an
# emulator's save or state folders (a folder its EMU_ line resolves to), one per
# line:
#   <key><TAB><kind><TAB><device path>
# kind is save, state, shared or card. A unit kept in several files or folders
# gets one line per path, its main path first. Each file belongs to the unit
# with the longest path above it; a file under none of them isn't listed. A
# line "-<path>" (no tab) takes a path out of the unit around it. Keys are
# exact text (title ids, game codes, file names); the games command skips a
# line whose key has a tab, a "|" or both quote characters. "_shared" is
# data that no one game owns; in a states folder its kind is state. Like the
# resolvers, scanners read files as "$SB_ROOT/<path>", print device paths and
# always return 0. Their helpers take and print SB_ROOT paths; sbr_unit and
# sbr_cut take SB_ROOT off.
#
# sb_games_for <saves spec> prints the scanner name for an EMU_ line's <saves>
# spec, or nothing (then each folder is one _shared unit).

SBR_H='[0-9A-Fa-f]'
SBR_H8=$SBR_H$SBR_H$SBR_H$SBR_H$SBR_H$SBR_H$SBR_H$SBR_H

sb_games_for() {
  _sbr_gn=
  case $1 in
    @*_saves) _sbr_gn=${1#@}; _sbr_gn=${_sbr_gn%_saves} ;;
    */nand/user/save|*/nand/user/save/) _sbr_gn=switch ;;
    */memcards|*/memcards/) _sbr_gn=memcards ;;
  esac
  [ -n "$_sbr_gn" ] && command -v "sb_games_$_sbr_gn" > /dev/null 2>&1 && echo "$_sbr_gn"
  return 0
}

sbr_unit() { printf '%s\t%s\t%s\n' "$1" "$2" "${3#"${SB_ROOT:-}"}"; }

sbr_cut() { printf '%s\n' "-${1#"${SB_ROOT:-}"}"; }

# The _shared unit for folder $2 ($1 saves|states). An empty .nomedia marker
# file isn't data, so it's left out.
sbr_games_shared() {
  if [ "$1" = states ]; then sbr_unit _shared state "$2"; else sbr_unit _shared shared "$2"; fi
  [ -e "$2/.nomedia" ] && sbr_cut "$2/.nomedia"
  return 0
}

sbr_lower_hex() { printf '%s\n' "$1" | tr ABCDEF abcdef; }

# 8 hex digits to the 4 characters they spell, when those are capital letters
# and digits (a Wii game code: 534d4e45 is SMNE). Fails otherwise.
sbr_hex_code() {
  case $1 in $SBR_H8) ;; *) return 1 ;; esac
  _sbr_cs=$1 _sbr_co=
  while [ -n "$_sbr_cs" ]; do
    _sbr_cp=${_sbr_cs%"${_sbr_cs#??}"}
    _sbr_cs=${_sbr_cs#??}
    case $_sbr_cp in
      3[0-9]|4[1-9A-Fa-f]|5[0-9Aa]) ;;
      *) return 1 ;;
    esac
    _sbr_cn=$(( $(sbr_hexval "${_sbr_cp%?}") * 16 + $(sbr_hexval "${_sbr_cp#?}") ))
    _sbr_co=$_sbr_co$(printf "\\$((_sbr_cn / 64))$((_sbr_cn / 8 % 8))$((_sbr_cn % 8))")
  done
  printf '%s\n' "$_sbr_co"
}

# ---- Dolphin ----
# GC: the GCI files of a GCI folder (GC/<region>/Card A), one unit per game,
# key = game code + maker code from the file's first 6 bytes (GM4E01); each raw
# memory card (GC/*.raw but SRAM.raw) is a card. Wii: title/<high>/<low>/data
# of disc games (00010000), channels (00010001) and disc games that save as a
# channel (00010004: Mario Kart Wii), one unit per game, key = the game code its
# low id spells (SMNE), else the low id. Installed content (title/*/*/content)
# is left out. The rest of GC and Wii (SRAM.raw, shared2, system menu data) is
# _shared. StateSaves: <game id>.sNN[.dtm] under the game's key (the Wii code
# when that game has a Wii save folder), the rest (lastState.sav) _shared.
sb_games_dolphin() {
  case $2:${3##*/} in
    saves:GC) sbr_games_gc "${SB_ROOT:-}$3" ;;
    saves:Wii) sbr_games_wii "${SB_ROOT:-}$3" ;;
    states:*) sbr_games_dolphin_states "${SB_ROOT:-}$3" ;;
  esac
  sbr_games_shared "$2" "${SB_ROOT:-}$3"
}

sbr_games_gc() {
  for _sbr_gf in "$1"/*/*/*.gci; do
    [ -f "$_sbr_gf" ] || continue
    _sbr_gk=$(dd if="$_sbr_gf" bs=6 count=1 2>/dev/null)
    case $_sbr_gk in
      [0-9A-Z][0-9A-Z][0-9A-Z][0-9A-Z][0-9A-Z][0-9A-Z]) ;;
      *) _sbr_gk=${_sbr_gf##*/} ;;
    esac
    sbr_unit "$_sbr_gk" save "$_sbr_gf"
  done
  for _sbr_gf in "$1"/*.raw; do
    [ -f "$_sbr_gf" ] && [ "${_sbr_gf##*/}" != SRAM.raw ] && sbr_unit "${_sbr_gf##*/}" card "$_sbr_gf"
  done
  return 0
}

sbr_games_wii() {
  for _sbr_wt in "$1"/title/*/*; do
    [ -d "$_sbr_wt" ] || continue
    [ -d "$_sbr_wt/content" ] && sbr_cut "$_sbr_wt/content"
    case ${_sbr_wt%/*} in */00010000|*/00010001|*/00010004) ;; *) continue ;; esac
    [ -d "$_sbr_wt/data" ] || continue
    _sbr_wk=$(sbr_hex_code "${_sbr_wt##*/}") || _sbr_wk=${_sbr_wt##*/}
    sbr_unit "$_sbr_wk" save "$_sbr_wt/data"
  done
  return 0
}

sbr_games_dolphin_states() {
  _sbr_dw=' '
  for _sbr_wt in "${1%/*}"/Wii/title/00010000/* "${1%/*}"/Wii/title/00010001/* \
      "${1%/*}"/Wii/title/00010004/*; do
    [ -d "$_sbr_wt/data" ] || continue
    _sbr_wk=$(sbr_hex_code "${_sbr_wt##*/}") && _sbr_dw="$_sbr_dw$_sbr_wk "
  done
  for _sbr_sf in "$1"/*; do
    [ -f "$_sbr_sf" ] || continue
    _sbr_sn=${_sbr_sf##*/}
    case $_sbr_sn in ?*.s[0-9][0-9]|?*.s[0-9][0-9].*) ;; *) continue ;; esac
    _sbr_sk=${_sbr_sn%%.*}
    case $_sbr_sk in [0-9A-Z][0-9A-Z][0-9A-Z][0-9A-Z][0-9A-Z][0-9A-Z]) ;; *) continue ;; esac
    case $_sbr_dw in *" ${_sbr_sk%??} "*) _sbr_sk=${_sbr_sk%??} ;; esac
    sbr_unit "$_sbr_sk" state "$_sbr_sf"
  done
  return 0
}

# ---- Azahar / Azahar Plus / Lime3DS ----
# sdmc: "Nintendo 3DS/<id0>/<id1>/title/<high>/<low>/data", key = the title id
# <high><low> (0004000000055d00). Extdata (extdata/00000000/<id>) joins the
# title its id comes from (0000055D -> 0004000000055d00). CTGP-7's savefs and
# CTGP-7savebak are key CTGP-7, the Mario Kart 64 port's eeprom.bin key MK64.
# The rest of sdmc and nand (system saves, shared extdata) is _shared; the
# resolver and EXCLUDE_ lines already leave out installed games and mods.
# states: <TITLE ID>.<slot>.cst under the title's key.
sb_games_azahar() {
  case $2:${3##*/} in
    saves:sdmc) sbr_games_3ds_sdmc "${SB_ROOT:-}$3" ;;
    states:*)
      for _sbr_af in "${SB_ROOT:-}$3"/*.cst; do
        [ -f "$_sbr_af" ] || continue
        _sbr_ak=${_sbr_af##*/}; _sbr_ak=${_sbr_ak%%.*}
        case $_sbr_ak in $SBR_H8$SBR_H8) sbr_unit "$(sbr_lower_hex "$_sbr_ak")" state "$_sbr_af" ;; esac
      done ;;
  esac
  sbr_games_shared "$2" "${SB_ROOT:-}$3"
}

sbr_games_3ds_sdmc() {
  for _sbr_ad in "$1/Nintendo 3DS"/*/*/title/*/*/data; do
    [ -d "$_sbr_ad" ] || continue
    _sbr_al=${_sbr_ad%/data}
    _sbr_ak=${_sbr_al%/*}; _sbr_ak=${_sbr_ak##*/}${_sbr_al##*/}
    case $_sbr_ak in $SBR_H8$SBR_H8) sbr_unit "$(sbr_lower_hex "$_sbr_ak")" save "$_sbr_ad" ;; esac
  done
  for _sbr_ad in "$1/Nintendo 3DS"/*/*/extdata/00000000/*; do
    [ -d "$_sbr_ad" ] || continue
    _sbr_ak=$(sbr_lower_hex "${_sbr_ad##*/}")
    case $_sbr_ak in
      00$SBR_H$SBR_H$SBR_H$SBR_H$SBR_H$SBR_H) sbr_unit "00040000${_sbr_ak#00}00" save "$_sbr_ad" ;;
      *) sbr_unit "extdata-$_sbr_ak" save "$_sbr_ad" ;;
    esac
  done
  [ -d "$1/CTGP-7/savefs" ] && sbr_unit CTGP-7 save "$1/CTGP-7/savefs"
  [ -d "$1/CTGP-7savebak" ] && sbr_unit CTGP-7 save "$1/CTGP-7savebak"
  [ -f "$1/3ds/MK64/eeprom.bin" ] && sbr_unit MK64 save "$1/3ds/MK64/eeprom.bin"
  return 0
}

# ---- PPSSPP ----
# SAVEDATA/<game id><suffix> folders (ULUS10041DATA00, ULUS10041SYSDATA), key =
# the 9-character game id, else the folder name. A game's SYSDATA folders come
# after its others, so its main path is a save folder. PPSSPP_STATE:
# <game id>_<version>_<slot>.ppst (and .jpg) under the game's key.
sb_games_ppsspp() {
  if [ "$2" = saves ]; then
    sbr_games_psp_dirs "${SB_ROOT:-}$3" 1
    sbr_games_psp_dirs "${SB_ROOT:-}$3" 2
  else
    for _sbr_pf in "${SB_ROOT:-}$3"/*; do
      [ -f "$_sbr_pf" ] || continue
      _sbr_pn=${_sbr_pf##*/}
      case $_sbr_pn in
        [A-Z][A-Z][A-Z][A-Z][0-9][0-9][0-9][0-9][0-9]_*) sbr_unit "${_sbr_pn%%_*}" state "$_sbr_pf" ;;
      esac
    done
  fi
  sbr_games_shared "$2" "${SB_ROOT:-}$3"
}

# $1 SAVEDATA, $2 1 (folders but SYSDATA) or 2 (SYSDATA folders).
sbr_games_psp_dirs() {
  for _sbr_pd in "$1"/*; do
    [ -d "$_sbr_pd" ] || continue
    _sbr_pn=${_sbr_pd##*/}
    case $_sbr_pn in *SYSDATA) _sbr_ps=2 ;; *) _sbr_ps=1 ;; esac
    [ "$_sbr_ps" = "$2" ] || continue
    case $_sbr_pn in
      [A-Z][A-Z][A-Z][A-Z][0-9][0-9][0-9][0-9][0-9]*) sbr_unit "${_sbr_pn%"${_sbr_pn#?????????}"}" save "$_sbr_pd" ;;
      *) sbr_unit "$_sbr_pn" save "$_sbr_pd" ;;
    esac
  done
  return 0
}

# ---- RetroArch ----
# Files in the save or state folder and in its core folders (sorted by core:
# mGBA/<name>.srm), key = the path inside the folder without the extension
# (mGBA/Super Metroid (USA)). <name>.state* files (.state1, .state.auto,
# .state1.png) are states of <name>. Anything deeper (a core's own folders) is
# _shared.
sb_games_retroarch() {
  _sbr_rd=${SB_ROOT:-}$3
  for _sbr_rf in "$_sbr_rd"/* "$_sbr_rd"/*/*; do
    [ -f "$_sbr_rf" ] || continue
    _sbr_rb=${_sbr_rf##*/}
    _sbr_rk=${_sbr_rf#"$_sbr_rd"/}; _sbr_rk=${_sbr_rk%"$_sbr_rb"}
    if [ "$2" = states ]; then _sbr_rt=state; else _sbr_rt=save; fi
    case $_sbr_rb in
      ?*.state*) _sbr_rt=state; _sbr_rb=${_sbr_rb%.state*} ;;
      ?*.*) _sbr_rb=${_sbr_rb%.*} ;;
    esac
    sbr_unit "$_sbr_rk$_sbr_rb" "$_sbr_rt" "$_sbr_rf"
  done
  sbr_games_shared "$2" "$_sbr_rd"
}

# ---- melonDS ----
# <name>.sav, key <name>; states <name>.mlN (and their screenshots) next to the
# saves or in the state folder. Nothing else is listed: the custom save folder
# can be the ROM folder.
sb_games_melonds() {
  for _sbr_mf in "${SB_ROOT:-}$3"/*; do
    [ -f "$_sbr_mf" ] || continue
    _sbr_mb=${_sbr_mf##*/}
    case $2:$_sbr_mb in
      saves:?*.sav) sbr_unit "${_sbr_mb%.sav}" save "$_sbr_mf" ;;
      *:?*.ml[0-9]*) sbr_unit "${_sbr_mb%.ml[0-9]*}" state "$_sbr_mf" ;;
    esac
  done
  return 0
}

# ---- Memory card folders (NetherSX2 / AetherSX2, DuckStation) ----
# Every card (file, or folder for a folder card) is a card unit keyed by its
# name; a card holds many games. States are keyed by the game's serial:
# "SLUS-21274 (BAD71B2D).01.p2s" and DuckStation's "SCUS-94163_1.sav" give
# SLUS-21274 and SCUS-94163.
sb_games_memcards() {
  for _sbr_cf in "${SB_ROOT:-}$3"/*; do
    [ -e "$_sbr_cf" ] || continue
    _sbr_ck=${_sbr_cf##*/}
    if [ "$2" = saves ]; then sbr_unit "$_sbr_ck" card "$_sbr_cf"; continue; fi
    [ -f "$_sbr_cf" ] || continue
    _sbr_ck=${_sbr_ck%%.*}; _sbr_ck=${_sbr_ck%%" ("*}
    case $_sbr_ck in ?*_[0-9]|?*_[0-9][0-9]|?*_resume) _sbr_ck=${_sbr_ck%_*} ;; esac
    sbr_unit "$_sbr_ck" state "$_sbr_cf"
  done
  sbr_games_shared "$2" "${SB_ROOT:-}$3"
}

# ---- Peanuts Native, Banana Native ----
# saves/<title id> (16 hex digits), <title id>_device (a game's device save) and
# their .work folders (the working copies the app swaps into them on a commit) are
# one unit keyed by the title id, the game's own folder first. Anything else in the
# folder is _shared.
sb_games_nxnative() {
  [ "$2" = saves ] || return 0
  for _sbr_nd in "${SB_ROOT:-}$3"/*; do
    [ -d "$_sbr_nd" ] || continue
    _sbr_nk=${_sbr_nd##*/}; _sbr_nk=${_sbr_nk%.work}; _sbr_nk=${_sbr_nk%_device}
    case $_sbr_nk in $SBR_H8$SBR_H8) sbr_unit "$_sbr_nk" save "$_sbr_nd" ;; esac
  done
  sbr_games_shared saves "${SB_ROOT:-}$3"
}

# ---- Switch (Eden, Citron, Sudachi, yuzu) ----
# nand/user/save/<save type>/<user id>/<title id>: key = the title id, every
# user's folder for it in the one unit. The rest is _shared.
sb_games_switch() {
  for _sbr_xd in "${SB_ROOT:-}$3"/*/*/*; do
    [ -d "$_sbr_xd" ] || continue
    case ${_sbr_xd##*/} in $SBR_H8$SBR_H8) sbr_unit "${_sbr_xd##*/}" save "$_sbr_xd" ;; esac
  done
  sbr_games_shared "$2" "${SB_ROOT:-}$3"
}
