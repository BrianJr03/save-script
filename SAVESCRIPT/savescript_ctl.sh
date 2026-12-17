#!/system/bin/sh
# savescript_ctl.sh - versioned snapshots of emulator saves. The launchers in this folder
# call this file; ThorSM calls it as: sh '<folder>/savescript_ctl.sh' <command> [args]
#
#   now [emu|all] [reason]
#                      snapshot the enabled emulators (or one) if their saves changed;
#                      reason is manual (default), close or interval (the watcher's)
#   list [emu]         write savescript_list.txt: one SNAP line per snapshot (and, without
#                      emu, one APP line per app backup: app_list_lines in savescript_apps.sh)
#   report             write savescript_report.txt: config, tools, paths, last log lines
#   games [emu|all]    write savescript_games.txt: each emulator's games (savescript_games.sh);
#                      games <emu> refreshes one and keeps the others
#   restore <emu> <id> put a snapshot back (savescript_restore.sh)
#   move <src emu> <id> <key> <dst emu> <container> [plan] [profile=<a>:<b>]
#                      copy one PC game's save from a snapshot into another app or
#                      container; plan only writes savescript_move.txt (savescript_move.sh)
#   export <emu> <id>  write one file to move a snapshot to another device
#   import <file> [plan] [as=<emu>] [profile=<id>]
#                      add an exported snapshot to this device's backups (never restores);
#                      both write savescript_transfer.txt (savescript_transfer.sh)
#   applist            write savescript_apps.txt: the user apps (savescript_apps.sh)
#   appbackup|apprestore request
#                      back up or restore the app in savescript_app_request.txt
#   prune [emu|all]    apply KEEP, KEEP_DAILY and the pre-restore rule (savescript_restore.sh)
#   sync <id> close [retry] | sync request [plan] | sync status
#                      save sync between the Switch 2 ports (savescript_sync.sh)
#   start              start the background watcher (savescript_watch.sh), replacing a running one
#   stop               stop it
#   autostart on|off   add or remove its line in /data/boot_start.sh
#   uninstall          stop, autostart off, remove /data/local/tmp/savescript (backups stay)
#
# Every command rewrites savescript_status.txt in this folder. now, restore, move,
# export, import, appbackup and apprestore also write their progress to
# savescript_progress.txt (savescript_progress.sh, docs/progress.md).
#
# Code: the libraries next to this file are the only code it sources. The watcher runs
# its own copies in /data/local/tmp/savescript and names the folder for the config and
# status files in SAVESCRIPT_HERE, so it never runs code from shared storage.
#
# Paths: saves are read through /data/media/0 (internal storage) or /storage/<uuid> (SD
# card). Snapshots, status, list and report are written through /sdcard paths, so the
# media scanner and ThorSM see them. The config is only read, except that "start" adds the
# emulators a newer savescript.conf.example brings (conf_add_new in savescript_service.sh).
#
# SB_ROOT (empty on the device) is put in front of every absolute path, so the tests can
# run this file against a fake device tree.

VERSION=0.1.12

R=${SB_ROOT:-}
RUN=/data/local/tmp/savescript
BOOTF=/data/boot_start.sh
PROC=/proc
LOG=$R$RUN/savescript_log.txt
LOCKD=$R$RUN/snap.lock
WLOCK=$R$RUN/watch.lock
WPIDF=$R$RUN/watch.pid
# The folder for the config, status, list, report and games files; never a code source.
# The watcher sets it again.
set_here() {
  HERE=$1
  STATUS=$HERE/savescript_status.txt
  LISTF=$HERE/savescript_list.txt
  REPORT=$HERE/savescript_report.txt
  CONF=$HERE/savescript.conf
  CONF_EXAMPLE=$HERE/savescript.conf.example
}
# The folder the libraries are sourced from: this file's own.
set_code() {
  CODE=$1
  RESOLVER=$CODE/savescript_resolve.sh
  RESTORE_LIB=$CODE/savescript_restore.sh
  SERVICE_LIB=$CODE/savescript_service.sh
}
case $0 in */*) set_code "${0%/*}" ;; *) set_code . ;; esac
set_here "${SAVESCRIPT_HERE:-$CODE}"
# The watcher's file and its boot line. ThorSM matches both by "savescript_watch".
WATCH=$RUN/savescript_watch.sh
BOOT_LINE="sh $WATCH >/dev/null 2>&1 & # savescript"
SH=${SB_SH:-sh}
LOG_KEEP=3000
TAB=$(printf '\t')
W=
MARKER=
DEAD_PIDS=
SNAP_FORCE=0
SNAP_SUFFIX=
SNAP_STATES=
RESTORE_LOADED=0
GAMES_LOADED=0
STOP_WAIT=${SB_STOP_WAIT:-10}
LOCK_WAIT=${SB_LOCK_WAIT:-30}
PRE_KEEP_DAYS=30
SAY_LAST=
PROG_ON=0
[ -r "$CODE/savescript_notify.sh" ] && . "$CODE/savescript_notify.sh"

# Progress (savescript_progress.sh) replaces these when it is loaded; the watcher's
# snapshots write none.
prog() { :; }
prog_off() { :; }
prog_run() { shift 2; "$@" > /dev/null 2>&1; }

# ---- log and status ----
log() { echo "$(date '+%m-%d %H:%M:%S') $*" >> "$LOG" 2>/dev/null; }

autostart_state() {
  if grep -qF "$WATCH" "$R$BOOTF" 2>/dev/null; then echo on; else echo off; fi
}

# True when pid $1 is alive and its command line names savescript_watch. One-shot
# savescript_ctl.sh runs (now, restore, ...) never match.
watcher_alive() {
  case $1 in ''|*[!0-9]*) return 1 ;; esac
  kill -0 "$1" 2>/dev/null || return 1
  tr '\000' ' ' < "$R$PROC/$1/cmdline" 2>/dev/null | grep -q savescript_watch
}

# A watcher killed with SIGKILL (Android kills everything the firmware's root service
# started when it restarts) leaves its "running (pid N)" status line and watch.lock behind.
# Before a command, each such pid is logged once, added to DEAD_PIDS, and its lock cleared.
note_dead_watcher() {
  sp=$(sed -n '2s/^[0-9-]* [0-9:]*  running (pid \([0-9][0-9]*\))$/\1/p' "$STATUS" 2>/dev/null)
  lp=$(cat "$WLOCK/pid" 2>/dev/null)
  case $lp in *[!0-9]*) lp= ;; esac
  for dp in $sp $lp; do
    case " $DEAD_PIDS " in *" $dp "*) continue ;; esac
    watcher_alive "$dp" && continue
    DEAD_PIDS="${DEAD_PIDS:+$DEAD_PIDS }$dp"
    log "watch: ended unexpectedly (pid $dp)"
  done
  case " $DEAD_PIDS " in *" ${lp:-none} "*) ;; *) return 0 ;; esac
  # Only while the lock is still the dead watcher's: a new one may be taking it over.
  [ "$(cat "$WLOCK/pid" 2>/dev/null)" = "$lp" ] && rm -rf "$WLOCK" "$WPIDF" "$R$RUN/watch.state" "$R$RUN/watch.work.$lp"
  return 0
}

# Rewrites the status file. $1 is the one line that says what just happened. A snapshot
# the watcher started keeps the watcher's "running (pid N)" line. After a watcher ended
# unexpectedly (note_dead_watcher), any other line says so first.
say() {
  sline=$1
  case $SAVESCRIPT_WATCHER in ''|*[!0-9]*) ;; *) sline="running (pid $SAVESCRIPT_WATCHER)" ;; esac
  case $sline in
    running*) ;;
    *) [ -n "$DEAD_PIDS" ] && sline="watcher ended unexpectedly; $sline" ;;
  esac
  SAY_LAST=$sline
  {
    echo "SAVESCRIPT"
    echo "$(date '+%Y-%m-%d %H:%M:%S')  $sline"
    echo "autostart: $(autostart_state)"
    echo
    echo "This file is rewritten every time one of the files in this folder is run."
    echo
    echo "Last lines of the log:"
    tail -n 25 "$LOG" 2>/dev/null
  } > "$STATUS" 2>/dev/null
  return 0
}

trim_log() {
  [ -f "$LOG" ] || return 0
  [ "$(wc -l < "$LOG")" -gt $((LOG_KEEP * 2)) ] || return 0
  tail -n "$LOG_KEEP" "$LOG" > "$LOG.tmp" 2>/dev/null && mv -f "$LOG.tmp" "$LOG"
}

# ---- config (read only) ----
# savescript.conf next to this file, else the example, else none (defaults).
pick_conf() {
  CONFF=
  if [ -r "$CONF" ]; then CONFF=$CONF; elif [ -r "$CONF_EXAMPLE" ]; then CONFF=$CONF_EXAMPLE; fi
}

# The value of KEY $1 (the last line wins), without quotes or a trailing comment.
conf_get() {
  [ -n "$CONFF" ] || return 0
  sed -n "s/^[ $TAB]*$1[ $TAB]*=//p" "$CONFF" 2>/dev/null | tail -n 1 | tr -d '\r' |
    awk -v q="'" '{
      v = $0; sub(/^[ \t]+/, "", v); c = substr(v, 1, 1)
      if (c == "\"" || c == q) { v = substr(v, 2); i = index(v, c); if (i) v = substr(v, 1, i - 1) }
      else { sub(/^#.*/, "", v); sub(/[ \t]+#.*$/, "", v); sub(/[ \t]+$/, "", v) }
      print v }'
}

# $1 KEY, $2 default: a whole number, or the default.
conf_int() {
  v=$(conf_get "$1")
  case $v in ''|*[!0-9]*) v=$2 ;; esac
  echo "$v"
}

valid_id() {
  case $1 in ''|*[!A-Za-z0-9._-]*|.|..) return 1 ;; esac
  return 0
}

load_conf() {
  pick_conf
  DEST=$(conf_get DEST); DEST=${DEST:-/sdcard/SaveBackups}
  while :; do case $DEST in /?*/) DEST=${DEST%/} ;; *) break ;; esac; done
  STATES=$(conf_int STATES 0); [ "$STATES" = 1 ] || STATES=0
  KEEP=$(conf_int KEEP 10)
  KEEP_DAILY=$(conf_int KEEP_DAILY 7)
  INTERVAL=$(conf_int INTERVAL 30)
  SETTLE=$(conf_int SETTLE 5)
  ENABLED=$(conf_get ENABLED)
  CLOSE_ADJ=$(conf_int CLOSE_ADJ 200)
  OPEN_ADJ=$(conf_int OPEN_ADJ 100)
  OPEN_CHECKS=$(conf_int OPEN_CHECKS 2)
  AUTOSTART=$(conf_get AUTOSTART)
  SYNC=$(conf_int SYNC 1); [ "$SYNC" = 0 ] || SYNC=1; SYNC_KEEP_DAYS=$(conf_int SYNC_KEEP_DAYS 7)
  AZAHAR_FULL_SDMC=$(conf_int AZAHAR_FULL_SDMC 0)  # read by savescript_resolve.sh
  # PC games (games_pc_hold in savescript_games.sh): a size cap in MB (0 = none) and
  # whether games Steam Cloud keeps are backed up too.
  PC_MAX_MB=$(conf_int PC_MAX_MB 50)
  PC_STEAM_CLOUD=$(conf_get PC_STEAM_CLOUD); [ "$PC_STEAM_CLOUD" = skip ] || PC_STEAM_CLOUD=backup
  SYNC_NOTIFY=$(conf_int SYNC_NOTIFY 1); [ "$SYNC_NOTIFY" = 0 ] || SYNC_NOTIFY=1
}

# Every emulator id that has an EMU_ line.
defined_emus() {
  [ -n "$CONFF" ] || return 0
  sed -n "s/^[ $TAB]*EMU_\([A-Za-z0-9._-]*\)[ $TAB]*=.*/\1/p" "$CONFF" 2>/dev/null | LC_ALL=C sort -u
}

# ENABLED (commas or spaces), or every defined emulator when it is empty.
enabled_emus() {
  if [ -n "$ENABLED" ]; then
    echo "$ENABLED" | tr ', ' '\n\n' | while IFS= read -r e; do valid_id "$e" && echo "$e"; done
  else
    defined_emus
  fi
}

# $1 emu -> PKG, SAVES_SPEC, STATES_SPEC. Fails without a usable EMU_ line.
emu_spec() {
  spec=$(conf_get "EMU_$1")
  [ -n "$spec" ] || return 1
  PKG=${spec%%"|"*}
  rest=${spec#*"|"}
  case $spec in *'|'*) ;; *) rest=- ;; esac
  SAVES_SPEC=${rest%%"|"*}
  case $rest in *'|'*) STATES_SPEC=${rest#*"|"} ;; *) STATES_SPEC=- ;; esac
  case $PKG in ''|*[!A-Za-z0-9._]*) return 1 ;; esac
  return 0
}

# ---- tools ----
detect_tools() {
  T=$R$RUN/probe.$$
  rm -rf "$T"; mkdir -p "$T/d" 2>/dev/null
  echo probe > "$T/d/probe"
  HAS_TAR=0; TAR_OPTS=; TAR_XOPTS=; HAS_GZIP=0; HASH=; HASH_LEN=0; HASH_SKIP=0; STAT_KIND=
  if tar -cf "$T/p.tar" -C "$T" d > /dev/null 2>&1; then
    HAS_TAR=1
    for o in --numeric-owner --selinux; do
      tar $TAR_OPTS $o -cf "$T/p.tar" -C "$T" d > /dev/null 2>&1 && TAR_OPTS="$TAR_OPTS $o"
    done
    mkdir -p "$T/x"
    tar --no-same-owner -xf "$T/p.tar" -C "$T/x" > /dev/null 2>&1 && TAR_XOPTS=--no-same-owner
  fi
  gzip -c "$T/d/probe" > "$T/p.gz" 2>/dev/null && [ -s "$T/p.gz" ] && HAS_GZIP=1
  for h in md5sum sha1sum; do
    out=$(cd "$T/d" && $h probe 2>/dev/null)
    case $out in *probe) ;; *) continue ;; esac
    sum=${out%% *}
    [ -n "$sum" ] || continue
    HASH=$h; HASH_LEN=${#sum}; pre=${out%probe}; HASH_SKIP=${#pre}
    break
  done
  if [ "$(stat -c %s "$T/d/probe" 2>/dev/null)" = 6 ]; then STAT_KIND=c
  elif [ "$(stat -f %z "$T/d/probe" 2>/dev/null)" = 6 ]; then STAT_KIND=f
  fi
  if [ $HAS_TAR = 1 ] && [ $HAS_GZIP = 1 ]; then FMT=tgz; else FMT=dir; fi
  rm -rf "$T"
}

tools_line() {
  echo "tar=$HAS_TAR opts=${TAR_OPTS# } xopts=${TAR_XOPTS:--} gzip=$HAS_GZIP hash=${HASH:-none} stat=${STAT_KIND:-none} format=$FMT"
}

# ---- paths ----
# Internal storage is read through /data/media/0 (not the FUSE view).
read_path() {
  p=$1
  case $p in
    /sdcard) p=/data/media/0 ;;
    /sdcard/*) p=/data/media/0/${p#/sdcard/} ;;
    /storage/emulated/0|/storage/self/primary) p=/data/media/0 ;;
    /storage/emulated/0/*) p=/data/media/0/${p#/storage/emulated/0/} ;;
    /storage/self/primary/*) p=/data/media/0/${p#/storage/self/primary/} ;;
  esac
  while :; do case $p in /?*/) p=${p%/} ;; *) break ;; esac; done
  echo "$p"
}

# $1 kind (saves|states), $2 spec, $3 package -> device paths, one per line, on stdout.
spec_paths() {
  case $2 in
    -|'') return 0 ;;
    /*) printf '%s\n' "$2" ;;
    @*)
      name=${2#@}
      case $name in ''|*[!A-Za-z0-9_]*) echo "!bad resolver $2"; return 0 ;; esac
      if [ ! -r "$RESOLVER" ]; then echo "!no savescript_resolve.sh for $2"; return 0; fi
      ( . "$RESOLVER" > /dev/null 2>&1
        command -v "sb_res_$name" > /dev/null 2>&1 || { echo "!no resolver $2"; exit 0; }
        "sb_res_$name" "$3" 2>/dev/null ) | tr -d '\r' ;;
    *) echo "!bad path $2" ;;
  esac
}

# The real device path of $1: links resolved in the part that exists (cd, pwd -P). Fails
# when the rest has a link (even a dangling one) or the path can't be resolved.
real_path() {
  [ -n "${RREAL+x}" ] || RREAL=$([ -n "$R" ] && cd "$R" && pwd -P)
  rp_q=$1; rp_rest=
  while [ -n "$rp_q" ] && [ ! -d "$R$rp_q" ]; do
    [ -L "$R$rp_q" ] && return 1
    rp_rest=/${rp_q##*/}$rp_rest; rp_q=${rp_q%/*}
  done
  rp_q=$(cd "$R${rp_q:-/}" 2>/dev/null && pwd -P) || return 1
  rp_q=${rp_q#"$RREAL"}
  printf '%s\n' "${rp_q%/}$rp_rest"
}

# True when real device path $1 is a place SaveScript may back up and restore for package
# $2: internal storage, an SD card, or that package's own private folder.
path_allowed() {
  case $1 in
    /data/media/0/?*|/data/data/"$2"/?*) return 0 ;;
    /storage/?*/?*)
      v=${1#/storage/}; v=${v%%/*}
      case $v in emulated|self|*[!0-9A-Fa-f-]*) return 1 ;; esac
      return 0 ;;
  esac
  return 1
}

# $1 emu -> $W/resolved, lines "<saves|states>\t<ok|missing|error|exclude>\t<path or message>".
# A resolver line "-<path>" names a file or folder to leave out (exclude).
resolve_emu() {
  : > "$W/resolved"
  if ! emu_spec "$1"; then
    printf 'error\terror\tno usable EMU_%s line\n' "$1" >> "$W/resolved"
    return 1
  fi
  dest_r=$(read_path "$DEST")
  for kind in saves states; do
    if [ $kind = saves ]; then s=$SAVES_SPEC; else s=$STATES_SPEC; fi
    spec_paths $kind "$s" "$PKG" > "$W/res" 2>/dev/null
    while IFS= read -r p; do
      [ -n "$p" ] || continue
      case $p in
        '!'*) printf '%s\terror\t%s\n' $kind "${p#!}" >> "$W/resolved"; continue ;;
        -/*) p=${p#-}; st=exclude ;;
        /*) st= ;;
        *) printf '%s\terror\tnot absolute: %s\n' $kind "$p" >> "$W/resolved"; continue ;;
      esac
      case $p in *'/../'*|*/..|*'/./'*|*/.) printf '%s\terror\tpath not allowed %s\n' $kind "$p" >> "$W/resolved"; continue ;; esac
      rp=$(read_path "$p")
      if [ -z "$st" ]; then
        # Only internal storage, an SD card or this package's own folder, links resolved.
        if ! ap=$(real_path "$rp") || ! path_allowed "$ap" "$PKG"; then
          printf '%s\terror\tpath not allowed %s\n' $kind "$p" >> "$W/resolved"; continue
        fi
        case $dest_r/ in "$rp"/*) printf '%s\terror\tDEST is inside %s\n' $kind "$p" >> "$W/resolved"; continue ;; esac
        if [ -e "$R$rp" ]; then st=ok; else st=missing; fi
      fi
      printf '%s\t%s\t%s\n' $kind $st "$rp" >> "$W/resolved"
    done < "$W/res"
  done
  return 0
}

# find arguments, one per line in $W/walk: the sources in $W/srcs, then
# "( -path <x> -o ... ) -prune -o" for the patterns in $W/excl, so an excluded folder is
# never entered and an excluded file never read. The caller adds the test and action
# (with an explicit -print: find's implicit one would print the pruned paths too).
walk_args() {
  cat "$W/srcs" > "$W/walk"
  [ -s "$W/excl" ] || return 0
  { echo '('; awk 'NR > 1 { print "-o" } { print "-path"; print }' "$W/excl"; printf '%s\n' ')' -prune -o; } >> "$W/walk"
}

# Runs "$@" from folder $1 on every file named in $W/f0 (NUL separated, from find
# -print0), its output to file $2. Small batches through xargs, never find -exec {} +:
# toybox sizes those by sysconf(_SC_ARG_MAX), which can be more than execve takes, and a
# refused batch was lost without a word (#91). Without xargs, one file at a time. -> 1 when a command failed or fewer lines came out than files went in.
each_file() {
  ef_d=$1; ef_o=$2; shift 2
  : > "$ef_o"
  ef_n=$(tr -cd '\000' < "$W/f0" | wc -c | tr -d ' ')
  [ "$ef_n" = 0 ] && return 0
  [ -n "$XARGS_OK" ] || { printf 'x\000' | xargs -0 -s 65536 true > /dev/null 2>&1 && XARGS_OK=1 || XARGS_OK=0; }
  if [ "$XARGS_OK" = 1 ]; then
    ( cd "$ef_d" && xargs -0 -s 65536 "$@" ) < "$W/f0" > "$ef_o" 2>/dev/null || return 1
  else
    tr '\000' '\n' < "$W/f0" | ( cd "$ef_d" && while IFS= read -r ef_f; do "$@" "$ef_f" || exit 1; done ) > "$ef_o" 2>/dev/null || return 1
  fi
  [ "$(wc -l < "$ef_o" | tr -d ' ')" -ge "$ef_n" ]
}

# ---- manifest: size, mtime, hash, uid, gid, mode, path (tab separated, path last) ----
# Reads the source list in $W/srcs (paths relative to the root), writes $1. -> 1 when a
# file could not be read (nothing written): a short list would make files look removed.
build_manifest() {
  out=$1
  walk_args
  set --
  while IFS= read -r a; do set -- "$@" "$a"; done < "$W/walk"
  ( cd "$R/" && find "$@" -type f -print0 ) > "$W/f0" 2>/dev/null || return 1
  case $STAT_KIND in
    c) each_file "$R/" "$W/m.stat" stat -c "%s$TAB%Y$TAB%u$TAB%g$TAB%a$TAB%n" || return 1 ;;
    f) each_file "$R/" "$W/m.stat" stat -f "%z$TAB%m$TAB%u$TAB%g$TAB%Lp$TAB%N" || return 1 ;;
    *) tr '\000' '\n' < "$W/f0" | sed "s/^/-$TAB-$TAB-$TAB-$TAB-$TAB/" > "$W/m.stat" ;;
  esac
  if [ -n "$HASH" ]; then
    each_file "$R/" "$W/m.hash" $HASH || return 1
  else
    : > "$W/m.hash"
    note_no_hash
  fi
  # FILENAME, not NR == FNR: with no hash tool the hash list is empty.
  awk -v hl="$HASH_LEN" -v hs="$HASH_SKIP" '
    FILENAME == ARGV[1] { h[substr($0, hs + 1)] = substr($0, 1, hl); next }
    {
      rest = $0
      for (i = 0; i < 5; i++) rest = substr(rest, index(rest, "\t") + 1)
      head = substr($0, 1, length($0) - length(rest) - 1)
      split(head, f, "\t")
      x = (rest in h) ? h[rest] : "-"
      print f[1] "\t" f[2] "\t" x "\t" f[3] "\t" f[4] "\t" f[5] "\t" rest
    }' "$W/m.hash" "$W/m.stat" | LC_ALL=C sort -u -t "$TAB" -k7 > "$out"
  [ -s "$W/excl" ] && filter_manifest "$out"
  return 0
}

# Without md5sum or sha1sum, a file counts as changed when its size or modified time
# does (count_changed). Logged once.
note_no_hash() {
  nh="tools: no md5sum or sha1sum, changes are found by size and modified time"
  grep -qF "$nh" "$LOG" 2>/dev/null || log "$nh"
}

# Drops the lines of manifest $1 whose path (or a folder above it) matches a pattern
# in $W/excl. '*' also matches '/', the same as tar --exclude and find -path. The walk
# already left them out; this keeps the manifest exact wherever a find differs.
filter_manifest() {
  mf=$1
  set --
  while IFS= read -r x; do set -- "$@" "$x"; done < "$W/excl"
  : > "$mf.keep"
  while IFS= read -r line; do
    path=${line##*"$TAB"}
    drop=0
    for x; do case $path in $x|$x/*) drop=1; break ;; esac; done
    [ $drop = 1 ] || printf '%s\n' "$line" >> "$mf.keep"
  done < "$mf"
  mv -f "$mf.keep" "$mf"
}

# EXCLUDE_<emu>: comma separated globs, relative to each source folder. Writes full
# patterns (relative to the root, like tar member names) to $W/excl.
build_excludes() {
  : > "$W/excl"
  globs=$(conf_get "EXCLUDE_$1")
  [ -n "$globs" ] || return 0
  printf '%s\n' "$globs" | tr ',' '\n' | sed "s/^[ $TAB]*//; s/[ $TAB]*$//; s|^/*||; s|/*$||" > "$W/globs"
  while IFS= read -r g; do
    case /$g/ in //|*/../*) [ -n "$g" ] && log "error $1 bad exclude $g"; continue ;; esac
    while IFS= read -r s; do printf '%s/%s\n' "$s" "$g" >> "$W/excl"; done < "$W/srcs"
  done < "$W/globs"
}

# Files added, changed or removed between manifests $1 (old) and $2 (new). A file with a
# hash is compared without its mtime: the same content written again is not a change.
count_changed() {
  awk -F '\t' '
    function p(s,  r, i) { r = s; for (i = 0; i < 6; i++) r = substr(r, index(r, "\t") + 1); return r }
    function v() { return $1 "\t" ($3 == "-" ? $2 : "") "\t" $3 "\t" $4 "\t" $5 "\t" $6 }
    NR == FNR { old[p($0)] = v(); next }
    { k = p($0); if (!(k in old) || old[k] != v()) n++; seen[k] = 1 }
    END { for (k in old) if (!(k in seen)) n++; print n + 0 }' "$1" "$2"
}

same_file() { cmp -s "$1" "$2"; }

# ---- snapshots ----
# The newest snapshot id of emu $1, or nothing.
latest_id() {
  ls "$R$DEST/$1" 2>/dev/null | grep '\.meta$' | LC_ALL=C sort | tail -n 1 | sed 's/\.meta$//'
}

# The manifest stored in a .meta file.
meta_manifest() { sed '1,/^manifest:$/d' "$1" 2>/dev/null; }

lock_snap() {
  if mkdir "$LOCKD" 2>/dev/null; then echo $$ > "$LOCKD/pid"; return 0; fi
  read -r other < "$LOCKD/pid" 2>/dev/null
  case $other in ''|*[!0-9]*) other= ;; esac
  if [ -n "$other" ] && [ "$other" != $$ ] && [ -d "$R$PROC/$other" ]; then return 1; fi
  rm -rf "$LOCKD"
  mkdir "$LOCKD" 2>/dev/null || return 1
  echo $$ > "$LOCKD/pid"
}

unlock_snap() {
  [ -r "$LOCKD/pid" ] && read -r other < "$LOCKD/pid" && [ "$other" = $$ ] && rm -rf "$LOCKD"
  return 0
}

# Writes the archive (or folder) for the sources in $W/srcs to $ARC_BASE(.tar.gz|.d).
# -> 0 done, 1 failed, 3 tar complained but wrote it (a file changed while it read).
make_archive() {
  if [ $FMT = tgz ]; then
    set --
    while IFS= read -r x; do set -- "$@" "--exclude=$x"; done < "$W/excl"
    set -- "$@" -cf "$ARC_BASE.tar" -C "$R/"
    while IFS= read -r s; do set -- "$@" "$s"; done < "$W/srcs"
    rm -f "$ARC_BASE.tar" "$ARC_BASE.tar.gz"
    prog_run pack "$ARC_BYTES" tar $TAR_OPTS "$@"
    rc=$?
    [ -s "$ARC_BASE.tar" ] || return 1
    prog_run compress "$ARC_BYTES" gzip -f "$ARC_BASE.tar" || return 1
    [ $rc = 0 ] || return 3
  else
    # Folders and plain files, parents first, without entering excluded folders. A
    # file that is gone by now is skipped; the manifest check after the copy sees it.
    rm -rf "$ARC_BASE.d"
    prog copy 0 0 -
    walk_args
    set --
    while IFS= read -r a; do set -- "$@" "$a"; done < "$W/walk"
    ( cd "$R/" && find "$@" -print ) > "$W/copy" 2>/dev/null
    while IFS= read -r p; do
      if [ -L "$R/$p" ]; then continue
      elif [ -d "$R/$p" ]; then mkdir -p "$ARC_BASE.d/$p" || return 1
      elif [ -f "$R/$p" ]; then
        [ -d "$ARC_BASE.d/${p%/*}" ] || mkdir -p "$ARC_BASE.d/${p%/*}" || return 1
        cp -p "$R/$p" "$ARC_BASE.d/$p" 2>/dev/null || [ ! -e "$R/$p" ] || return 1
      fi
    done < "$W/copy"
  fi
  return 0
}

drop_partial() { rm -rf "$ARC_BASE.tar" "$ARC_BASE.tar.gz" "$ARC_BASE.d"; }

# $1 emu, $2 reason. Sets RESULT to backup|skip|missing|unstable|error and SNAP_ID.
# SNAP_FORCE=1 snapshots even when nothing changed, SNAP_SUFFIX is added to the id,
# SNAP_STATES overrides STATES. All three are reset afterwards.
snap_emu() {
  snap_emu_body "$@"
  rc=$?
  SNAP_FORCE=0; SNAP_SUFFIX=; SNAP_STATES=; PROG_SUB=
  return $rc
}

snap_emu_body() {
  states_on=${SNAP_STATES:-$STATES}; SNAP_ID=
  emu=$1; reason=$2; RESULT=error
  if ! resolve_emu "$emu"; then
    log "error $emu no usable EMU_$emu line"; return 1
  fi
  : > "$W/srcs.all"; : > "$W/miss"; : > "$W/rexcl"; has_states=0; res_err=0
  while IFS="$TAB" read -r kind st p; do
    case $st in
      error) log "error $emu $p"; res_err=1; continue ;;
      exclude) printf '%s\n' "${p#/}" >> "$W/rexcl"; continue ;;
      missing) [ $kind = saves ] || [ "$states_on" = 1 ] && printf '%s\n' "$p" >> "$W/miss"; continue ;;
    esac
    [ $kind = states ] && [ "$states_on" != 1 ] && continue
    [ $kind = states ] && has_states=1
    printf '%s\n' "${p#/}" >> "$W/srcs.all"
  done < "$W/resolved"
  LC_ALL=C sort -u "$W/srcs.all" | awk '{ for (i = 1; i <= n; i++) if (index($0, k[i] "/") == 1) next; k[++n] = $0; print }' > "$W/srcs"
  if [ ! -s "$W/srcs" ] && not_installed "$PKG"; then log "missing $emu not installed"; RESULT=missing; return 0; fi
  while IFS= read -r p; do log "missing $emu $p"; done < "$W/miss"
  if [ ! -s "$W/srcs" ]; then
    [ -s "$W/miss" ] || [ $res_err = 1 ] || log "missing $emu no save folder found"
    RESULT=missing; return 0
  fi
  build_excludes "$emu"
  cat "$W/rexcl" >> "$W/excl"
  # GAMES_<emu> picks the games (games_pick in savescript_games.sh, sourced once); a
  # pre-restore, pre-move or pre-sync snapshot takes everything.
  GAMES_META='*'
  if [ "$reason" != prerestore ] && [ "$reason" != premove ] && [ "$reason" != presync ]; then
    [ "$GAMES_LOADED" = 1 ] || { need_lib savescript_games.sh now && GAMES_LOADED=1; } || return 1
    games_pick "$emu" || { [ "$RESULT" = skip ] && return 0; return 1; }
  fi
  # Another emulator in this run already had the same folders (cmd_now keeps done.<emu>).
  cat "$W/srcs" "$W/excl" > "$W/key"
  for f in "$W"/done.*; do
    [ -f "$f" ] && cmp -s "$W/key" "$f" || continue
    log "skip $emu same folder as ${f##*/done.}"; rm -f "$W/key"; RESULT=skip; return 0
  done

  dir=$R$DEST/$emu
  if ! mkdir -p "$dir" 2>/dev/null; then log "error $emu cannot write $DEST/$emu"; return 1; fi
  last=$(latest_id "$emu")
  : > "$W/last"
  [ -n "$last" ] && meta_manifest "$dir/$last.meta" > "$W/last"

  tries=0
  while :; do
    prog scan 0 0 -
    if ! build_manifest "$W/m1"; then
      log "error $emu cannot read every file"
      tries=$((tries + 1))
      if [ $tries -ge 2 ]; then log "unstable $emu"; RESULT=unstable; return 0; fi
      sleep "$SETTLE"; continue
    fi
    files=$(wc -l < "$W/m1" | tr -d ' ')
    if [ "$files" = 0 ] && [ "$SNAP_FORCE" != 1 ]; then log "skip $emu empty"; RESULT=skip; return 0; fi
    changed=$(count_changed "$W/last" "$W/m1")
    if [ -n "$last" ] && [ "$SNAP_FORCE" != 1 ] && [ "$changed" = 0 ]; then
      log "skip $emu unchanged"; RESULT=skip; return 0
    fi
    n=0
    while :; do
      set -- $(date '+%s %Y-%m-%d_%H%M%S')
      now_s=$1; id=$2$SNAP_SUFFIX
      [ -e "$dir/$id.meta" ] || [ -e "$dir/$id.tar.gz" ] || [ -e "$dir/$id" ] || break
      n=$((n + 1)); [ $n -gt 3 ] && { log "error $emu no free snapshot id"; return 1; }
      sleep 1
    done
    ARC_BASE=$dir/.$id.partial
    ARC_BYTES=$(awk -F '\t' '{ s += $1 } END { printf "%.0f\n", s }' "$W/m1")
    make_archive
    case $? in
      0) prog check 0 0 -; build_manifest "$W/m2" && same_file "$W/m1" "$W/m2" && break ;;
      3) ;;
      *) log "error $emu archive failed"; drop_partial; return 1 ;;
    esac
    drop_partial
    tries=$((tries + 1))
    if [ $tries -ge 2 ]; then log "unstable $emu"; RESULT=unstable; return 0; fi
    sleep "$SETTLE"
  done

  prog write 0 0 -
  if [ $FMT = tgz ]; then
    mv -f "$ARC_BASE.tar.gz" "$dir/$id.tar.gz" || { drop_partial; log "error $emu cannot write $DEST/$emu"; return 1; }
    bytes=$(wc -c < "$dir/$id.tar.gz" | tr -d ' ')
  else
    mv -f "$ARC_BASE.d" "$dir/$id" || { drop_partial; log "error $emu cannot write $DEST/$emu"; return 1; }
    bytes=$(awk -F '\t' '{ s += $1 } END { print s + 0 }' "$W/m1")
  fi
  ver=$(installed_version "$PKG")
  {
    echo "id=$id"
    echo "emu=$emu"
    echo "package=$PKG"
    echo "time=$now_s"
    echo "bytes=$bytes"
    echo "files=$files"
    echo "version=${ver:--}"
    echo "states=$has_states"
    echo "games=$GAMES_META"
    echo "format=$FMT"
    echo "reason=$reason"
    echo "ctl=$VERSION"
    echo "manifest:"
    cat "$W/m1"
  } > "$dir/.$id.meta.tmp" && mv -f "$dir/.$id.meta.tmp" "$dir/$id.meta"
  log "backup $emu snap=$id files=$files changed=$changed bytes=$bytes reason=$reason"
  RESULT=backup; SNAP_ID=$id
}

# True when pm runs and does not list package $1.
not_installed() {
  out=$(pm path "$1" 2>/dev/null)
  [ $? != 127 ] || return 1
  case $out in *package:*) return 1 ;; esac
  return 0
}

# versionName of package $1 from dumpsys, or nothing.
installed_version() {
  dumpsys package "$1" 2>/dev/null | sed -n 's/.*versionName=\([^ ]*\).*/\1/p' | head -n 1 | tr -d '\r'
}

# SELinux label of $1, or nothing.
label_of() {
  l=$(ls -Zd "$1" 2>/dev/null | awk '{ print $1 }')
  case $l in *:*:*) ;; *) l=$(stat -c %C "$1" 2>/dev/null) ;; esac
  case $l in *:*:*) ;; *) l= ;; esac
  case $l in *[!A-Za-z0-9_:,.-]*) l= ;; esac
  echo "$l"
}

# ---- commands ----
# -> 0 done, 1 something failed, 2 bad arguments, 3 another snapshot or restore holds the lock.
cmd_now() {
  why=${2:-manual}
  case $why in manual|close|interval) ;; *) say "now failed: '$why' is not a reason"; return 2 ;; esac
  case $1 in
    ''|all) enabled_emus > "$W/emus" ;;
    *)
      if ! valid_id "$1"; then say "now failed: '$1' is not a valid emulator id"; return 2; fi
      echo "$1" > "$W/emus" ;;
  esac
  if [ ! -s "$W/emus" ]; then say "now: no emulators configured"; return 1; fi
  if ! lock_snap; then say "now: another snapshot is in progress"; return 3; fi
  done_n=0; skip_n=0; miss_n=0; bad_n=0; err_n=0; n_e=0; all_e=$(wc -l < "$W/emus" | tr -d ' ')
  while IFS= read -r e; do
    n_e=$((n_e + 1)); PROG_SUBJ=$e; PROG_ID=-; PROG_PART=$n_e/$all_e
    snap_emu "$e" "$why"
    case $RESULT in
      backup) done_n=$((done_n + 1)); PROG_ID=$SNAP_ID; prog prune 0 0 -; have_restore_lib && prune_emu "$e" quiet ;;
      skip) skip_n=$((skip_n + 1)) ;;
      missing) miss_n=$((miss_n + 1)) ;;
      unstable) bad_n=$((bad_n + 1)) ;;
      *) err_n=$((err_n + 1)) ;;
    esac
    case $RESULT in backup|skip) [ -f "$W/key" ] && mv -f "$W/key" "$W/done.$e" ;; esac
    rm -f "$W/key"
  done < "$W/emus"
  unlock_snap
  say "now: $done_n backed up, $skip_n unchanged, $miss_n missing, $bad_n unstable, $err_n failed"
  [ $bad_n = 0 ] && [ $err_n = 0 ]
}

# Prints the SNAP lines of emu $1.
list_emu() {
  d=$R$DEST/$1
  ls "$d" 2>/dev/null | grep '\.meta$' | LC_ALL=C sort > "$W/metas"
  while IFS= read -r m; do
    id=${m%.meta}
    valid_id "$id" || continue
    [ -f "$d/$id.tar.gz" ] || [ -d "$d/$id" ] || continue
    awk -v emu="$1" -v id="$id" '
      /^manifest:$/ { exit }
      { i = index($0, "="); if (i) v[substr($0, 1, i - 1)] = substr($0, i + 1) }
      END {
        t = v["time"]; b = v["bytes"]; f = v["files"]; s = v["states"]; ver = v["version"]
        if (t !~ /^[0-9]+$/) t = 0; if (b !~ /^[0-9]+$/) b = 0; if (f !~ /^[0-9]+$/) f = 0
        if (s != "1") s = 0; gsub(/[ \t]/, "_", ver); if (ver == "") ver = "-"
        print "SNAP " emu " " id " " t " " b " " f " " ver " " s
      }' "$d/$m"
  done < "$W/metas"
}

cmd_list() {
  if [ -n "$1" ] && ! valid_id "$1"; then say "list failed: '$1' is not a valid emulator id"; return 2; fi
  if [ -n "$1" ]; then echo "$1" > "$W/dirs"; else ls "$R$DEST" 2>/dev/null | LC_ALL=C sort > "$W/dirs"; fi
  : > "$W/list"
  while IFS= read -r e; do
    valid_id "$e" && [ "$e" != _apps ] && [ "$e" != _sync ] && [ -d "$R$DEST/$e" ] || continue
    list_emu "$e" >> "$W/list"
  done < "$W/dirs"
  [ -z "$1" ] && [ -r "$CODE/savescript_apps.sh" ] && . "$CODE/savescript_apps.sh" && app_list_lines >> "$W/list"
  if ! cat "$W/list" > "$LISTF" 2>/dev/null; then say "list failed: cannot write $LISTF"; return 1; fi
  say "list written to $LISTF (snapshots: $(grep -c '^SNAP ' "$W/list"))"
}

cmd_report() {
  {
    echo "SAVESCRIPT report, $(date '+%Y-%m-%d %H:%M:%S')"
    echo
    echo "== state"
    echo "version: $VERSION"
    echo "autostart: $(autostart_state)"
    echo "config: ${CONFF:-(none, defaults in use)}"
    echo "DEST=$DEST STATES=$STATES KEEP=$KEEP KEEP_DAILY=$KEEP_DAILY INTERVAL=$INTERVAL SETTLE=$SETTLE"
    echo "ENABLED=${ENABLED:-(all)}"
    echo "PC_MAX_MB=$PC_MAX_MB PC_STEAM_CLOUD=$PC_STEAM_CLOUD"
    if [ -d "$R$DEST" ]; then echo "DEST exists"; else echo "DEST does not exist yet"; fi
    echo
    echo "== tools"
    tools_line
    echo "resolver: $([ -r "$RESOLVER" ] && echo present || echo absent)"
    echo
    echo "== device"
    for prop in ro.product.model ro.build.display.id ro.build.version.release; do
      echo "$prop=$(getprop $prop 2>/dev/null)"
    done
    echo
    echo "== emulators"
    enabled_emus > "$W/en"
    defined_emus > "$W/def"
    cat "$W/en" "$W/def" | awk '!seen[$0]++' > "$W/all"
    while IFS= read -r e; do
      on=no; grep -qxF "$e" "$W/en" && on=yes
      if emu_spec "$e"; then echo "-- $e (enabled: $on) package=$PKG"; else echo "-- $e (enabled: $on)"; fi
      resolve_emu "$e"
      while IFS="$TAB" read -r kind st p; do echo "  $kind $st $p"; done < "$W/resolved"
      x=$(conf_get "EXCLUDE_$e"); [ -n "$x" ] && echo "  exclude $x"
      x=$(conf_get "GAMES_$e"); echo "  games ${x:-(none chosen: nothing is backed up)}"
    done < "$W/all"
    echo
    echo "== config file"
    if [ -n "$CONFF" ]; then cat "$CONFF"; else echo "(none)"; fi
    echo
    echo "== log (last 200 lines)"
    tail -n 200 "$LOG" 2>/dev/null
  } > "$REPORT" 2>&1
  say "report written to $REPORT"
}

# savescript_restore.sh (restore and prune) next to this file, sourced once.
have_restore_lib() {
  [ "$RESTORE_LOADED" = 1 ] && return 0
  [ -r "$RESTORE_LIB" ] || return 1
  . "$RESTORE_LIB" && RESTORE_LOADED=1
}

# savescript_service.sh (start, stop, autostart, uninstall) next to this file.
need_service_lib() {
  if [ -r "$SERVICE_LIB" ] && . "$SERVICE_LIB"; then return 0; fi
  log "error $1 needs savescript_service.sh"
  say "$1 failed: savescript_service.sh is missing from $CODE"
  return 1
}

# Sources $1 from this file's folder for command $2.
need_lib() {
  [ -r "$CODE/$1" ] && . "$CODE/$1" && return 0
  log "error $2 needs $1"; say "$2 failed: $1 is missing from $CODE"; return 1
}

need_restore_lib() {
  have_restore_lib && return 0
  log "error $1 needs savescript_restore.sh"
  say "$1 failed: savescript_restore.sh is missing from $CODE"
  return 1
}

cleanup() {
  crc=$?
  [ "$PROG_ON" = 1 ] && prog_end "$crc"
  [ -n "$W" ] && rm -rf "$W"
  [ -n "$MARKER" ] && rm -f "$MARKER"
  rm -rf "$R$RUN/stage.$$" "$R$RUN/move.$$" "$R$RUN/xfer.$$"
  unlock_snap
  [ "${SB_FAKE_PROC:-0}" = 1 ] && rm -rf "$R$PROC/$$"
  return 0
}

# ---- the run folder ----
# /data/local/tmp/savescript holds the code the watcher runs as root and every run's work
# files, so it must be root's (SB_RUN_UID in the tests), mode 700 and not a link. Makes it,
# fixes a wrong owner or mode (logged), else fails with WHY and a log line.
# savescript_watch.sh checks the same before it runs anything from the folder.
RUN_UID=${SB_RUN_UID:-0}
run_attrs() { stat -c '%u %a' "$R$RUN" 2>/dev/null || stat -f '%u %Lp' "$R$RUN" 2>/dev/null; }
run_attrs_ok() { [ "$1" = "$RUN_UID" ] && [ "${2#"${2%???}"}" = 700 ]; }

secure_run() {
  if [ ! -e "$R$RUN" ] && [ ! -L "$R$RUN" ]; then
    mkdir -p -m 700 "$R$RUN" 2>/dev/null && chown 0:0 "$R$RUN" 2>/dev/null
  fi
  if [ -L "$R$RUN" ]; then WHY="$RUN is a link"; return 1; fi
  set -- $(run_attrs)
  run_attrs_ok "$@" && return 0
  was="owner ${1:-?}, mode ${2:-?}"
  chown 0:0 "$R$RUN" 2>/dev/null; chmod 700 "$R$RUN" 2>/dev/null
  set -- $(run_attrs)
  if run_attrs_ok "$@"; then log "fixed $RUN (was $was)"; return 0; fi
  WHY="$RUN has owner ${1:-?} and mode ${2:-?}, which cannot be fixed"
  log "error $WHY"
  return 1
}

main() {
  if ! secure_run; then say "${1:-savescript_ctl.sh} refused: $WHY"; echo "$WHY"; return 1; fi
  W=$R$RUN/work.$$
  rm -rf "$W"; mkdir -p "$W" || { echo "cannot write $R$RUN"; return 1; }
  TMPDIR=$W; export TMPDIR
  : > "$W/excl"
  trap cleanup EXIT
  trap 'PROG_SIG=1; exit 1' INT TERM HUP
  # Tests only: a /proc/<pid> entry under SB_ROOT, so lock owners look alive.
  [ "${SB_FAKE_PROC:-0}" = 1 ] && mkdir -p "$R$PROC/$$"
  load_conf
  case $1 in list|report|games|restore|move|export|import|applist|appbackup|apprestore|prune|now|sync|start|stop|autostart|uninstall) note_dead_watcher ;; esac
  # Progress is never needed: without savescript_progress.sh (the run folder's copy) a
  # command runs without it.
  case $1 in
    now|restore|move|export|import|appbackup|apprestore)
      [ -z "$SAVESCRIPT_WATCHER" ] && [ -r "$CODE/savescript_progress.sh" ] && . "$CODE/savescript_progress.sh" &&
        prog_begin "$1" ;;
  esac
  case $1 in
    list) cmd_list "$2" ;;
    report) detect_tools; cmd_report ;;
    games) detect_tools; need_lib savescript_games.sh games && cmd_games "$2" ;;
    restore) detect_tools; need_restore_lib restore && cmd_restore "$2" "$3" ;;
    move)
      detect_tools; need_restore_lib move && need_lib savescript_games.sh move && GAMES_LOADED=1 &&
        need_lib savescript_move.sh move && shift && cmd_move "$@" ;;
    export|import)
      detect_tools; need_restore_lib "$1" && need_lib savescript_games.sh "$1" && GAMES_LOADED=1 &&
        need_lib savescript_title.sh "$1" && need_lib savescript_transfer.sh "$1" && c=$1 && shift && "cmd_$c" "$@" ;;
    applist|appbackup|apprestore)
      detect_tools; need_restore_lib "$1" && need_lib savescript_transfer.sh "$1" &&
        need_lib savescript_apps.sh "$1" && c=$1 && shift && "cmd_$c" "$@" ;;
    prune) need_restore_lib prune && cmd_prune "$2" ;;
    sync) detect_tools; need_restore_lib sync && need_lib savescript_title.sh sync && need_lib savescript_sync.sh sync && shift && cmd_sync "$@" ;;
    now) detect_tools; cmd_now "$2" "$3" ;;
    start|stop|uninstall) detect_tools; need_service_lib "$1" && "cmd_$1" ;;
    autostart) detect_tools; need_service_lib autostart && cmd_autostart "$2" ;;
    *) echo "usage: savescript_ctl.sh now [emu|all] [reason] | list [emu] | report | games [emu|all] | restore <emu> <id> | move <src emu> <id> <key> <dst emu> <container> [plan] [profile=<a>:<b>] | export <emu> <id> | import <file> [plan] [as=<emu>] [profile=<id>] | applist | appbackup request | apprestore request | prune [emu|all] | sync <id> close [retry] | sync request [plan] | sync status | start | stop | autostart on|off | uninstall"; return 2 ;;
  esac
  rc=$?
  trim_log
  return $rc
}

# The watcher sources this file with SAVESCRIPT_LIB=1 for its functions only.
[ "${SAVESCRIPT_LIB:-0}" = 1 ] || main "$@"
