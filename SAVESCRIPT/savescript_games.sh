# savescript_games.sh: the games command (each emulator's games, for picking which
# ones to back up). Sourced by savescript_ctl.sh, which has the config, resolve_emu,
# build_manifest and the log; POSIX sh (dash, mksh, toybox).
#
# games [emu|all] writes savescript_games.txt next to savescript_ctl.sh (a temp file,
# then a rename). Lines are tab separated:
#   GAMES  <unix time>  <savescript version>                      (first line)
#   EMU    <emu> <scanned|not_installed|no_folder|disabled> <unix time of its scan>
#   GAME   <emu> <key> <kind> <bytes> <mtime> <path> <name or ->
# Each EMU line comes before its emulator's GAME lines. "all" (the default) scans the
# enabled emulators and adds a disabled line for every other EMU_ line, each EMU line
# with the time of that run. "games <emu>" (#83) scans that one (one that isn't enabled
# only gets its disabled line) and keeps the others' lines from the file there
# (games_merge): kept emulators keep their own scan time, so it can be older than the
# GAMES time. Before 0.1.7 an EMU line had 3 fields and "games <emu>" wrote only that
# emulator. kind is save, state, shared, card or pc; a game's states are separate
# state lines with the same key. bytes is the total size of the unit's files, mtime
# the newest one's unix time, path the unit's main device path (no SB_ROOT), name
# UTF-8. Keys are exact text with no tab, no "|" and not both quote characters; a
# unit whose key breaks that is skipped and logged (its files stay in the unit
# around it, usually _shared). The units come from the scanners in
# savescript_resolve.sh (sb_games_<name>); files left out by EXCLUDE_ lines or a
# resolver are never listed. games_units is also what a per-game backup builds on.
#
# PC games (GameHub Lite, GameNative; the wine scanner in savescript_resolve.sh) use the
# same 8 fields, with kind pc and the container in the key:
#   GAME  <emu> <container>:<path in drive_c> pc <bytes> <mtime> <path> <name>
# for example
#   GAME  gamehub_lite  virtual_containers/7281:AppData/Roaming/Balatro  pc  31744  1764000000
#         /data/data/gamehub.lite/files/usr/home/virtual_containers/7281/drive_c/users/steamuser/AppData/Roaming/Balatro
#         Balatro
# <container> (containers/<n>, virtual_containers/<id>, xuser-STEAM_<appid>,
# xuser-CUSTOM_GAME_<n>) never has a ":", so the key splits at its first one. The path in
# drive_c leaves out users/<Wine user>/ (steamuser, xuser), so one game's keys end the
# same in both apps. The name is the folder's own name. One unit is one save folder.

GAMESF=$HERE/savescript_games.txt

# $1 emu -> $W/units (scanner lines for its save and state folders, see
# savescript_resolve.sh), $W/srcs and $W/excl (its folders and what's left out, for
# walk_args), GSCAN (scanner name or empty). Fails without a usable EMU_ line.
games_units() {
  resolve_emu "$1" || return 1
  : > "$W/groots"; : > "$W/srcs.all"; : > "$W/rexcl"
  while IFS="$TAB" read -r kind st p; do
    case $st in
      ok) ;;
      error) log "error $1 $p"; continue ;;
      exclude) printf '%s\n' "${p#/}" >> "$W/rexcl"; continue ;;
      *) continue ;;
    esac
    # A state folder that is also a save folder is scanned once, as saves.
    [ $kind = states ] && grep -qxF "saves$TAB$p" "$W/groots" && continue
    printf '%s\t%s\n' $kind "$p" >> "$W/groots"
    printf '%s\n' "${p#/}" >> "$W/srcs.all"
  done < "$W/resolved"
  LC_ALL=C sort -u "$W/srcs.all" | awk '{ for (i = 1; i <= n; i++) if (index($0, k[i] "/") == 1) next; k[++n] = $0; print }' > "$W/srcs"
  (
    LC_ALL=C; export LC_ALL
    [ -r "$RESOLVER" ] && . "$RESOLVER" > /dev/null 2>&1 && sc=$(sb_games_for "$SAVES_SPEC") || sc=
    echo "$sc" > "$W/gscan"
    while IFS="$TAB" read -r kind p; do
      if [ -n "$sc" ]; then "sb_games_$sc" "$PKG" $kind "$p"
      elif [ $kind = states ]; then printf '_shared\tstate\t%s\n' "$p"
      else printf '_shared\tshared\t%s\n' "$p"
      fi
    done < "$W/groots"
  ) > "$W/units" 2>/dev/null
  GSCAN=$(cat "$W/gscan" 2>/dev/null)
  build_excludes "$1"
  cat "$W/rexcl" >> "$W/excl"
  return 0
}

# Size, mtime and path (tab separated, path relative to the root) of every file in
# $W/srcs, without entering what $W/excl leaves out, to $1. Sizes and times only:
# no hashing. -> 1 when a file could not be read (what was read is still in $1).
games_walk() {
  gw=$1; gw_rc=0
  walk_args
  set --
  while IFS= read -r a; do set -- "$@" "$a"; done < "$W/walk"
  ( cd "$R/" && find "$@" -type f -print0 ) > "$W/f0" 2>/dev/null || gw_rc=1
  case $STAT_KIND in
    c) each_file "$R/" "$gw" stat -c "%s$TAB%Y$TAB%n" || gw_rc=1 ;;
    f) each_file "$R/" "$gw" stat -f "%z$TAB%m$TAB%N" || gw_rc=1 ;;
    *) tr '\000' '\n' < "$W/f0" | sed "s/^/-$TAB-$TAB/" > "$gw" ;;
  esac
  [ -s "$W/excl" ] && filter_manifest "$gw"
  return $gw_rc
}

# od's decimal bytes on stdin -> a printf format (octal escapes, %%, \\) for awk.
GAMES_ENC_FN='
  function o(v) { return sprintf("\\%03o", v) }
  function ch(c,  s) { s = sprintf("%c", c); if (s == "\\") return "\\\\"; if (s == "%") return "%%"; return s }
  function enc(c) {
    if (c < 32 || c == 127 || (c >= 128 && c < 160)) c = 32
    if (c < 128) return ch(c)
    if (c < 2048) return o(192 + int(c / 64)) o(128 + c % 64)
    if (c < 65536) return o(224 + int(c / 4096)) o(128 + int(c / 64) % 64) o(128 + c % 64)
    return o(240 + int(c / 262144)) o(128 + int(c / 4096) % 64) o(128 + int(c / 64) % 64) o(128 + c % 64)
  }
  function esc(s,  r, i, c) {
    r = ""
    for (i = 1; i <= length(s); i++) {
      c = substr(s, i, 1)
      if (c < " " || c == "\177") c = " "
      r = r ((c == "\\") ? "\\\\" : (c == "%") ? "%%" : c)
    }
    return r
  }'
GAMES_ENC=$GAMES_ENC_FN'
  { for (i = 1; i <= NF; i++) b[n++] = $i + 0 }'

# Prints the printf format $1 as text, trimmed. The leading space keeps a name that
# starts with "-" from reading as an option.
games_print() { printf " $1\n" | sed 's/^ *//; s/ *$//'; }

# Text of a string in file $1 at byte $2, at most $3 bytes, up to the first NUL. $4 is
# be or le (UTF-16) or latin1. Control characters become spaces.
games_text() {
  games_print "$(od -An -v -tu1 -j "$2" -N "$3" "$1" 2>/dev/null | awk -v e="$4" "$GAMES_ENC"'
    END {
      for (i = 0; i < n; i++) {
        if (e == "latin1") c = b[i]
        else { if (i + 1 >= n) break; c = (e == "be") ? b[i] * 256 + b[i + 1] : b[i + 1] * 256 + b[i]; i++ }
        if (c == 0) break
        if (c >= 55296 && c < 56320 && e != "latin1" && i + 2 < n) {
          lo = (e == "be") ? b[i + 1] * 256 + b[i + 2] : b[i + 2] * 256 + b[i + 1]
          if (lo >= 56320 && lo < 57344) { c = 65536 + (c - 55296) * 1024 + (lo - 56320); i += 2 } else c = 65533
        } else if (c >= 55296 && c < 57344) c = 65533
        s = s enc(c)
      }
      print s
    }')"
}

# TITLE of PARAM.SFO $1 (UTF-8): header \0PSF, key table at 0x08, data table at 0x0C,
# entry count at 0x10, 16-byte entries from 0x14 (key offset, format, length, max, data
# offset; little endian).
games_sfo_title() {
  games_print "$(od -An -v -tu1 -N 65536 "$1" 2>/dev/null | awk "$GAMES_ENC"'
    function u16(p) { return b[p] + b[p + 1] * 256 }
    function u32(p) { return u16(p) + u16(p + 2) * 65536 }
    END {
      if (n < 20 || b[0] != 0 || b[1] != 80 || b[2] != 83 || b[3] != 70) exit
      for (e = 0; e < u32(16) && 36 + e * 16 <= n; e++) {
        p = 20 + e * 16; k = ""
        for (j = u32(8) + u16(p); j < n && b[j] != 0 && length(k) < 16; j++) k = k ch(b[j])
        if (k != "TITLE") continue
        d = u32(12) + u32(p + 12)
        for (j = d; j < d + u32(p + 4) && j < n && b[j] != 0; j++) s = s ((b[j] < 32 || b[j] == 127) ? " " : (b[j] < 128) ? ch(b[j]) : o(b[j]))
        print s; exit
      }
    }')"
}

# The name in GCI file $1: the first comment line (at 0x40 + the offset in 0x3C).
# Japanese saves (region J) use Shift-JIS, which toybox can't convert: none.
games_gci_name() {
  set -- "$1" $(od -An -v -tu1 -N 64 "$1" 2>/dev/null)
  [ $# = 65 ] && [ "$5" != 74 ] || return 0
  games_text "$1" $((64 + ${62} * 16777216 + ${63} * 65536 + ${64} * 256 + ${65})) 32 latin1
}

# $1 scanner, $2 key, $3 the name source the units awk picked (gci|wii|smdh|sfo|-),
# $4 its path. Prints the name, or nothing.
games_name() {
  case $2 in _shared) return 0 ;; esac
  case $1:$3 in
    dolphin:gci) games_gci_name "$R$4" ;;
    dolphin:wii)
      [ "$(dd if="$R$4/banner.bin" bs=4 count=1 2>/dev/null)" = WIBN ] && games_text "$R$4/banner.bin" 32 64 be ;;
    azahar:*)
      case $2 in CTGP-7) echo CTGP-7; return 0 ;; MK64) echo 'Mario Kart 64'; return 0 ;; esac
      [ "$3" = smdh ] && [ "$(dd if="$R$4/icon" bs=4 count=1 2>/dev/null)" = SMDH ] || return 0
      n=$(games_text "$R$4/icon" 520 128 le)
      [ -n "$n" ] || n=$(games_text "$R$4/icon" 8 128 le)
      printf '%s\n' "$n" ;;
    ppsspp:sfo) [ -f "$R$4/PARAM.SFO" ] && games_sfo_title "$R$4/PARAM.SFO" ;;
    switch:*) games_switch_name "$2" ;;
    nxnative:*) games_switch_name "$2" ;;
    retroarch:*) printf '%s\n' "${2##*/}" ;;
    melonds:*) printf '%s\n' "$2" ;;
    wine:*) games_pc_name "$2" ;;
  esac
}

# ---- PC game names ----
# games_pc_name <key> prints a PC unit's name (#76). The folder's own name unless one of
# these finds a better one, first hit wins:
#   1. A unit named by a Steam app id (GSE Saves/<appid>, Goldberg*/<appid>,
#      Steam/userdata/<id>/<appid>), every unit of GameNative's xuser-STEAM_<appid>
#      container whose folder is that id, and every unit of DroidDeck's
#      compatdata/<appid> (a Steam game when <appid> is under 2^31; higher ids are
#      non-Steam shortcuts): the game's Steam name, from
#      a. an appmanifest_<appid>.acf "name" in the app's Steam library
#         (/data/data/<pkg>/Steam/steamapps, files/Steam/steamapps, DroidDeck's
#         files/linuxfs/root/.local/share/Steam/steamapps) or the prefix's
#         Program Files (x86)/Steam/steamapps;
#      b. the prefix's Steam/steam_settings/configs.app.ini (Goldberg):
#         "<appid>=./steamapps/common/<folder>";
#      c. for an xuser-STEAM_<appid> container, the folder a dosdevices drive link points
#         at, when that is <app's folder>/Steam/steamapps/common/<folder>. The link is
#         only read (readlink), never followed;
#      d. the name of the container's one other unit (Balatro next to its GSE
#         Saves/2379780), by rules 2 to 4 or its folder's name.
#   2. RenPy/<game>-<digits> and Godot/app_userdata/<game>, when there is one game.
#   3. LocalLow/<company>/<game> (Linux: .config/unity3d/<company>/<game>),
#      PlatinumGames/<game> and Respawn/<game>, when there is
#      one folder in it and its name isn't generic (Saves, Data, Config, ...).
#   4. A short list: com.mcleodgaming.ssf2 is Super Smash Flash 2.
#   5. A DroidDeck native Linux game (linux:<path>, #85) has no app id: the name from rules
#      2 to 4 or its folder's name is looked up in DroidDeck's Steam library, and the
#      game whose appmanifest "installdir" or "name" matches it (letters and digits only,
#      in any case) gives its Steam name: one that is the same, or else the only one that
#      starts with it (at least 6 of them: AntivirusSurvivors is "Antivirus Survivors
#      2003 Professional").
# Names are data from the apps' files: control characters become spaces, they are
# trimmed and cut to 100 bytes, and never used as a path. Files are only read when they
# are plain files, and nothing is read through a link.
# The names in 1a and 1b are read once per emulator per run (games_steam_table), not per
# unit, and the lookups use no extra processes where the shell allows (#82).
GAMES_PC_NAME_MAX=100

# games_lower_v <text> sets glv to its lowercase (ASCII letters), without a fork where
# the shell can (mksh's typeset -l; see sbr_lower_v in savescript_resolve.sh).
if [ "$(typeset -l _gl_t 2>/dev/null; _gl_t=Q; printf '%s' "$_gl_t")" = q ]; then
  games_lower_v() { typeset -l _gl_l; _gl_l=$1; glv=$_gl_l; }
else
  games_lower_v() { glv=$(printf '%s' "$1" | tr 'A-Z' 'a-z'); }
fi

# The Steam names of PC emulator $PKG's units in $W/gu (rules 1a, 1b and 5) ->
# $W/steamnames, lines "<file>\t<app id>\t<name>\t<installdir or nothing>": each
# appmanifest_<id>.acf's first "name" (and "installdir") in the app's Steam libraries and
# in each unit's prefix, and each "<id>=./steamapps/common/<folder>" of a prefix's
# configs.app.ini. One awk for all of them; only the first 64 KB of each file is read,
# as before.
games_steam_table() {
  : > "$W/steamnames"
  awk -F '\t' '{ p = $5; if (sub(/\/drive_c\/.*/, "", p) && !s[p]++) print p }' "$W/gu" > "$W/gprefixes"
  set --
  for gsf in "$R/data/data/$PKG/Steam/steamapps"/appmanifest_*.acf \
      "$R/data/data/$PKG/files/Steam/steamapps"/appmanifest_*.acf \
      "$R/data/data/$PKG/files/linuxfs/root/.local/share/Steam/steamapps"/appmanifest_*.acf; do
    games_plain_file "$gsf" && set -- "$@" "$gsf"
  done
  while IFS= read -r gsp; do
    for gsf in "$R$gsp/drive_c/Program Files (x86)/Steam/steamapps"/appmanifest_*.acf \
        "$R$gsp/drive_c/Program Files (x86)/Steam/steam_settings/configs.app.ini"; do
      games_plain_file "$gsf" && set -- "$@" "$gsf"
    done
  done < "$W/gprefixes"
  [ $# -gt 0 ] || return 0
  awk 'function flush() { if (nm != "") print f "\t" id "\t" nm "\t" dir; nm = ""; dir = "" }
    FNR == 1 { flush(); n = 0; done = 0; f = FILENAME; ini = (f ~ /\/configs\.app\.ini$/)
      id = f; sub(/.*\/appmanifest_/, "", id); sub(/\.acf$/, "", id) }
    { n += length($0) + 1; if (n > 65536 || done) next; l = $0; sub(/\r$/, "", l) }
    !ini && l ~ /^[[:space:]]*"(name|installdir)"[[:space:]]*"/ {
      k = l; sub(/^[[:space:]]*"/, "", k); sub(/".*/, "", k)
      v = l; sub(/^[[:space:]]*"[a-z]*"[[:space:]]*"/, "", v); i = index(v, "\""); if (!i) next
      v = substr(v, 1, i - 1); gsub(/\t/, " ", v)
      if (k == "name") { if (nm != "") next; if (v == "") { done = 1; next } nm = v } else if (dir == "") dir = v
      if (nm != "" && dir != "") done = 1
      next }
    ini && l ~ /^[[:space:]]*[0-9]+[[:space:]]*=[[:space:]]*\.\/steamapps\/common\/[^\/]+\/*$/ {
      a = l; sub(/^[[:space:]]*/, "", a); sub(/[[:space:]]*=.*/, "", a)
      v = l; sub(/.*\.\/steamapps\/common\//, "", v); sub(/\/*$/, "", v); gsub(/\t/, " ", v)
      if (!s[f, a]++) print f "\t" a "\t" v }
    END { flush() }' "$@" > "$W/steamnames" 2>/dev/null
  return 0
}

# Sets gsn to the name for file $1 and app id $2 in $W/steamnames; fails when there is none.
games_steam_find() {
  gsn=
  [ -s "$W/steamnames" ] || return 1
  while IFS="$TAB" read -r gtf gta gtn gti; do
    [ "$gtf" = "$1" ] && [ "$gta" = "$2" ] && { gsn=$gtn; return 0; }
  done < "$W/steamnames"
  return 1
}

games_pc_name() {
  gpk=$1; gpc=${gpk%%:*}; gpr=${gpk#*:}
  gpp=
  while IFS="$TAB" read -r gu1 gu2 gu3 gu4 gu5; do
    [ "$gu1" = "$gpk" ] && { gpp=$gu5; break; }
  done < "$W/gu"
  gpn=
  case $gpp in /*) ;; *) gpp= ;; esac
  if [ -n "$gpp" ]; then
    games_pc_appid "$gpc" "$gpr"; gpa=$gai
    if [ -n "$gpa" ]; then
      games_steam_name "$gpa" "$gpp" "$gpc"; gpn=$gsn
      if [ -z "$gpn" ] && gps=$(games_pc_sibling "$gpc" "$gpk") && [ -n "$gps" ]; then
        gpn=$(games_pc_engine "${gps#*"$TAB"}" "$R${gps%%"$TAB"*}")
        [ -n "$gpn" ] || { gpn=${gps#*"$TAB"}; gpn=${gpn##*/}; }
      fi
    fi
    [ -n "$gpn" ] || gpn=$(games_pc_engine "$gpr" "$R$gpp")
    if [ "$gpc" = linux ]; then
      gsn=$(games_linux_name "${gpn:-${gpr##*/}}")
      [ -z "$gsn" ] || gpn=$gsn
    fi
  fi
  gpn=$(games_clean_name "$gpn")
  if [ -n "$gpn" ]; then printf '%s\n' "$gpn"; else printf '%s\n' "${gpr##*/}"; fi
}

# Rule 5: the Steam name in DroidDeck's library ($W/steamnames) of the native Linux game
# named or kept in folder $1, or nothing.
games_linux_name() {
  [ -s "$W/steamnames" ] || return 0
  awk -F '\t' -v d="$1" -v lib="$R/data/data/$PKG/files/linuxfs/root/.local/share/Steam/steamapps/" '
    function key(s) { s = tolower(s); gsub(/[^a-z0-9]/, "", s); return s }
    BEGIN { k = key(d) }
    k != "" && index($1, lib) == 1 && index(substr($1, length(lib) + 1), "/") == 0 {
      a = key($3); b = key($4)
      if (a == k || b == k) { if (same == "") same = $3; next }
      if (length(k) >= 6 && (index(a, k) == 1 || index(b, k) == 1) && !seen[$2]++) { starts = $3; n++ }
    }
    END { if (same != "") print same; else if (n == 1) print starts }' "$W/steamnames" 2>/dev/null
}

# The Steam app id a unit is named by ($1 container, $2 path in drive_c) -> gai, or empty.
games_pc_appid() {
  gai=
  case $2 in
    */userdata/*/*|userdata/*/*) gai=${2##*/} ;;
    *) games_lower_v "${2%/*}"
       case $glv in
         */'gse saves'|'gse saves'|*/goldberg*|goldberg*) gai=${2##*/} ;;
       esac ;;
  esac
  case $1 in
    *STEAM_[0-9]*) [ "${1##*STEAM_}" = "${2##*/}" ] && gai=${2##*/} ;;
    compatdata/*)
      case ${1#compatdata/} in
        ''|*[!0-9]*) ;;
        # awk, not test: mksh's numbers are 32 bits.
        *) awk -v a="${1#compatdata/}" 'BEGIN { exit !(length(a) <= 10 && a + 0 < 2147483648) }' &&
             gai=${1#compatdata/} ;;
      esac ;;
  esac
  case $gai in ''|*[!0-9]*) gai= ;; esac
  return 0
}

# True when $1 (an SB_ROOT path) is a plain file, not a link.
games_plain_file() { [ -f "$1" ] && [ ! -L "$1" ]; }

# Steam name of app id $1 for the unit at device path $2 in container $3 (see above) ->
# gsn, or empty. Rules 1a and 1b come from $W/steamnames (games_steam_table).
games_steam_name() {
  gsn=
  gsp=${2%%/drive_c/*}
  for gsf in "$R/data/data/$PKG/Steam/steamapps/appmanifest_$1.acf" \
      "$R/data/data/$PKG/files/Steam/steamapps/appmanifest_$1.acf" \
      "$R/data/data/$PKG/files/linuxfs/root/.local/share/Steam/steamapps/appmanifest_$1.acf" \
      "$R$gsp/drive_c/Program Files (x86)/Steam/steamapps/appmanifest_$1.acf" \
      "$R$gsp/drive_c/Program Files (x86)/Steam/steam_settings/configs.app.ini"; do
    games_steam_find "$gsf" "$1" && [ -n "$gsn" ] && return 0
  done
  gsn=
  case $3 in *STEAM_"$1") ;; *) return 0 ;; esac
  for gsl in "$R$gsp/dosdevices"/*; do
    [ -L "$gsl" ] || continue
    gst=$(readlink "$gsl" 2>/dev/null) || continue
    for gsb in "/data/user/0/$PKG" "/data/data/$PKG"; do
      case $gst in "$gsb/Steam/steamapps/common/"?*) ;; *) continue ;; esac
      gsn=${gst#"$gsb/Steam/steamapps/common/"}; gsn=${gsn%/}
      case $gsn in */*|.|..) gsn=; continue ;; esac
      return 0
    done
  done
  gsn=
  return 0
}

# "<device path>\t<path in drive_c>" of the one other unit in container $1 that isn't
# named by an app id (key $2 is the unit asking), or nothing.
games_pc_sibling() {
  awk -F '\t' -v c="$1" -v k="$2" '$2 == "pc" && $1 != k && index($1, c ":") == 1 {
      r = substr($1, length(c) + 2); n = r; sub(/.*\//, "", n); l = tolower(r)
      if (n ~ /^[0-9]+$/ || l ~ /(^|\/)(gse saves|goldberg[^\/]*|userdata)\//) next
      c2++; out = $5 "\t" r
    } END { if (c2 == 1) print out }' "$W/gu" 2>/dev/null
}

# The one folder in host folder $1, or nothing (none, several, or a link).
games_one_dir() {
  god=
  for gof in "$1"/*; do
    [ -d "$gof" ] && [ ! -L "$gof" ] || continue
    [ -z "$god" ] || return 0
    god=${gof##*/}
  done
  printf '%s\n' "$god"
}

# Names from engine and publisher folders: $1 path in drive_c, $2 the unit's host path.
games_pc_engine() {
  games_lower_v "$1"; gel=$glv
  case $gel in
    */com.mcleodgaming.ssf2) echo 'Super Smash Flash 2' ;;
    */roaming/renpy|*/renpy)
      gen=$(games_one_dir "$2")
      case $gen in *-[0-9]*) gen=${gen%-*} ;; esac
      printf '%s\n' "$gen" ;;
    */godot) [ -d "$2/app_userdata" ] && [ ! -L "$2/app_userdata" ] && games_one_dir "$2/app_userdata" ;;
    appdata/locallow/*|.config/unity3d/*|*/platinumgames|*/respawn)
      # Unity keeps LocalLow/<company>/<game> (.config/unity3d/<company>/<game> on
      # Linux); a lone folder with a generic name is
      # part of the game, not its name.
      gen=$(games_one_dir "$2")
      games_lower_v "$gen"
      case $glv in
        save|saves|savedata|savegames|saved|data|config|configs|profiles|profile|logs|settings|unity|cache) ;;
        *) printf '%s\n' "$gen" ;;
      esac ;;
  esac
}

# Name $1 made safe for the games file: control characters (tabs too) become spaces,
# spaces trimmed, at most GAMES_PC_NAME_MAX bytes (a cut character is dropped), "-" alone
# is no name.
games_clean_name() {
  printf '%s' "$1" | LC_ALL=C tr '\000-\037\177' ' ' | LC_ALL=C awk -v m="$GAMES_PC_NAME_MAX" '
    { s = s (NR > 1 ? " " : "") $0 }
    END {
      sub(/^ +/, "", s); sub(/ +$/, "", s)
      if (length(s) > m) {
        s = substr(s, 1, m)
        # Drop a UTF-8 character the cut split: trailing continuation bytes and their lead.
        while (length(s) && substr(s, length(s), 1) >= "\200" && substr(s, length(s), 1) < "\300") s = substr(s, 1, length(s) - 1)
        if (length(s) && substr(s, length(s), 1) >= "\300") s = substr(s, 1, length(s) - 1)
        sub(/ +$/, "", s)
      }
      if (s != "-") print s
    }'
}

# ---- Switch game names ----
# games_switch_name <title id> prints a Switch game's name, or nothing. Switch saves only
# carry the title id (Eden's, and the native ports' saves/<title id>), so it is looked up
# in, first match wins:
#   1. Peanuts Native's, Banana Native's and Asterwake's packs/<title id>/pack.tsv ("name"
#      line), then Peanuts' ctl/library.json;
#   2. game files named with "[<title id>]" in the game folders of Eden (and Citron,
#      Sudachi, yuzu): config/config.ini [UI] Paths\gamedirs\<n>\path (content:// tree
#      URIs decoded) and deep_scan. A base game's file ("...000]") wins over an update's
#      ("...800]", named for its base game). Folders outside internal storage and SD cards
#      are skipped.
# Eden's own game list is kept in its private shared_prefs, which hasn't been seen on a
# device, so it isn't read. Read only; the table is built once per run in $W/switch_names
# (title id, then the name as a printf format).
GAMES_NX_PKGS="dev.nxnative.android.peanuts dev.bananative.android dev.asterwake.android"
GAMES_EDEN_PKGS="dev.eden.eden_emulator dev.eden.eden_emulator.nightly org.citron.citron_emu org.sudachi.sudachi_emu org.yuzu.yuzu_emu"

games_switch_name() {
  [ -f "$W/switch_names" ] || games_switch_table > "$W/switch_names" 2>/dev/null
  gsn=$(awk -F '\t' -v k="$(printf '%s' "$1" | tr abcdef ABCDEF)" '$1 == k { print $2; exit }' "$W/switch_names")
  [ -n "$gsn" ] && games_print "$gsn"
}

games_switch_table() {
  gsd=$R/data/media/0/Android/data
  {
    for gsp in $GAMES_NX_PKGS; do
      for gsf in "$gsd/$gsp/files/packs"/*/pack.tsv; do
        [ -f "$gsf" ] && LC_ALL=C awk -F '\t' "$GAMES_ENC_FN"'
          { sub(/\r$/, "") } $1 == "title_id" { t = $2 } $1 == "name" { n = $2 }
          END { if (t != "" && n != "") print t "\t" esc(n) }' "$gsf"
      done
    done
    [ -f "$gsd/dev.nxnative.android.peanuts/files/ctl/library.json" ] && games_switch_json "$gsd/dev.nxnative.android.peanuts/files/ctl/library.json"
    games_switch_files
  } | LC_ALL=C awk -F '\t' '$1 ~ /^[0-9A-Fa-f]+$/ && length($1) == 16 && $2 != "" { print toupper($1) "\t" $2 }'
}

# "title_id" / "name" pairs of library.json $1, JSON escapes decoded.
games_switch_json() {
  LC_ALL=C awk "$GAMES_ENC_FN"'
    function hex(s,  i, v) { v = 0; for (i = 1; i <= 4; i++) v = v * 16 + index("0123456789abcdef", tolower(substr(s, i, 1))) - 1; return v }
    function jfmt(s,  r, i, c, u, l) {
      r = ""
      for (i = 1; i <= length(s); i++) {
        c = substr(s, i, 1)
        if (c == "\\" && i < length(s)) {
          c = substr(s, ++i, 1)
          if (c == "u" && substr(s, i + 1, 4) ~ /^[0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f]$/) {
            u = hex(substr(s, i + 1, 4)); i += 4
            if (u >= 55296 && u < 56320 && substr(s, i + 1, 2) == "\\u" && substr(s, i + 3, 4) ~ /^[0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f]$/) {
              l = hex(substr(s, i + 3, 4))
              if (l >= 56320 && l < 57344) { u = 65536 + (u - 55296) * 1024 + (l - 56320); i += 6 }
            }
            if (u >= 55296 && u < 57344) u = 65533
            r = r enc(u); continue
          }
          if (c == "n" || c == "t" || c == "r" || c == "b" || c == "f") c = " "
        }
        r = r esc(c)
      }
      return r
    }
    {
      s = $0
      while (match(s, /"(title_id|name)"[ \t]*:[ \t]*"([^"\\]|\\.)*"/)) {
        kv = substr(s, RSTART, RLENGTH); s = substr(s, RSTART + RLENGTH)
        v = kv; sub(/^"[a-z_]*"[ \t]*:[ \t]*"/, "", v); sub(/"$/, "", v)
        if (substr(kv, 2, 8) == "title_id") t = v
        else if (t != "") { print t "\t" jfmt(v); t = "" }
      }
    }' "$1"
}

# Base games, then updates, from the "[<title id>]" file names in the Eden family's game
# folders.
games_switch_files() {
  for gsp in $GAMES_EDEN_PKGS; do
    gsi=$gsd/$gsp/files/config/config.ini
    [ -f "$gsi" ] && awk '
      { sub(/\r$/, "") }
      /^\[/ { ui = ($0 == "[UI]"); next }
      ui && index($0, "Paths\\gamedirs\\") == 1 {
        r = substr($0, 16); n = substr(r, 1, index(r, "\\") - 1); r = substr(r, index(r, "\\") + 1)
        if (substr(r, 1, 5) == "path=") {
          v = substr(r, 6); sub(/^"/, "", v); sub(/"$/, "", v)
          if (!(n in p)) o[++c] = n
          p[n] = v
        } else if (substr(r, 1, 10) == "deep_scan=") d[n] = substr(r, 11)
      }
      END { for (i = 1; i <= c; i++) if (p[o[i]] != "") print (d[o[i]] == "true" ? "deep" : "top") "\t" p[o[i]] }' "$gsi"
  done | LC_ALL=C sort -u > "$W/switch_dirs"
  [ -s "$W/switch_dirs" ] || return 0
  (
    . "$RESOLVER" > /dev/null 2>&1 || exit 0
    while IFS="$TAB" read -r gsk gsu; do
      gsa=$(sbr_saf_path "$gsu") && [ -n "$gsa" ] && gsa=$(real_path "$gsa") && path_allowed "$gsa" - || continue
      if [ "$gsk" = deep ]; then find "$R$gsa" -type f; else find "$R$gsa" -maxdepth 1 -type f; fi
    done < "$W/switch_dirs"
  ) 2>/dev/null | LC_ALL=C awk "$GAMES_ENC_FN"'
    BEGIN { h = "[0-9A-Fa-f]"; re = "\\[0" h h h h h h h h h h h h h h h "\\]" }
    {
      b = $0; sub(/.*\//, "", b)
      if (!match(b, re)) next
      t = toupper(substr(b, RSTART + 1, 16)); n = substr(b, 1, RSTART - 1); sub(/[ \t]+$/, "", n)
      if (n == "") next
      if (substr(t, 14) == "000") print t "\t" esc(n)
      else if (substr(t, 14) == "800") up[++u] = substr(t, 1, 13) "000\t" esc(n)
    }
    END { for (i = 1; i <= u; i++) print up[i] }'
}

# Which unit each file of $W/gm (games_walk) belongs to: the scanner line in $W/units
# with the longest path above it. A unit with no files (a Wii title with an empty data
# folder) doesn't count, for the listing or a per-game backup. Out: $W/gu (key, kind,
# bytes, mtime, main path; units with files only), $W/gs (key, name source, path; one
# line per candidate, or "-" for none), $W/gbad (skipped scanner lines).
games_assign() {
  : > "$W/gbad"; : > "$W/gs"
  awk -F '\t' -v sc="$GSCAN" -v gs="$W/gs" -v bad="$W/gbad" '
    FILENAME == ARGV[1] {
      if (index($0, "\t") == 0) {
        if (substr($0, 1, 2) == "-/") { p = substr($0, 2); if (!(p in own)) own[p] = "" }
        else if ($0 != "") print $0 > bad
        next
      }
      if (NF != 3 || $1 == "" || index($1, "|") || (index($1, "\"") && index($1, "\047")) ||
          $2 !~ /^(save|state|shared|card|pc)$/ || $3 !~ /^\//) { print $0 > bad; next }
      p = $3; sub(/\/+$/, "", p)
      if (p == "" || (p in own)) next
      u = $1 "\t" $2; own[p] = u
      if (!(u in np)) un[++nu] = u
      path[u, ++np[u]] = p
      next
    }
    {
      rest = $0
      for (i = 0; i < 2; i++) rest = substr(rest, index(rest, "\t") + 1)
      q = "/" rest
      while (q != "" && !(q in own)) if (!sub(/\/[^\/]*$/, "", q)) q = ""
      if (q == "" || own[q] == "") next
      u = own[q]; used[q] = 1; nf[u]++
      if ($1 ~ /^[0-9]+$/) by[u] += $1
      if ($2 ~ /^[0-9]+$/ && $2 + 0 > mt[u] + 0) mt[u] = $2
    }
    END {
      for (i = 1; i <= nu; i++) {
        u = un[i]
        if (!nf[u]) continue
        split(u, f, "\t"); m = ""
        if (!(f[1] in nc)) { nc[f[1]] = 0; ks[++nk] = f[1] }
        for (j = 1; j <= np[u]; j++) {
          p = path[u, j]
          if (!(p in used)) continue
          if (m == "") m = p
          s = ""
          if (sc == "dolphin" && p ~ /\.gci$/) s = "gci"
          else if (sc == "dolphin" && p ~ /\/data$/) s = "wii"
          else if (sc == "azahar" && p ~ /\/extdata\/00000000\/[^\/]*$/) s = "smdh"
          else if (sc == "ppsspp" && f[2] == "save") s = "sfo"
          if (s != "") cand[f[1], ++nc[f[1]]] = s "\t" p
        }
        printf "%s\t%.0f\t%.0f\t%s\n", u, by[u], mt[u], m
      }
      for (i = 1; i <= nk; i++) {
        k = ks[i]
        if (!nc[k]) print k "\t-\t-" > gs
        for (j = 1; j <= nc[k]; j++) print k "\t" cand[k, j] > gs
      }
    }' "$W/units" "$W/gm" > "$W/gu"
}

# Prints the EMU line and the GAME lines of emu $1.
games_emu() {
  if ! games_units "$1"; then
    log "error $1 no usable EMU_$1 line"
    [ -n "$(conf_get "EMU_$1")" ] && printf 'EMU\t%s\tno_folder\t%s\n' "$1" "$GSCAN_T"
    return 0
  fi
  if [ ! -s "$W/srcs" ]; then
    if not_installed "$PKG"; then printf 'EMU\t%s\tnot_installed\t%s\n' "$1" "$GSCAN_T"; else printf 'EMU\t%s\tno_folder\t%s\n' "$1" "$GSCAN_T"; fi
    return 0
  fi
  printf 'EMU\t%s\tscanned\t%s\n' "$1" "$GSCAN_T"
  games_walk "$W/gm" || log "error $1 games: cannot read every file, the list may be short"
  games_assign
  while IFS= read -r b; do
    log "games $1: skipped a unit (tab, | or both quotes in its key): $(printf '%s' "$b" | tr '\t' ' ')"
  done < "$W/gbad"
  [ -s "$W/gu" ] || return 0
  : > "$W/steamnames"
  [ "$GSCAN" = wine ] && games_steam_table
  # The first name a key's candidates give.
  : > "$W/gn"; named=
  while IFS="$TAB" read -r k s p; do
    [ "$k" = "$named" ] && continue
    n=$(games_name "$GSCAN" "$k" "$s" "$p" 2>/dev/null)
    [ -n "$n" ] || continue
    printf '%s\t%s\n' "$k" "$n" >> "$W/gn"; named=$k
  done < "$W/gs"
  awk -F '\t' -v emu="$1" 'FILENAME == ARGV[1] { nm[$1] = $2; next }
    { print "GAME\t" emu "\t" $0 "\t" (($1 in nm) ? nm[$1] : "-") }' "$W/gn" "$W/gu" |
    LC_ALL=C sort -t "$TAB" -k3,3 -k4,4
}

cmd_games() {
  : > "$W/gemus.off"
  GSCAN_T=$(date +%s)
  enabled_emus > "$W/gen.on"
  case $1 in
    ''|all)
      cp "$W/gen.on" "$W/gemus"
      defined_emus | while IFS= read -r ge; do grep -qxF "$ge" "$W/gemus" || echo "$ge"; done > "$W/gemus.off" ;;
    *)
      if ! valid_id "$1"; then say "games failed: '$1' is not a valid emulator id"; return 2; fi
      # An emulator that isn't enabled isn't scanned, as in "games all".
      if grep -qxF -- "$1" "$W/gen.on" || [ -z "$(conf_get "EMU_$1")" ]; then
        echo "$1" > "$W/gemus"
      else
        : > "$W/gemus"; echo "$1" > "$W/gemus.off"
      fi ;;
  esac
  : > "$W/games"
  while IFS= read -r ge; do games_emu "$ge" >> "$W/games"; done < "$W/gemus"
  while IFS= read -r ge; do printf 'EMU\t%s\tdisabled\t%s\n' "$ge" "$GSCAN_T" >> "$W/games"; done < "$W/gemus.off"
  case $1 in ''|all) ;; *) games_merge "$1" ;; esac
  if ! { printf 'GAMES\t%s\t%s\n' "$(date +%s)" "$VERSION"; cat "$W/games"; } > "$GAMESF.tmp" 2>/dev/null ||
      ! mv -f "$GAMESF.tmp" "$GAMESF" 2>/dev/null; then
    rm -f "$GAMESF.tmp" 2>/dev/null
    say "games failed: cannot write $GAMESF"
    return 1
  fi
  say "games written to $GAMESF (units: $(grep -c "^GAME$TAB" "$W/games"))"
}

# games <emu> (#83): $W/games (the fresh lines of emulator $1) merged into the current
# savescript_games.txt, when its first line is a GAMES header: $1's old lines give way
# to the fresh ones, in the place of its old EMU line (else before the first disabled
# line); other enabled emulators of the config keep their lines (a 3-field EMU line from
# 0.1.6 gets the old GAMES time); an emulator of the config that isn't enabled becomes
# one disabled line (and every such emulator the file lacks gets one at the end); other
# lines are dropped. Without a usable file, $W/games stays as it is.
games_merge() {
  tr -d '\r' < "$GAMESF" > "$W/gold" 2>/dev/null || return 0
  defined_emus > "$W/gen.def"
  awk -F '\t' -v t="$1" -v now="$GSCAN_T" -v out="$W/games.m" '
    FILENAME == ARGV[1] { def[$0] = 1; dl[++nd] = $0; next }
    FILENAME == ARGV[2] { on[$0] = 1; next }
    FILENAME == ARGV[3] { fresh[++nf] = $0; next }
    FNR == 1 { if ($1 != "GAMES" || $2 !~ /^[0-9]+$/) { bad = 1; exit } gt = $2; next }
    $1 == "EMU" && NF >= 3 {
      e = $2
      if (e == t) { if (!at) at = n + 1; next }
      if (!(e in def) || (e in seen)) next
      seen[e] = 1
      if (!(e in on)) { line[++n] = "EMU\t" e "\tdisabled\t" now; next }
      line[++n] = (NF == 3) ? $0 "\t" gt : $0; next
    }
    $1 == "GAME" && NF >= 8 { e = $2; if (e != t && (e in def) && (e in on)) line[++n] = $0; next }
    END {
      if (bad || FNR == 0) exit 3
      if (!at) { for (i = 1; i <= n; i++) if (line[i] ~ /^EMU\t[^\t]*\tdisabled(\t|$)/) { at = i; break } }
      if (!at) at = n + 1
      for (i = 1; i <= n + 1; i++) {
        if (i == at) for (j = 1; j <= nf; j++) print fresh[j] > out
        if (i <= n) print line[i] > out
      }
      for (k = 1; k <= nd; k++) { e = dl[k]; if (!(e in on) && !(e in seen) && e != t) print "EMU\t" e "\tdisabled\t" now > out }
    }' "$W/gen.def" "$W/gen.on" "$W/games" "$W/gold"
  [ $? = 0 ] && [ -f "$W/games.m" ] && mv -f "$W/games.m" "$W/games"
  return 0
}

# ---- per-game backup (GAMES_<emu>) ----
#
# GAMES_<emu>="<key>|<key>": the units a backup takes, keys as exact text as in
# savescript_games.txt (_shared for shared data, the file name for a memory card).
# Unset or empty means nothing is backed up for that emulator. snap_emu_body calls
# games_pick after it resolved the folders; a pre-restore snapshot skips it and takes
# everything.

# $1 emu. Unset GAMES: logs "skip <emu> no games chosen", sets RESULT=skip and fails;
# the same, with "no chosen game found", when none of the chosen units is there.
# Otherwise $W/srcs becomes the chosen units' paths (their states too when states_on
# is 1; only units with files count, as in the listing, see games_assign) and $W/excl
# gets the other units inside them and the scanners' "-<path>" cuts,
# so each file goes with the unit it belongs to. Sets GAMES_META (the chosen keys found,
# "|" between them) and has_states. .games_seen in the emulator's backup folder keeps
# the keys already seen, after a first line "<TAB>GAMES<TAB><the GAMES value>". The
# first run after GAMES_<emu> appears or changes records every unit there without a log
# line (the user just picked from them); after that, a unit that isn't chosen and isn't
# in the file is logged once as "new <emu> <key>". Chosen keys go in too, so unticking
# a game never makes it new.
games_pick() {
  gsel=$(conf_get "GAMES_$1")
  if [ -z "$gsel" ]; then log "skip $1 no games chosen"; RESULT=skip; return 1; fi
  games_units "$1" || return 1
  # Only the units the listing shows (with files) count; the "-<path>" cuts stay. A
  # short listing could leave a chosen game out of the snapshot, so it fails instead.
  games_walk "$W/gm" || { log "error $1 cannot read every file"; return 1; }
  games_assign
  awk -F '\t' 'FILENAME == ARGV[1] { has[$1 "\t" $2] = 1; next }
    index($0, "\t") == 0 || (($1 "\t" $2) in has)' "$W/gu" "$W/units" > "$W/gunits"
  printf '%s\n' "$gsel" | tr '|' '\n' > "$W/gsel"
  # A chosen PC folder that is now split into per-game folders (Rockstar Games, #72)
  # stands for each of them, so a choice made before the split still backs them up.
  awk -F '\t' 'FILENAME == ARGV[1] { if ($2 == "pc") { pc[++n] = $1; has[$1] = 1 }; next }
    $0 == "" { next }
    {
      if ($0 in has) { print; next }
      hit = 0
      for (i = 1; i <= n; i++) if (index(pc[i], $0 "/") == 1) { print pc[i]; hit = 1 }
      if (!hit) print
    }' "$W/gu" "$W/gsel" | awk '!s[$0]++' > "$W/gsel.x"
  mv -f "$W/gsel.x" "$W/gsel"
  gseen=$R$DEST/$1/.games_seen
  cat "$gseen" > "$W/gseen" 2>/dev/null || : > "$W/gseen"
  # Chosen PC units that PC_MAX_MB or PC_STEAM_CLOUD hold back count as seen, not chosen.
  games_pc_hold "$1"
  if [ -s "$W/ghold" ]; then
    cat "$W/ghold" >> "$W/gseen"
    grep -vxF -f "$W/ghold" "$W/gsel" > "$W/gsel.keep"; mv -f "$W/gsel.keep" "$W/gsel"
  fi
  ghead="${TAB}GAMES$TAB$gsel"
  if [ "$(head -n 1 "$W/gseen")" = "$ghead" ]; then gquiet=0; else gquiet=1; fi
  : > "$W/gsrc"; : > "$W/gex"; : > "$W/gfound"; : > "$W/gnew"; : > "$W/gst"
  # A unit not chosen is left out only when it sits inside a chosen one (and has no
  # chosen one inside it). Patterns get \ before [ ] * ? and \, as they are globs.
  awk -F '\t' -v st="$states_on" -v src="$W/gsrc" -v ex="$W/gex" -v found="$W/gfound" \
      -v newk="$W/gnew" -v sst="$W/gst" '
    function esc(s) { gsub(/[][\\*?]/, "\\\\&", s); return s }
    FILENAME == ARGV[1] { if ($0 != "") { sel[$0] = 1; ord[++ns] = $0 }; next }
    FILENAME == ARGV[2] { seen[$0] = 1; next }
    {
      if (index($0, "\t") == 0) { if (substr($0, 1, 2) == "-/") cut[++nc] = substr($0, 2); next }
      if (NF != 3 || substr($3, 1, 1) != "/") next
      p = $3; sub(/\/+$/, "", p)
      if (($1 in sel) && ($2 != "state" || st == 1)) {
        s[++n1] = p; have[$1] = 1
        if ($2 == "state") print $1 > sst
      } else o[++n2] = p
      if (!($1 in sel) && !($1 in seen) && !($1 in nd)) { nd[$1] = 1; print $1 > newk }
    }
    END {
      for (i = 1; i <= n1; i++) print substr(s[i], 2) > src
      for (i = 1; i <= n2; i++) {
        under = 0; above = 0
        for (j = 1; j <= n1; j++) {
          if (index(o[i], s[j] "/") == 1) under = 1
          if (o[i] == s[j] || index(s[j], o[i] "/") == 1) above = 1
        }
        if (under && !above) print esc(substr(o[i], 2)) > ex
      }
      for (i = 1; i <= nc; i++) print esc(substr(cut[i], 2)) > ex
      for (i = 1; i <= ns; i++) if (ord[i] in have) print ord[i] > found
    }' "$W/gsel" "$W/gseen" "$W/gunits"
  [ $gquiet = 1 ] || while IFS= read -r k; do log "new $1 $k"; done < "$W/gnew"
  { printf '%s\n' "$ghead"; grep -v "^$TAB" "$W/gseen"; cat "$W/gnew" "$W/gfound"; } |
    awk '!s[$0]++' > "$W/gseen.new"
  if ! cmp -s "$W/gseen.new" "$gseen"; then
    mkdir -p "$R$DEST/$1" 2>/dev/null && cat "$W/gseen.new" > "$gseen" 2>/dev/null
  fi
  if [ ! -s "$W/gsrc" ]; then
    if [ -s "$W/ghold" ]; then log "skip $1 no chosen game to back up"; else log "skip $1 no chosen game found"; fi
    RESULT=skip; return 1
  fi
  LC_ALL=C sort -u "$W/gsrc" | awk '{ for (i = 1; i <= n; i++) if (index($0, k[i] "/") == 1) next; k[++n] = $0; print }' > "$W/srcs"
  cat "$W/gex" >> "$W/excl"
  [ -s "$W/gst" ] || has_states=0
  GAMES_META=$(tr '\n' '|' < "$W/gfound"); GAMES_META=${GAMES_META%"|"}
  return 0
}

# $1 emu. The chosen units of kind pc (keys in $W/gsel, sizes in $W/gu) that aren't backed
# up, one key per line in $W/ghold, each logged:
#   PC_MAX_MB (default 50, 0 = no limit): a unit bigger than that many MB is listed by
#     "games" but not backed up ("skip <emu> <key> over PC_MAX_MB=<n> (<size> MB)").
#   PC_STEAM_CLOUD=skip (default backup): a unit Steam Cloud keeps is not backed up
#     ("skip <emu> <key> in Steam Cloud"): a Steam userdata/<steam id>/<appid> folder,
#     and every unit of a container made for one Steam game (GameNative's
#     xuser-STEAM_<appid>) when its prefix has userdata/<steam id>/<appid>. DroidDeck: its
#     steam:userdata/<steam id>/<appid> units, and every unit of compatdata/<appid> when
#     its Steam root has userdata/<steam id>/<appid>/remote (real Steam makes an empty
#     userdata folder for every game played, so the folder alone says nothing).
games_pc_hold() {
  : > "$W/ghold"
  awk -F '\t' -v cap="$PC_MAX_MB" 'FILENAME == ARGV[1] { sel[$0] = 1; next }
    $2 == "pc" && ($1 in sel) {
      if (cap > 0 && $3 + 0 > cap * 1048576) print "big\t" $1 "\t" sprintf("%.1f", $3 / 1048576)
      else print "pc\t" $1 "\t" $5
    }' "$W/gsel" "$W/gu" > "$W/gpc"
  while IFS="$TAB" read -r gw gk gp; do
    if [ "$gw" = big ]; then
      log "skip $1 $gk over PC_MAX_MB=$PC_MAX_MB ($gp MB)"; printf '%s\n' "$gk" >> "$W/ghold"
    elif [ "$PC_STEAM_CLOUD" = skip ] && games_steam_cloud "$gk" "$gp"; then
      log "skip $1 $gk in Steam Cloud"; printf '%s\n' "$gk" >> "$W/ghold"
    fi
  done < "$W/gpc"
  return 0
}

# True when PC unit $1 (key) at device path $2 is kept by Steam Cloud (see games_pc_hold).
games_steam_cloud() {
  case ${1#*:} in "Program Files (x86)/Steam/userdata/"*|"Program Files/Steam/userdata/"*) return 0 ;; esac
  case $1 in steam:userdata/*) return 0 ;; esac
  case $1 in
    compatdata/*:*)
      gsa=${1%%:*}; gsa=${gsa#compatdata/}
      case $gsa in ''|*[!0-9]*) return 1 ;; esac
      case $2 in */steamapps/compatdata/*) ;; *) return 1 ;; esac
      for gsu in "$R${2%%/steamapps/compatdata/*}/userdata"/*/"$gsa/remote"; do
        [ -d "$gsu" ] && [ ! -L "$gsu" ] && [ ! -L "${gsu%/remote}" ] && return 0
      done
      return 1 ;;
  esac
  gsa=${1%%:*}
  case $gsa in *STEAM_[0-9]*) gsa=${gsa##*STEAM_} ;; *) return 1 ;; esac
  case $gsa in ''|*[!0-9]*) return 1 ;; esac
  gsd=$R${2%%/drive_c/*}/drive_c
  for gsu in "$gsd/Program Files (x86)/Steam/userdata"/*/"$gsa" "$gsd/Program Files/Steam/userdata"/*/"$gsa"; do
    [ -d "$gsu" ] && [ ! -L "$gsu" ] && return 0
  done
  return 1
}
