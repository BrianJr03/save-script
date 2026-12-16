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

# ---- Peanuts Native, Banana Native, Asterwake: Android/data/<pkg>/files/saves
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

# ---- PC games (GameHub Lite, GameNative, DroidDeck): Wine prefixes ----------
# Each app keeps one Wine prefix (a fake Windows C: drive) per container or per game,
# all in its own private folder (seen on the user's Thor):
#   GameHub Lite  files/usr/home/containers/<n>/drive_c
#                 files/usr/home/virtual_containers/<id>/drive_c (Wine user steamuser)
#   GameNative    files/imagefs_shared/home/<xuser-STEAM_<appid>|xuser-CUSTOM_GAME_<n>>/.wine/drive_c
#                 (Wine user xuser; files/imagefs/home is a link to imagefs_shared/home)
#   DroidDeck     files/linuxfs/root/.local/share/Steam/steamapps/compatdata/<id>/pfx/drive_c
#                 (Wine user steamuser; a Linux rootfs with real Steam, see SBR_DD_STEAM)
# GameHub's components/ and GameNative's proton/*/base_prefix and components/ are
# templates with no saves and are never read. A prefix links to the whole device
# (dosdevices/z: is /), so no link is ever followed: every folder printed has no link
# anywhere below /data/data/<package>, and links inside a save folder are left out.
#
# sb_res_wine_saves prints the save folders themselves, from an allow-list (the rest of
# a prefix is never read):
#   users/<user>/AppData/Roaming/<X>, AppData/Local/<X>, AppData/LocalLow/<X>
#   users/<user>/Documents/<X>, Documents/My Games/<X> (any case), Saved Games/<X>
#   users/Public/Documents/<X>
#   <X>/<Y> instead of <X> for a folder that holds one folder per game: GSE Saves and
#   Goldberg* (<Y> is the appid or game, not "settings") and Rockstar Games (<Y> is
#   "GTA IV", "GTA V", ...; not its Launcher or Social Club)
#   Program Files (x86)/Steam/userdata/<steam id>/<appid> (and Program Files/...)
#   DroidDeck's own Steam: <Steam root>/userdata/<steam id>/<appid>, when it has a file
#   (real Steam makes an empty one for every game played)
#   DroidDeck's native Linux games, which have no prefix (#85): see sbr_linux_home
# Left out: AppData's Microsoft, Temp, CEF, EasyAntiCheat (anti-cheat service),
# UnrealEngine (engine cache), wine_gecko and wine_mono (Wine's own downloads),
# GameAnalytics (telemetry), nwjs and User Data (browser runtime data), dxvk (shader
# cache) and fex-emu (the x86 emulator's cache, both seen in DroidDeck) and
# AppData/Local/Steam; Documents/Downloads, Music, Pictures, Templates, Videos; files
# directly in those folders (dd_vcredist*.txt); any <X> or <Y> with "cache" or "crash"
# in its name; and Steam's appids 7 (client config), 760 (screenshots) and 241100
# (controller configs). Names are compared in any case. Inside a save folder, links and
# folders named *cache*, CrashDumps, Crashes, Crash Reports or CrashReports are printed
# as "-<path>" to leave them out. A container whose name has a ":" is skipped (":" ends
# the container in a games key), and a folder whose name has a tab, newline or carriage
# return is printed as a "!" line instead, which the control script logs as an error.

# Lowercase names between "|" (a name can have spaces).
SBR_WINE_DENY='|microsoft|temp|cef|easyanticheat|unrealengine|wine_gecko|wine_mono|gameanalytics|nwjs|user data|dxvk|fex-emu|'
SBR_WINE_DOCS_DENY='|downloads|music|pictures|templates|videos|'
# The AppData list before #72, for sbr_wine_retired_of.
SBR_WINE_DENY_OLD='|microsoft|temp|cef|'
# DroidDeck's Steam root, below /data/data/<package>/. Its compatdata/<id> prefixes are
# Steam games (<id> the appid) or non-Steam shortcuts (<id> 2^31 or more); compatdata/0
# is Proton's default prefix, never a game's.
SBR_DD_STEAM=files/linuxfs/root/.local/share/Steam
# DroidDeck's Linux home (root's), below /data/data/<package>/, for native Linux games.
SBR_DD_HOME=files/linuxfs/root
# Folders in it that hold no game's saves: the desktop's, graphics' and the x86
# emulators' own (lowercase, between "|"). Names starting with droiddeck or "." and
# Steam's own (steam, steam-*, steamos*, ...) are left out too, and so are those with
# cache or crash in them.
SBR_LINUX_DENY='|applications|autostart|box64|box86|dconf|dxvk|fex|fex-emu|flatpak|fontconfig|gtk-2.0|gtk-3.0|gtk-4.0|gvfs-metadata|ibus|icons|keyrings|lutris|menus|mesa|mime|nvidia|procps|proton|pulse|systemd|trash|umu|unity3d|vkd3d|vkd3d-proton|vulkan|wine|xdg-desktop-portal|'
SBR_TAB=$(printf '\t')
SBR_CR=$(printf '\r')
SBR_NL='
'

# True when no part of device path $2 below device folder $1 is a link.
sbr_no_link() {
  _sbr_lb=${SB_ROOT:-}$1; _sbr_lr=${2#"$1"}; _sbr_lr=${_sbr_lr#/}
  while [ -n "$_sbr_lr" ]; do
    _sbr_lb=$_sbr_lb/${_sbr_lr%%/*}
    [ -L "$_sbr_lb" ] && return 1
    case $_sbr_lr in */*) _sbr_lr=${_sbr_lr#*/} ;; *) _sbr_lr= ;; esac
  done
  return 0
}

# sbr_lower_v <text> sets _sbr_lv to its lowercase (ASCII letters only). The wine scanner
# lowercases every folder name it looks at, hundreds per emulator, so it doesn't fork where
# the shell can do it itself: mksh's typeset -l (declared, then assigned: "typeset -l v=$1"
# leaves the first letter alone in some mksh R59 scripts). Elsewhere (dash) tr (#82).
if [ "$(typeset -l _sbr_t 2>/dev/null; _sbr_t=Q; printf '%s' "$_sbr_t")" = q ]; then
  sbr_lower_v() { typeset -l _sbr_l; _sbr_l=$1; _sbr_lv=$_sbr_l; }
else
  sbr_lower_v() { _sbr_lv=$(printf '%s\n' "$1" | tr 'ABCDEFGHIJKLMNOPQRSTUVWXYZ' 'abcdefghijklmnopqrstuvwxyz'); }
fi
sbr_lower() { sbr_lower_v "$1"; printf '%s\n' "$_sbr_lv"; }

# True when $1 has a tab, a newline or a carriage return.
sbr_has_ctrl() {
  case $1 in *"$SBR_TAB"*|*"$SBR_NL"*|*"$SBR_CR"*) return 0 ;; esac
  return 1
}

# True when $1 is a folder (host path) and not a link.
sbr_real_dir() { [ -d "$1" ] && [ ! -L "$1" ]; }

# The drive_c folders (device paths) of package $1's prefixes.
sbr_wine_prefixes() {
  _sbr_wb=/data/data/$1
  for _sbr_wd in "${SB_ROOT:-}$_sbr_wb/files/usr/home/containers"/* \
      "${SB_ROOT:-}$_sbr_wb/files/usr/home/virtual_containers"/* \
      "${SB_ROOT:-}$_sbr_wb/files/imagefs_shared/home"/* \
      "${SB_ROOT:-}$_sbr_wb/$SBR_DD_STEAM/steamapps/compatdata"/*; do
    case $_sbr_wd in
      */files/imagefs_shared/home/*) _sbr_wc=$_sbr_wd/.wine/drive_c ;;
      */steamapps/compatdata/*)
        case ${_sbr_wd##*/} in 0|*[!0-9]*) continue ;; esac
        _sbr_wc=$_sbr_wd/pfx/drive_c ;;
      *) _sbr_wc=$_sbr_wd/drive_c ;;
    esac
    [ -d "$_sbr_wc" ] || continue
    case ${_sbr_wd##*/} in *:*) continue ;; esac
    _sbr_wc=${_sbr_wc#"${SB_ROOT:-}"}
    if sbr_has_ctrl "$_sbr_wc"; then
      printf '!skipped a container with a tab or newline in its name in %s\n' "$_sbr_wb/files"
      continue
    fi
    sbr_no_link "$_sbr_wb" "$_sbr_wc" && printf '%s\n' "$_sbr_wc"
  done
  return 0
}

# Prints save folder $1 (a device path, its parent $2 already checked for links) and
# the "-" lines for what's left out inside it, or a "!" line when it can't be listed.
sbr_wine_unit() {
  _sbr_uh=${SB_ROOT:-}$1
  sbr_real_dir "$_sbr_uh" || return 0
  if sbr_has_ctrl "$1"; then
    printf '!skipped a folder with a tab or newline in its name in %s\n' "$2"
    return 0
  fi
  printf '%s\n' "$1"
  find "$_sbr_uh" -mindepth 1 \( -type l -o -type d \( -iname '*cache*' -o -iname crashdumps \
      -o -iname crashes -o -iname 'crash reports' -o -iname crashreports \) -prune \) -print 2>/dev/null |
    while IFS= read -r _sbr_ux; do
      # A name with a glob character can't be an exclude pattern, and one with a
      # newline comes in pieces: those stay in (a link is never followed anyway).
      case $_sbr_ux in "$_sbr_uh"/*) ;; *) continue ;; esac
      case $_sbr_ux in *[][*?\\]*) continue ;; esac
      sbr_cut "$_sbr_ux"
    done
}

# True when lowercase name $2 is in list $1 (see SBR_WINE_DENY) or has cache or crash in it.
sbr_wine_skip() {
  case $1 in *"|$2|"*) return 0 ;; esac
  case $2 in *cache*|*crash*) return 0 ;; esac
  return 1
}

# For a folder that holds one folder per game (lowercase name $1), prints the list of
# its children that aren't games; fails for any other folder.
sbr_wine_split() {
  case $1 in
    'gse saves'|goldberg*) _sbr_ws='|settings|' ;;
    'rockstar games') [ -z "${SBR_WINE_OLD:-}" ] || return 1; _sbr_ws='|launcher|social club|' ;;
    *) return 1 ;;
  esac
}

# One unit per <X> folder in device folder $1, but those list $2 names (see
# SBR_WINE_DENY) and those with cache or crash in their name. A folder of per-game
# folders (sbr_wine_split) gives one unit per game folder in it instead.
sbr_wine_each() {
  sbr_real_dir "${SB_ROOT:-}$1" || return 0
  for _sbr_eh in "${SB_ROOT:-}$1"/*; do
    sbr_real_dir "$_sbr_eh" || continue
    sbr_lower_v "${_sbr_eh##*/}"; _sbr_en=$_sbr_lv
    sbr_wine_skip "$2" "$_sbr_en" && continue
    if sbr_wine_split "$_sbr_en"; then
      _sbr_es=$_sbr_ws
      for _sbr_gh in "$_sbr_eh"/*; do
        sbr_real_dir "$_sbr_gh" || continue
        sbr_lower_v "${_sbr_gh##*/}"
        sbr_wine_skip "$_sbr_es" "$_sbr_lv" && continue
        sbr_wine_unit "${_sbr_gh#"${SB_ROOT:-}"}" "$1"
      done
    else
      sbr_wine_unit "${_sbr_eh#"${SB_ROOT:-}"}" "$1"
    fi
  done
}

# The save folders of prefix drive_c $1 (a device path).
sbr_wine_drive() {
  for _sbr_dh in "${SB_ROOT:-}$1/users"/*; do
    sbr_real_dir "$_sbr_dh" || continue
    _sbr_du=${_sbr_dh#"${SB_ROOT:-}"}
    if [ "${_sbr_du##*/}" = Public ]; then
      sbr_wine_each "$_sbr_du/Documents" "$SBR_WINE_DOCS_DENY"
      continue
    fi
    if sbr_real_dir "$_sbr_dh/AppData"; then
      sbr_wine_each "$_sbr_du/AppData/Roaming" "$SBR_WINE_DENY"
      sbr_wine_each "$_sbr_du/AppData/Local" "${SBR_WINE_DENY}steam|"
      sbr_wine_each "$_sbr_du/AppData/LocalLow" "$SBR_WINE_DENY"
    fi
    if sbr_real_dir "$_sbr_dh/Documents"; then
      for _sbr_dg in "$_sbr_dh/Documents"/*; do
        sbr_real_dir "$_sbr_dg" && sbr_lower_v "${_sbr_dg##*/}" && [ "$_sbr_lv" = 'my games' ] &&
          sbr_wine_each "${_sbr_dg#"${SB_ROOT:-}"}" '|'
      done
      sbr_wine_each "$_sbr_du/Documents" "${SBR_WINE_DOCS_DENY}my games|"
    fi
    sbr_wine_each "$_sbr_du/Saved Games" '|'
  done
  for _sbr_ds in "Program Files (x86)" "Program Files"; do
    _sbr_dsd=$1/$_sbr_ds/Steam/userdata
    sbr_real_dir "${SB_ROOT:-}$_sbr_dsd" && sbr_no_link "$1" "$_sbr_dsd" || continue
    for _sbr_dh in "${SB_ROOT:-}$_sbr_dsd"/*/*; do
      sbr_real_dir "$_sbr_dh" && sbr_real_dir "${_sbr_dh%/*}" || continue
      case ${_sbr_dh##*/} in ''|*[!0-9]*|7|760|241100) continue ;; esac
      sbr_wine_unit "${_sbr_dh#"${SB_ROOT:-}"}" "$_sbr_dsd"
    done
  done
}

sb_res_wine_saves() {
  sbr_wine_prefixes "$1" | while IFS= read -r _sbr_wp; do
    case $_sbr_wp in
      '!'*) printf '%s\n' "$_sbr_wp" ;;
      *) sbr_wine_drive "$_sbr_wp" ;;
    esac
  done
  sbr_wine_steam_userdata "$1"
  sbr_linux_home "$1"
  return 0
}

# ---- DroidDeck's native Linux games (#85) ----
# A native Linux game has no prefix: it keeps its saves in root's home in DroidDeck's
# rootfs (files/linuxfs/root), owned by the app like the rest of it (seen on the user's
# Thor: Antivirus Survivors in .local/share/AntivirusSurvivors). sbr_linux_home prints,
# for package $1, each of these folders that holds a file:
#   .local/share/<X>             (Godot's godot/app_userdata/<game> is the unit godot)
#   .config/<X>
#   .config/unity3d/<company>    (Unity's, one unit per company like LocalLow/<company>)
# but those SBR_LINUX_DENY names, Steam's own, those starting with droiddeck or "." and those
# with cache or crash in their name. Steam's root (.local/share/Steam) is never read
# here. No link is followed, as in a prefix.
sbr_linux_home() {
  _sbr_hb=/data/data/$1
  _sbr_hh=$_sbr_hb/$SBR_DD_HOME
  sbr_real_dir "${SB_ROOT:-}$_sbr_hh" && sbr_no_link "$_sbr_hb" "$_sbr_hh" || return 0
  for _sbr_hd in .local/share .config .config/unity3d; do
    sbr_real_dir "${SB_ROOT:-}$_sbr_hh/$_sbr_hd" && sbr_no_link "$_sbr_hh" "$_sbr_hh/$_sbr_hd" || continue
    for _sbr_hx in "${SB_ROOT:-}$_sbr_hh/$_sbr_hd"/*; do
      sbr_real_dir "$_sbr_hx" || continue
      sbr_linux_skip "$_sbr_hd" "${_sbr_hx##*/}" && continue
      [ -n "$(find "$_sbr_hx" -type f 2>/dev/null | head -n 1)" ] || continue
      sbr_wine_unit "${_sbr_hx#"${SB_ROOT:-}"}" "$_sbr_hh/$_sbr_hd"
    done
  done
}

# True when folder name $2 in $1 (.local/share, .config or .config/unity3d) of the Linux
# home is not a game's (see sbr_linux_home).
sbr_linux_skip() {
  case $2 in ''|.*) return 0 ;; esac
  sbr_lower_v "$2"
  case $_sbr_lv in *cache*|*crash*) return 0 ;; esac
  [ "$1" = .config/unity3d ] && return 1
  # Steam's own (steam, steam-runtime, steamtinkerlaunch), not a game like SteamWorld Dig.
  case $_sbr_lv in droiddeck*|steam|steam[-_.]*|steamos*|steamtinkerlaunch) return 0 ;; esac
  sbr_wine_skip "$SBR_LINUX_DENY" "$_sbr_lv"
}

# DroidDeck's userdata/<steam id>/<appid> folders (device paths) that hold a file, in
# package $1's Steam root (SBR_DD_STEAM), with the same appids left out as in a prefix.
sbr_wine_steam_userdata() {
  _sbr_sb=/data/data/$1
  _sbr_su=$_sbr_sb/$SBR_DD_STEAM/userdata
  sbr_real_dir "${SB_ROOT:-}$_sbr_su" && sbr_no_link "$_sbr_sb" "$_sbr_su" || return 0
  for _sbr_sh in "${SB_ROOT:-}$_sbr_su"/*/*; do
    sbr_real_dir "$_sbr_sh" && sbr_real_dir "${_sbr_sh%/*}" || continue
    _sbr_si=${_sbr_sh%/*}
    case ${_sbr_si##*/} in ''|*[!0-9]*) continue ;; esac
    case ${_sbr_sh##*/} in ''|*[!0-9]*|7|760|241100) continue ;; esac
    [ -n "$(find "$_sbr_sh" -type f 2>/dev/null | head -n 1)" ] || continue
    sbr_wine_unit "${_sbr_sh#"${SB_ROOT:-}"}" "$_sbr_su"
  done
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

sbr_lower_hex() { sbr_lower_v "$1"; printf '%s\n' "$_sbr_lv"; }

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

# ---- Peanuts Native, Banana Native, Asterwake ----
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

# ---- PC games (GameHub Lite, GameNative, DroidDeck) ----
# Each folder sb_res_wine_saves prints is one unit of kind pc, keyed
#   <container>:<path in drive_c>
# The container is containers/<n> or virtual_containers/<id> (GameHub Lite), the
# home folder's name, xuser-STEAM_<appid> or xuser-CUSTOM_GAME_<n> (GameNative), or
# compatdata/<id> (DroidDeck); it never has a ":". DroidDeck's own Steam userdata is
# steam:userdata/<steam id>/<appid> (container "steam", outside any prefix), and its
# native Linux games' folders are linux:<path in root's home> (container "linux", #85):
# linux:.local/share/AntivirusSurvivors, linux:.config/unity3d/<company>. The path
# in drive_c leaves out users/<Wine user>/, so the same
# game's key ends the same in both apps (steamuser, xuser): AppData/Roaming/Balatro,
# Documents/My Games/NieR_Automata. users/Public stays (users/Public/Documents/<X>), and
# so does Program Files (x86)/Steam/userdata/<steam id>/<appid>. Example:
#   virtual_containers/7281:AppData/Roaming/Balatro
sb_games_wine() {
  [ "$2" = saves ] || return 0
  _sbr_pk=$(sbr_wine_key "$1" "$3") && sbr_unit "$_sbr_pk" pc "${SB_ROOT:-}$3"
  return 0
}

# $1 package, $2 a save folder's device path -> its key. Fails for a path outside the
# prefixes sb_res_wine_saves reads.
sbr_wine_key() {
  _sbr_kf=/data/data/$1/files
  case $2 in
    /data/data/"$1/$SBR_DD_STEAM"/userdata/?*/?*)
      _sbr_kr=${2#/data/data/"$1/$SBR_DD_STEAM"/}
      case $_sbr_kr in userdata/*/*/*) return 1 ;; esac
      printf 'steam:%s\n' "$_sbr_kr"; return 0 ;;
    /data/data/"$1/$SBR_DD_STEAM"/steamapps/compatdata/*) ;;
    /data/data/"$1/$SBR_DD_HOME"/.local/share/?*|/data/data/"$1/$SBR_DD_HOME"/.config/?*)
      _sbr_kr=${2#/data/data/"$1/$SBR_DD_HOME"/}
      case $_sbr_kr in
        .local/share/*/*|.config/unity3d/*/*) return 1 ;;
        .config/unity3d/?*) ;;
        .config/*/*) return 1 ;;
      esac
      printf 'linux:%s\n' "$_sbr_kr"; return 0 ;;
  esac
  case $2 in
    /data/data/"$1/$SBR_DD_STEAM"/steamapps/compatdata/*/pfx/drive_c/?*)
      _sbr_kr=${2#/data/data/"$1/$SBR_DD_STEAM"/steamapps/}; _sbr_kc=compatdata/ ;;
    "$_sbr_kf"/usr/home/containers/*/drive_c/?*) _sbr_kr=${2#"$_sbr_kf"/usr/home/}; _sbr_kc=containers/ ;;
    "$_sbr_kf"/usr/home/virtual_containers/*/drive_c/?*) _sbr_kr=${2#"$_sbr_kf"/usr/home/}; _sbr_kc=virtual_containers/ ;;
    "$_sbr_kf"/imagefs_shared/home/*/.wine/drive_c/?*) _sbr_kr=${2#"$_sbr_kf"/imagefs_shared/home/}; _sbr_kc= ;;
    *) return 1 ;;
  esac
  _sbr_kr=${_sbr_kr#"$_sbr_kc"}
  _sbr_kc=$_sbr_kc${_sbr_kr%%/*}; _sbr_kr=${_sbr_kr#*/}
  case $_sbr_kr in .wine/drive_c/*) _sbr_kr=${_sbr_kr#.wine/} ;; pfx/drive_c/*) _sbr_kr=${_sbr_kr#pfx/} ;; esac
  case $_sbr_kr in drive_c/?*) _sbr_kr=${_sbr_kr#drive_c/} ;; *) return 1 ;; esac
  case $_sbr_kr in
    users/Public/*) ;;
    users/*/?*) _sbr_kr=${_sbr_kr#users/*/} ;;
  esac
  printf '%s:%s\n' "$_sbr_kc" "$_sbr_kr"
}

# $1 package, $2 the device path of a file in a save folder -> "<drive_c>\t<save folder>"
# (device paths: the prefix's drive_c and the save folder), by the allow-list of
# sb_res_wine_saves, from the path alone: a restore can put back a game whose folder
# isn't in the prefix yet. Fails for a file in no save folder
# (loose files in Documents, Microsoft, caches, Steam's appid 7, ...), a container with
# a ":" and a path with a tab, newline, carriage return or an empty, "." or ".." part.
# Nothing on the device is read.
sbr_wine_unit_of() {
  _sbr_of=/data/data/$1/files
  case $2 in
    /data/data/"$1/$SBR_DD_STEAM"/userdata/?*/?*/?*)
      sbr_wine_userdata_of "/data/data/$1/$SBR_DD_STEAM" "$2"; return ;;
    /data/data/"$1/$SBR_DD_STEAM"/steamapps/compatdata/?*/pfx/drive_c/?*)
      _sbr_ob=/data/data/$1/$SBR_DD_STEAM/steamapps/compatdata; _sbr_ow=pfx/drive_c ;;
    /data/data/"$1/$SBR_DD_HOME"/.local/share/?*/?*|/data/data/"$1/$SBR_DD_HOME"/.config/?*/?*)
      sbr_linux_unit_of "/data/data/$1/$SBR_DD_HOME" "$2"; return ;;
    "$_sbr_of"/usr/home/containers/?*/drive_c/?*) _sbr_ob=$_sbr_of/usr/home/containers; _sbr_ow=drive_c ;;
    "$_sbr_of"/usr/home/virtual_containers/?*/drive_c/?*) _sbr_ob=$_sbr_of/usr/home/virtual_containers; _sbr_ow=drive_c ;;
    "$_sbr_of"/imagefs_shared/home/?*/.wine/drive_c/?*) _sbr_ob=$_sbr_of/imagefs_shared/home; _sbr_ow=.wine/drive_c ;;
    *) return 1 ;;
  esac
  sbr_has_ctrl "$2" && return 1
  _sbr_or=${2#"$_sbr_ob"/}; _sbr_oc=${_sbr_or%%/*}; _sbr_or=${_sbr_or#*/}
  case $_sbr_oc in *:*) return 1 ;; esac
  case $_sbr_ob in */steamapps/compatdata) case $_sbr_oc in 0|*[!0-9]*) return 1 ;; esac ;; esac
  case $_sbr_or in "$_sbr_ow"/?*) _sbr_or=${_sbr_or#"$_sbr_ow"/} ;; *) return 1 ;; esac
  case /$_sbr_or/ in *//*|*/./*|*/../*) return 1 ;; esac
  _sbr_ou=$_sbr_ob/$_sbr_oc/$_sbr_ow
  _sbr_os=$IFS; IFS=/; set -f
  # shellcheck disable=SC2086
  set -- $_sbr_or
  IFS=$_sbr_os; set +f
  # The save folder ends at part _sbr_od: one <X> in a listed folder (one <Y> deeper for
  # GSE Saves and Goldberg*), or userdata/<steam id>/<appid>.
  _sbr_od=0
  if [ "$1" = users ] && [ $# -ge 4 ]; then
    if [ "$2" = Public ]; then
      [ "$3" = Documents ] && sbr_wine_of_each 4 "$SBR_WINE_DOCS_DENY" "$4" "$5"
    else
      case $3/$4 in
        AppData/Roaming|AppData/LocalLow) [ $# -ge 5 ] && sbr_wine_of_each 5 "$SBR_WINE_DENY" "$5" "$6" ;;
        AppData/Local) [ $# -ge 5 ] && sbr_wine_of_each 5 "${SBR_WINE_DENY}steam|" "$5" "$6" ;;
        "Saved Games"/*) sbr_wine_of_each 4 '|' "$4" "$5" ;;
        Documents/*)
          sbr_lower_v "$4"
          if [ "$_sbr_lv" = 'my games' ]; then
            [ $# -ge 5 ] && sbr_wine_of_each 5 '|' "$5" "$6"
          else
            sbr_wine_of_each 4 "${SBR_WINE_DOCS_DENY}my games|" "$4" "$5"
          fi ;;
      esac
    fi
  elif [ $# -ge 5 ] && [ "$2/$3" = Steam/userdata ]; then
    case $1 in "Program Files (x86)"|"Program Files") ;; *) return 1 ;; esac
    case $5 in *[!0-9]*|7|760|241100) ;; *) _sbr_od=5 ;; esac
  fi
  # A file inside the folder: at least one part below it.
  [ "$_sbr_od" -gt 0 ] && [ $# -gt "$_sbr_od" ] || return 1
  _sbr_oi=0
  while [ $_sbr_oi -lt $_sbr_od ]; do
    _sbr_oi=$((_sbr_oi + 1))
    eval "_sbr_ou=\$_sbr_ou/\${$_sbr_oi}"
  done
  printf '%s\t%s\n' "$_sbr_ob/$_sbr_oc/$_sbr_ow" "$_sbr_ou"
}

# For sbr_wine_unit_of: $2 a file below DroidDeck's Steam root $1 (a device path) in
# userdata/<steam id>/<appid>/ -> "<Steam root>\t<that folder>". Fails for other appids
# (7, 760, 241100), names that aren't numbers and a path with a control character or
# an empty, "." or ".." part.
sbr_wine_userdata_of() {
  sbr_has_ctrl "$2" && return 1
  _sbr_or=${2#"$1"/userdata/}
  case /$_sbr_or/ in *//*|*/./*|*/../*) return 1 ;; esac
  _sbr_oi=${_sbr_or%%/*}; _sbr_or=${_sbr_or#*/}
  _sbr_oa=${_sbr_or%%/*}; _sbr_or=${_sbr_or#*/}
  case $_sbr_oi in ''|*[!0-9]*) return 1 ;; esac
  case $_sbr_oa in ''|*[!0-9]*|7|760|241100) return 1 ;; esac
  [ -n "$_sbr_or" ] || return 1
  printf '%s\t%s\n' "$1" "$1/userdata/$_sbr_oi/$_sbr_oa"
}

# For sbr_wine_unit_of: $2 a file below DroidDeck's Linux home $1 (a device path) in one
# of sbr_linux_home's folders -> "<home>\t<that folder>". Fails for a folder it leaves
# out (Steam's root among them) and a path with a control character or an empty, "." or
# ".." part.
sbr_linux_unit_of() {
  sbr_has_ctrl "$2" && return 1
  _sbr_or=${2#"$1"/}
  case /$_sbr_or/ in *//*|*/./*|*/../*) return 1 ;; esac
  case $_sbr_or in
    .local/share/*) _sbr_ou=.local/share ;;
    .config/unity3d/*/*) _sbr_ou=.config/unity3d ;;
    .config/*) _sbr_ou=.config ;;
    *) return 1 ;;
  esac
  _sbr_or=${_sbr_or#"$_sbr_ou"/}
  _sbr_ox=${_sbr_or%%/*}
  # A file inside the folder: at least one part below it.
  case $_sbr_or in */?*) ;; *) return 1 ;; esac
  sbr_linux_skip "$_sbr_ou" "$_sbr_ox" && return 1
  printf '%s\t%s\n' "$1" "$1/$_sbr_ou/$_sbr_ox"
}

# $1 package, $2 the device path of a file that is in no save folder now
# (sbr_wine_unit_of fails) but was in one before #72: under a folder #72 left out
# (EasyAntiCheat, UnrealEngine, wine_gecko, wine_mono, GameAnalytics, nwjs, User Data),
# or in Rockstar Games but not in a game's folder (Launcher, Social Club, files directly
# in it). Prints the folder no longer backed up: <X>, Rockstar Games/<child> or Rockstar
# Games itself. Fails for every other path, which a restore keeps refusing. Nothing on
# the device is read.
sbr_wine_retired_of() {
  sbr_wine_unit_of "$1" "$2" > /dev/null && return 1
  _sbr_rv=$(SBR_WINE_OLD=1; SBR_WINE_DENY=$SBR_WINE_DENY_OLD; sbr_wine_unit_of "$1" "$2") || return 1
  _sbr_rv=${_sbr_rv#*"$SBR_TAB"}
  sbr_lower_v "${_sbr_rv##*/}"
  if [ "$_sbr_lv" = 'rockstar games' ]; then
    _sbr_rr=${2#"$_sbr_rv"/}
    case $_sbr_rr in */*) _sbr_rv=$_sbr_rv/${_sbr_rr%%/*} ;; esac
  fi
  printf '%s\n' "$_sbr_rv"
}

# For sbr_wine_unit_of: <X> ($3) at part $1 is a save folder unless list $2 (see
# SBR_WINE_DENY) names it or it has cache or crash in its name; a folder of per-game
# folders (sbr_wine_split) takes its child <Y> ($4) instead. -> _sbr_od.
sbr_wine_of_each() {
  sbr_lower_v "$3"; _sbr_ox=$_sbr_lv
  sbr_wine_skip "$2" "$_sbr_ox" && return 0
  if sbr_wine_split "$_sbr_ox"; then
    _sbr_oy=$_sbr_ws
    sbr_lower_v "$4"
    [ -n "$4" ] && ! sbr_wine_skip "$_sbr_oy" "$_sbr_lv" && _sbr_od=$(($1 + 1))
  else
    _sbr_od=$1
  fi
  return 0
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
