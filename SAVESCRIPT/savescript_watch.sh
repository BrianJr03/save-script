#!/system/bin/sh
# savescript_watch.sh - SaveScript's background watcher. "savescript_ctl.sh start" copies
# it to /data/local/tmp/savescript and starts it; with autostart on, /data/boot_start.sh
# starts it at boot. ThorSM finds it by "savescript_watch" in its command line.
#
# Every few seconds it checks each enabled emulator. It counts as open once one of its
# processes (the package's own, or one named <package>:<name> such as Peanuts Native's
# ":game", where the game runs while the package's own process sits cached) has had an
# oom_score_adj of OPEN_ADJ or less (in the foreground, or visible on the second screen) on
# OPEN_CHECKS checks in a row, and stays open while one is below CLOSE_ADJ; it is closed
# when none is, or they are all gone. A process that only wakes up in the background
# (Android gives a content provider or a broadcast its caller's adj for a moment) never
# counts. SETTLE seconds after a close it runs
# "savescript_ctl.sh now <emu> close" (then "sync <id> close" for its save sync groups,
# and "sync <id> close retry" for a pending group once its target has no process below
# CLOSE_ADJ and neither app has a close snapshot due); while an emulator stays open it runs
# "now <emu> interval" every INTERVAL minutes. An emulator being restored is left alone.
#
# It only ever runs and sources the copies in /data/local/tmp/savescript ("start" puts
# them there); the folder "start" ran from is read for the config and gets the status
# file, but no code from it runs here.
#
# Test knobs (unset on the device): SB_ROOT, SB_WATCH_POLL (seconds between checks),
# SB_WATCH_MAX (stop after this many checks), SB_BOOT_WAIT (seconds), SB_INTERVAL_UNIT
# (seconds in an INTERVAL minute), SB_FAKE_PROC=1 (write our command line under SB_ROOT).

RUN=/data/local/tmp/savescript
RUND=${SB_ROOT:-}$RUN
POLL=${SB_WATCH_POLL:-5}
MAX_CHECKS=${SB_WATCH_MAX:-0}
BOOT_WAIT=${SB_BOOT_WAIT:-300}
UNIT=${SB_INTERVAL_UNIT:-60}

# The run folder holds this file and the code it runs as root: it must be root's
# (SB_RUN_UID in the tests), mode 700 and not a link (savescript_ctl.sh's secure_run). A
# wrong owner or mode is fixed; if it can't be, nothing else from the folder runs.
run_ok() {
  [ -L "$RUND" ] && return 1
  set -- $(stat -c '%u %a' "$RUND" 2>/dev/null || stat -f '%u %Lp' "$RUND" 2>/dev/null)
  RUN_WAS="owner ${1:-?}, mode ${2:-?}"
  [ "$1" = "${SB_RUN_UID:-0}" ] && [ "${2#"${2%???}"}" = 700 ]
}
RUN_FIXED=
if ! run_ok; then
  RUN_FIXED=$RUN_WAS
  [ -L "$RUND" ] || { chown 0:0 "$RUND"; chmod 700 "$RUND"; } 2>/dev/null
  if ! run_ok; then
    [ -L "$RUND" ] || echo "$(date '+%m-%d %H:%M:%S') error watch: $RUN has $RUN_WAS, which cannot be fixed; not starting" >> "$RUND/savescript_log.txt"
    exit 1
  fi
fi

SAVESCRIPT_LIB=1
. "$RUND/savescript_ctl.sh" || exit 1
. "$RUND/savescript_service.sh" || exit 1
[ -r "$RUND/savescript_sync.sh" ] && . "$RUND/savescript_sync.sh"
unset SAVESCRIPT_LIB
set_code "$RUND"
[ -n "$RUN_FIXED" ] && log "watch: fixed $RUN (was $RUN_FIXED)"
WS=$RUND/watch.state
OWNS_LOCK=0
CONF_KEY=
W=$RUND/watch.work.$$
TMPDIR=$W; export TMPDIR

if [ "${SB_FAKE_PROC:-0}" = 1 ]; then
  mkdir -p "$R$PROC/$$" && printf 'sh %s\n' "$0" > "$R$PROC/$$/cmdline"
fi

# The folder "start" ran from, once internal storage is up, else our own copies.
pick_here() {
  h=$(cat "$HOMEF" 2>/dev/null)
  if [ -n "$h" ] && [ -r "$h/savescript_ctl.sh" ]; then set_here "$h"; else set_here "$RUND"; fi
}

# Reloads the config when the folder, the file, its mtime, its size or its checksum
# changed. Saving through shared storage can leave the mtime as it was, so an edit that
# keeps the size is only seen by the checksum (md5sum, else cksum).
reload_conf() {
  pick_here
  pick_conf
  m=$(stat -c %Y "$CONFF" 2>/dev/null || stat -f %m "$CONFF" 2>/dev/null)
  csum=
  [ -n "$CONFF" ] && csum=$(md5sum < "$CONFF" 2>/dev/null || cksum < "$CONFF" 2>/dev/null)
  key="$CONFF $m $(wc -c < "$CONFF" 2>/dev/null) $csum"
  [ "$key" = "$CONF_KEY" ] && return 0
  CONF_KEY=$key
  load_conf
  log "watch config ${CONFF:-(none)}"
  command -v sync_watch_conf > /dev/null && sync_watch_conf
}

# True when the storage DEST is on is mounted.
storage_ready() {
  case $DEST in
    /sdcard|/sdcard/*|/storage/emulated/*|/storage/self/*) [ -d "$R/sdcard/Android" ] ;;
    /storage/*/*) u=${DEST#/storage/}; [ -d "$R/storage/${u%%/*}" ] ;;
    *) return 0 ;;
  esac
}

# Waits until "$1" succeeds, up to BOOT_WAIT seconds. $2 names it for the log.
wait_for() {
  t0=$(date +%s)
  until $1; do
    if [ $(($(date +%s) - t0)) -ge "$BOOT_WAIT" ]; then
      log "watch: $2 not ready after ${BOOT_WAIT}s, watching anyway"
      return 1
    fi
    sleep 1
  done
}

boot_done() { [ "$(getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ]; }
storage_up() { reload_conf; storage_ready; }

# Package $1's processes (its own, from pidof, and its <package>:<name> ones, from the
# process list check_all takes) -> 2 a process at OPEN_ADJ or less (foreground), 1 one
# below CLOSE_ADJ, 0 none (closed).
app_state() {
  ast=0
  for p in $(pidof "$1" 2>/dev/null) $(awk -v n="$1:" 'index($2, n) == 1 { print $1 }' "$W/procs" 2>/dev/null); do
    adj=$(cat "$R$PROC/$p/oom_score_adj" 2>/dev/null)
    case $adj in ''|-|*[!0-9-]*) continue ;; esac
    [ "$adj" -le "$OPEN_ADJ" ] && return 2
    [ "$adj" -lt "$CLOSE_ADJ" ] && ast=1
  done
  return $ast
}

# True while a live restore of emu $1 holds its marker.
restoring() {
  mk=$R$RUN/restoring.$1
  [ -e "$mk" ] || return 1
  rp=$(cat "$mk" 2>/dev/null)
  case $rp in ''|*[!0-9]*) return 0 ;; esac
  [ -d "$R$PROC/$rp" ]
}

# Runs "now <emu> <reason>" with our own copy of savescript_ctl.sh, for the config and
# status in HERE. Fails (try again later) when storage is not mounted or another
# snapshot or restore holds the lock.
snap() {
  storage_ready || return 1
  SAVESCRIPT_WATCHER=$$ SAVESCRIPT_HERE=$HERE "$SH" "$RUND/savescript_ctl.sh" now "$1" "$2" < /dev/null > /dev/null 2>&1
  [ $? != 3 ]
}

# State per emu in $WS: <emu>.open holds the time of the last open snapshot (or of the
# open), <emu>.closed the time it closed while its close snapshot is pending.
# State per emu in $WS: <emu>.fg counts the checks in a row it was in the foreground
# before it counts as open. A close snapshot still pending stays pending until then.
check_emu() {
  e=$1; s=$WS/$e
  emu_spec "$e" || return 0
  if restoring "$e"; then rm -f "$s.open" "$s.closed" "$s.fg"; return 0; fi
  now_s=$(date +%s)
  app_state "$PKG"; ast=$?
  if [ -f "$s.open" ] && [ $ast != 0 ]; then
    [ "$INTERVAL" -gt 0 ] || return 0
    last=$(cat "$s.open" 2>/dev/null); case $last in ''|*[!0-9]*) last=$now_s ;; esac
    [ $((now_s - last)) -ge $((INTERVAL * UNIT)) ] || return 0
    snap "$e" interval && echo "$now_s" > "$s.open"
    return 0
  fi
  if [ ! -f "$s.open" ] && [ $ast = 2 ]; then
    fg=0; [ -f "$s.fg" ] && read -r fg < "$s.fg"
    case $fg in ''|*[!0-9]*) fg=0 ;; esac
    fg=$((fg + 1))
    if [ $fg -ge "$OPEN_CHECKS" ]; then
      rm -f "$s.fg" "$s.closed"; echo "$now_s" > "$s.open"; log "open $e"; return 0
    fi
    echo $fg > "$s.fg"
  elif [ -f "$s.fg" ]; then
    rm -f "$s.fg"
  fi
  if [ -f "$s.open" ]; then rm -f "$s.open"; echo "$now_s" > "$s.closed"; log "closed $e"; fi
  [ -f "$s.closed" ] || return 0
  t=$(cat "$s.closed" 2>/dev/null); case $t in ''|*[!0-9]*) t=0 ;; esac
  [ $((now_s - t)) -ge "$SETTLE" ] || return 0
  snap "$e" close || return 0
  rm -f "$s.closed"
  # Written or unchanged (an interval snapshot may hold the final save): the save sync
  # groups of $e decide from their hashes (savescript_sync.sh).
  command -v sync_watch_close > /dev/null && sync_watch_close "$e"
  return 0
}

check_all() {
  reload_conf
  enabled_emus > "$WS/emus"
  # Once per check: the processes with a ":" in their name (PID NAME), for app_state.
  ps -A -o PID,NAME 2>/dev/null | awk '$1 ~ /^[0-9]+$/ && index($2, ":") { print $1, $2 }' > "$W/procs"
  while IFS= read -r em; do check_emu "$em"; done < "$WS/emus"
  command -v sync_watch_retry > /dev/null && sync_watch_retry
  trim_log
}

watch_lock() {
  if ! mkdir "$WLOCK" 2>/dev/null; then
    other=$(cat "$WLOCK/pid" 2>/dev/null)
    if watcher_alive "$other" && [ "$other" != $$ ]; then
      log "watch: already running (pid $other)"; return 1
    fi
    log "watch: stale lock (pid ${other:-none}) removed"
    rm -rf "$WLOCK"
    mkdir "$WLOCK" 2>/dev/null || return 1
  fi
  echo $$ > "$WLOCK/pid"; echo $$ > "$WPIDF"; OWNS_LOCK=1
}

watch_cleanup() {
  if [ $OWNS_LOCK = 1 ] && [ "$(cat "$WLOCK/pid" 2>/dev/null)" = $$ ]; then
    rm -rf "$WLOCK" "$WPIDF" "$WS"
  fi
  rm -rf "$W"
  [ "${SB_FAKE_PROC:-0}" = 1 ] && rm -rf "$R$PROC/$$"
  return 0
}

watch_end() {
  trap - EXIT INT TERM HUP
  if [ $OWNS_LOCK = 1 ]; then log "stopped"; say "stopped"; fi
  watch_cleanup
  exit 0
}

main_watch() {
  mkdir -p "$RUND" 2>/dev/null
  trap watch_end EXIT INT TERM HUP
  watch_lock || { trap - EXIT; watch_cleanup; exit 0; }
  rm -rf "$WS" "$W"; mkdir -p "$WS" "$W"
  log "watch: started (pid $$)"
  wait_for boot_done "boot"
  wait_for storage_up "storage for $DEST"
  log "watch: watching $(enabled_emus | tr '\n' ' ')"
  say "running (pid $$)"
  i=0
  while :; do
    check_all
    i=$((i + 1))
    [ "$MAX_CHECKS" -gt 0 ] && [ $i -ge "$MAX_CHECKS" ] && break
    sleep "$POLL" &
    wait $!
  done
  watch_end
}

main_watch
