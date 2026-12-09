# savescript_games.sh: the games command (each emulator's games, for picking which
# ones to back up). Sourced by savescript_ctl.sh, which has the config, resolve_emu,
# build_manifest and the log; POSIX sh (dash, mksh, toybox).
#
# games [emu|all] writes savescript_games.txt next to savescript_ctl.sh (a temp file,
# then a rename). Lines are tab separated:
#   GAMES  <unix time>  <savescript version>                      (first line)
#   EMU    <emu> <scanned|not_installed|no_folder|disabled>
#   GAME   <emu> <key> <kind> <bytes> <mtime> <path> <name or ->
# Each EMU line comes before its emulator's GAME lines. "all" (the default) scans the
# enabled emulators and adds a disabled line for every other EMU_ line; "games <emu>"
# scans that one. kind is save, state, shared or card; a game's states are separate
# state lines with the same key. bytes is the total size of the unit's files, mtime
# the newest one's unix time, path the unit's main device path (no SB_ROOT), name
# UTF-8. Keys are exact text with no tab, no "|" and not both quote characters; a
# unit whose key breaks that is skipped and logged (its files stay in the unit
# around it, usually _shared). The units come from the scanners in
# savescript_resolve.sh (sb_games_<name>); files left out by EXCLUDE_ lines or a
# resolver are never listed. games_units is also what a per-game backup builds on.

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
# no hashing.
games_walk() {
  gw=$1
  walk_args
  set --
  while IFS= read -r a; do set -- "$@" "$a"; done < "$W/walk"
  (
    cd "$R/" || exit 1
    case $STAT_KIND in
      c) find "$@" -type f -exec stat -c "%s$TAB%Y$TAB%n" {} + ;;
      f) find "$@" -type f -exec stat -f "%z$TAB%m$TAB%N" {} + ;;
      *) find "$@" -type f -print | sed "s/^/-$TAB-$TAB/" ;;
    esac
  ) > "$gw" 2>/dev/null
  [ -s "$W/excl" ] && filter_manifest "$gw"
  return 0
}

# od's decimal bytes on stdin -> a printf format (octal escapes, %%, \\) for awk.
GAMES_ENC='
  function o(v) { return sprintf("\\%03o", v) }
  function ch(c,  s) { s = sprintf("%c", c); if (s == "\\") return "\\\\"; if (s == "%") return "%%"; return s }
  function enc(c) {
    if (c < 32 || c == 127 || (c >= 128 && c < 160)) c = 32
    if (c < 128) return ch(c)
    if (c < 2048) return o(192 + int(c / 64)) o(128 + c % 64)
    if (c < 65536) return o(224 + int(c / 4096)) o(128 + int(c / 64) % 64) o(128 + c % 64)
    return o(240 + int(c / 262144)) o(128 + int(c / 4096) % 64) o(128 + int(c / 64) % 64) o(128 + c % 64)
  }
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
    retroarch:*) printf '%s\n' "${2##*/}" ;;
    melonds:*) printf '%s\n' "$2" ;;
  esac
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
          $2 !~ /^(save|state|shared|card)$/ || $3 !~ /^\//) { print $0 > bad; next }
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
    [ -n "$(conf_get "EMU_$1")" ] && printf 'EMU\t%s\tno_folder\n' "$1"
    return 0
  fi
  if [ ! -s "$W/srcs" ]; then
    if not_installed "$PKG"; then printf 'EMU\t%s\tnot_installed\n' "$1"; else printf 'EMU\t%s\tno_folder\n' "$1"; fi
    return 0
  fi
  printf 'EMU\t%s\tscanned\n' "$1"
  games_walk "$W/gm"
  games_assign
  while IFS= read -r b; do
    log "games $1: skipped a unit (tab, | or both quotes in its key): $(printf '%s' "$b" | tr '\t' ' ')"
  done < "$W/gbad"
  [ -s "$W/gu" ] || return 0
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
  case $1 in
    ''|all)
      enabled_emus > "$W/gemus"
      defined_emus | while IFS= read -r ge; do grep -qxF "$ge" "$W/gemus" || echo "$ge"; done > "$W/gemus.off" ;;
    *)
      if ! valid_id "$1"; then say "games failed: '$1' is not a valid emulator id"; return 2; fi
      echo "$1" > "$W/gemus" ;;
  esac
  : > "$W/games"
  while IFS= read -r ge; do games_emu "$ge" >> "$W/games"; done < "$W/gemus"
  while IFS= read -r ge; do printf 'EMU\t%s\tdisabled\n' "$ge" >> "$W/games"; done < "$W/gemus.off"
  if ! { printf 'GAMES\t%s\t%s\n' "$(date +%s)" "$VERSION"; cat "$W/games"; } > "$GAMESF.tmp" 2>/dev/null ||
      ! mv -f "$GAMESF.tmp" "$GAMESF" 2>/dev/null; then
    rm -f "$GAMESF.tmp" 2>/dev/null
    say "games failed: cannot write $GAMESF"
    return 1
  fi
  say "games written to $GAMESF (units: $(grep -c "^GAME$TAB" "$W/games"))"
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
  # Only the units the listing shows (with files) count; the "-<path>" cuts stay.
  games_walk "$W/gm"
  games_assign
  awk -F '\t' 'FILENAME == ARGV[1] { has[$1 "\t" $2] = 1; next }
    index($0, "\t") == 0 || (($1 "\t" $2) in has)' "$W/gu" "$W/units" > "$W/gunits"
  printf '%s\n' "$gsel" | tr '|' '\n' > "$W/gsel"
  gseen=$R$DEST/$1/.games_seen
  cat "$gseen" > "$W/gseen" 2>/dev/null || : > "$W/gseen"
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
  if [ ! -s "$W/gsrc" ]; then log "skip $1 no chosen game found"; RESULT=skip; return 1; fi
  LC_ALL=C sort -u "$W/gsrc" | awk '{ for (i = 1; i <= n; i++) if (index($0, k[i] "/") == 1) next; k[++n] = $0; print }' > "$W/srcs"
  cat "$W/gex" >> "$W/excl"
  [ -s "$W/gst" ] || has_states=0
  GAMES_META=$(tr '\n' '|' < "$W/gfound"); GAMES_META=${GAMES_META%"|"}
  return 0
}
