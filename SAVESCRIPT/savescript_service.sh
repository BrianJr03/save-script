# savescript_service.sh - start, stop, autostart and uninstall for SaveScript.
# savescript_ctl.sh sources this file (and savescript_watch.sh does too); it uses the
# ctl's helpers and variables (R, RUN, PROC, BOOTF, WATCH, BOOT_LINE, SH, W, WLOCK, log,
# say, lock_snap, watcher_alive, label_of, ...). POSIX sh (mksh, dash).
#
# The watcher runs from /data/local/tmp/savescript, so it does not depend on internal
# storage being mounted at boot. /data/boot_start.sh is shared with AynRamScript, which
# removes its own line with `grep -v dropcache_body` and rewrites the file on every start
# and stop. SaveScript owns exactly one line there (BOOT_LINE), which never contains
# "dropcache_body", and leaves every other line as it is.

BLOCK=$R$RUN/boot.lock
WANTF=$R$RUN/autostart.on
HOMEF=$R$RUN/home
RUN_FILES="savescript_watch.sh savescript_ctl.sh savescript_service.sh savescript_restore.sh savescript_resolve.sh savescript_games.sh savescript_move.sh savescript_title.sh savescript_sync.sh savescript_notify.sh savescript.conf.example"

# The running watcher's pid, or nothing.
watch_pid() {
  p=$(cat "$WLOCK/pid" 2>/dev/null)
  watcher_alive "$p" && echo "$p"
}

# mkdir lock $1. A lock whose pid is gone from /proc is stale and taken over.
lock_dir() {
  if mkdir "$1" 2>/dev/null; then echo $$ > "$1/pid"; return 0; fi
  other=$(cat "$1/pid" 2>/dev/null)
  case $other in ''|*[!0-9]*) other= ;; esac
  if [ -n "$other" ] && [ "$other" != $$ ] && [ -d "$R$PROC/$other" ]; then return 1; fi
  rm -rf "$1"
  mkdir "$1" 2>/dev/null || return 1
  echo $$ > "$1/pid"
}

unlock_dir() {
  [ "$(cat "$1/pid" 2>/dev/null)" = $$ ] && rm -rf "$1"
  return 0
}

# Copies the watcher and the code it runs from this file's folder (CODE) to
# /data/local/tmp/savescript, plus the config, and records HERE so the watcher reads the
# config and writes the status file there. The watcher and the snapshots it starts only
# run these copies, so running start again is how new code is installed; that logs
# "watch: code updated" when a copy changed.
install_run() {
  secure_run || return 1
  [ -r "$CODE/savescript_watch.sh" ] || { WHY="savescript_watch.sh is missing from $CODE"; return 1; }
  if [ "$(cd "$CODE" 2>/dev/null && pwd -P)" != "$(cd "$R$RUN" && pwd -P)" ]; then
    upd=0
    for f in $RUN_FILES savescript.conf; do
      src=$CODE/$f; [ $f = savescript.conf ] && src=$HERE/$f
      [ -r "$src" ] || continue
      case $f in *.sh) cmp -s "$src" "$R$RUN/$f" || upd=1 ;; esac
      cp -f "$src" "$R$RUN/.$f.tmp" 2>/dev/null && mv -f "$R$RUN/.$f.tmp" "$R$RUN/$f" ||
        { WHY="cannot write $RUN"; return 1; }
    done
    printf '%s\n' "$HERE" > "$HOMEF"
    [ $upd = 1 ] && log "watch: code updated"
  fi
  return 0
}

# ---- /data/boot_start.sh ----
# Mode and owner of $1 -> BMODE, BOWNER.
boot_attrs() {
  case $STAT_KIND in
    c) set -- $(stat -c '%a %u:%g' "$1" 2>/dev/null) ;;
    f) set -- $(stat -f '%Lp %u:%g' "$1" 2>/dev/null) ;;
    *) set -- ;;
  esac
  BMODE=${1:-600}; BOWNER=${2:-0:0}
}

# Adds (on) or removes (off) BOOT_LINE. Other lines keep their bytes and order. The new
# file is written next to the old one with its mode, owner and label, then moved over it.
boot_edit() {
  f=$R$BOOTF
  lock_dir "$BLOCK" || { log "error autostart: $BOOTF is being edited by another run"; return 1; }
  boot_edit_locked "$1"
  brc=$?
  unlock_dir "$BLOCK"
  return $brc
}

boot_edit_locked() {
  orig=$W/boot.orig; tmp=${f%/*}/.boot_start.sh.savescript.$$
  if [ -e "$f" ]; then
    cat "$f" > "$orig" 2>/dev/null || { log "error autostart: cannot read $BOOTF"; return 1; }
  elif [ "$1" = off ]; then
    return 0
  else
    : > "$orig"
  fi
  n=$(grep -cF "$WATCH" "$orig")
  if [ "$1" = on ]; then
    [ "$n" = 1 ] && grep -qxF "$BOOT_LINE" "$orig" && return 0
    if [ "$n" = 0 ]; then cat "$orig" > "$tmp"; else grep -vF "$WATCH" "$orig" > "$tmp"; fi
    [ -s "$tmp" ] && [ "$(tail -c 1 "$tmp" | wc -l | tr -d ' ')" = 0 ] && echo >> "$tmp"
    printf '%s\n' "$BOOT_LINE" >> "$tmp"
  else
    [ "$n" = 0 ] && return 0
    grep -vF "$WATCH" "$orig" > "$tmp"
  fi
  if [ -e "$f" ]; then
    boot_attrs "$f"; blabel=$(label_of "$f")
  else
    BMODE=600; BOWNER=0:0; blabel=
  fi
  chmod "$BMODE" "$tmp" 2>/dev/null
  chown "$BOWNER" "$tmp" 2>/dev/null
  [ -n "$blabel" ] && chcon "$blabel" "$tmp" 2>/dev/null
  if ! mv -f "$tmp" "$f"; then
    rm -f "$tmp"; log "error autostart: cannot write $BOOTF"; return 1
  fi
  boot_verify "$1"
}

# Our line is there once (on) or gone (off), and every other line is what it was.
boot_verify() {
  cat "$f" > "$W/boot.after" 2>/dev/null
  grep -vF "$WATCH" "$orig" > "$W/boot.o1"
  grep -vF "$WATCH" "$W/boot.after" > "$W/boot.o2"
  ok=1
  cmp -s "$W/boot.o1" "$W/boot.o2" || { ok=0; log "error autostart: other lines in $BOOTF changed during the edit"; }
  n=$(grep -cF "$WATCH" "$W/boot.after")
  if [ "$1" = on ]; then
    [ "$n" = 1 ] && grep -qxF "$BOOT_LINE" "$W/boot.after" || { ok=0; log "error autostart: line missing from $BOOTF after writing"; }
  else
    [ "$n" = 0 ] || { ok=0; log "error autostart: line still in $BOOTF after removing"; }
  fi
  [ $ok = 1 ]
}

# AUTOSTART=on|off in the config wins; empty follows the last "autostart" command.
autostart_wanted() {
  case $AUTOSTART in
    on) return 0 ;;
    off) return 1 ;;
  esac
  [ -e "$WANTF" ]
}

# Puts the boot line back if autostart is wanted and someone removed it.
heal_boot() {
  autostart_wanted || return 0
  [ "$(autostart_state)" = on ] && return 0
  boot_edit on && log "autostart line was missing from $BOOTF, added again"
}

# Takes the snapshot lock, waiting up to LOCK_WAIT seconds for a running snapshot or
# restore to finish.
wait_lock_snap() {
  lock_snap && return 0
  log "$1: waiting for a snapshot or restore to finish"
  n=0
  while [ $n -lt $((LOCK_WAIT * 2)) ]; do
    sleep 0.5
    lock_snap && return 0
    n=$((n + 1))
  done
  return 1
}

# Ends the running watcher: TERM, then KILL after STOP_WAIT seconds. Clears its lock.
stop_watcher() {
  pid=$(cat "$WLOCK/pid" 2>/dev/null)
  if watcher_alive "$pid"; then
    kill -TERM "$pid" 2>/dev/null
    n=0
    while watcher_alive "$pid"; do
      n=$((n + 1))
      if [ $n -gt $((STOP_WAIT * 5)) ]; then
        kill -KILL "$pid" 2>/dev/null; log "stop: watcher pid $pid killed"; break
      fi
      sleep 0.2
    done
    log "stop: watcher pid $pid ended"
    rm -rf "$R$RUN/watch.work.$pid"
  else
    log "stop: not running"
  fi
  rm -rf "$WLOCK" "$WPIDF" "$R$RUN/watch.state"
}

# ---- commands ----
# start: emulators a SaveScript update brings are added to the user's savescript.conf.
# The example names them on "# new emulators in <version>: <ids>" lines (one per
# version, so an upgrade over several versions gets them all). An id is added unless the
# conf already knew it: an EMU_<id> line (even commented out), a "# savescript added:"
# record, or the conf's own copy of a "# new emulators" line (a conf copied from that
# example, whose user deleted the emulator). So no emulator the user removed, before or
# after this, comes back. Their EMU_ and EXCLUDE_ lines go at the end, under a comment and
# the record, and their ids at the end of ENABLED unless ENABLED is empty (all). Ids on a
# "# new emulators off in <version>: <ids>" line are added the same way (and known the same
# way) but left out of ENABLED, so they stay off until the user turns them on; with an
# empty ENABLED (all) they are on anyway. Every other line stays byte for byte. Written to
# a copy of the file (same owner and mode), then renamed over it. No savescript.conf:
# nothing to do.
conf_add_new() {
  [ -f "$CONF" ] && [ -r "$CONF_EXAMPLE" ] || return 0
  # cnew.ex: "<id> on" or "<id> off", in the example's order, each id once.
  sed -n 's/^# new emulators in [^:]*:\(.*\)$/on \1/p; s/^# new emulators off in [^:]*:\(.*\)$/off \1/p' \
    "$CONF_EXAMPLE" | tr -d '\r' | awk '{ for (i = 2; i <= NF; i++) if (!s[$i]++) print $i, $1 }' > "$W/cnew.ex"
  sed -n 's/^# savescript added:\(.*\)$/\1/p; s/^# new emulators \(off \)\{0,1\}in [^:]*:\(.*\)$/\2/p' "$CONF" |
    tr -d '\r' | tr ' ' '\n' > "$W/cnew.had"
  sed -n "s/^[ $TAB]*#\{0,1\}[ $TAB]*EMU_\([A-Za-z0-9._-]*\)[ $TAB]*=.*/\1/p" "$CONF" >> "$W/cnew.had"
  add=; on=; off=
  while read -r ci cf; do
    valid_id "$ci" && ! grep -qxF -- "$ci" "$W/cnew.had" &&
      grep -q "^[ $TAB]*EMU_$ci[ $TAB]*=" "$CONF_EXAMPLE" || continue
    add="${add:+$add }$ci"
    if [ "$cf" = off ]; then off="${off:+$off }$ci"; else on="${on:+$on }$ci"; fi
  done < "$W/cnew.ex"
  [ -n "$add" ] || return 0
  if grep -q "$(printf '\r')\$" "$CONF"; then cr=$(printf '\r'); else cr=; fi
  # The ENABLED line the script reads (the last one) gets the new ids at its end.
  awk -v add="$on" '
    FNR == NR { if ($0 ~ /^[ \t]*ENABLED[ \t]*=/) last = FNR; next }
    FNR == last {
      line = $0; e = ""; if (sub(/\r$/, "", line)) e = "\r"
      t = line; sub(/^[ \t]*ENABLED[ \t]*=[ \t]*/, "", t); pre = substr(line, 1, length(line) - length(t))
      q = substr(t, 1, 1); rest = ""
      if (q == "\"" || q == "\047") {
        v = substr(t, 2); i = index(v, q); if (i) { rest = substr(v, i + 1); v = substr(v, 1, i - 1) } else q = ""
      } else {
        q = ""; v = t
        if (v ~ /^#/) { rest = v; v = "" } else if (match(v, /[ \t]+#/)) { rest = substr(v, RSTART); v = substr(v, 1, RSTART - 1) }
        while (v ~ /[ \t]$/) { rest = substr(v, length(v)) rest; v = substr(v, 1, length(v) - 1) }
      }
      if (v != "" && add != "") {
        split(v, have, /[, ]+/); for (k in have) got[have[k]] = 1
        m = split(add, a, " "); for (k = 1; k <= m; k++) if (!(a[k] in got)) v = v "," a[k]
        $0 = pre q v q rest e
      }
    }
    { print }' "$CONF" "$CONF" > "$W/cnew.conf"
  # The file may not end with a newline: end its last line first.
  [ -s "$CONF" ] && [ -n "$(tail -c 1 "$CONF")" ] && printf '%s\n' "$cr" >> "$W/cnew.conf"
  {
    printf '%s\n' "$cr"
    if [ -n "$on" ]; then
      printf '%s\n' "# Added by SaveScript $VERSION start: emulators an update brought, turned on but$cr"
      printf '%s\n' "# backing up nothing until you choose their games. Delete an EMU_ line to drop one;$cr"
    else
      printf '%s\n' "# Added by SaveScript $VERSION start: emulators an update brought, turned off (not$cr"
      printf '%s\n' "# in ENABLED) until you turn them on. Delete an EMU_ line to drop one;$cr"
    fi
    printf '%s\n' "# the next line keeps it from being added again.$cr"
    printf '%s\n' "# savescript added: $add$cr"
    [ -n "$on" ] && [ -n "$off" ] && printf '%s\n' "# Turned off (not in ENABLED) until you turn them on: $off$cr"
    for ci in $add; do
      for ck in EMU EXCLUDE; do
        [ $ck = EXCLUDE ] && grep -q "^[ $TAB]*EXCLUDE_$ci[ $TAB]*=" "$CONF" && continue
        grep "^[ $TAB]*${ck}_$ci[ $TAB]*=" "$CONF_EXAMPLE" | tail -n 1 | tr -d '\r' | sed "s/\$/$cr/"
      done
    done
  } >> "$W/cnew.conf"
  ctmp=$CONF.new.$$
  if cp -p "$CONF" "$ctmp" 2>/dev/null && cat "$W/cnew.conf" > "$ctmp" && mv -f "$ctmp" "$CONF"; then
    log "config: added $add${off:+ (off: $off)}"
    pick_conf; load_conf
  else
    rm -f "$ctmp"
    log "error config: cannot add $add to $CONF"
  fi
  return 0
}

# A running watcher (any version, from any folder) is stopped first and replaced by this
# folder's. That waits for a snapshot or restore in progress, and gives up with 3 rather
# than stop the watcher during one.
cmd_start() {
  conf_add_new
  old=$(watch_pid)
  if [ -n "$old" ]; then
    if ! wait_lock_snap start; then
      heal_boot
      log "start: a snapshot or restore is still in progress, watcher pid $old left running"
      say "start: a snapshot or restore is in progress, try again"
      return 3
    fi
    log "start: replacing watcher pid $old"
    stop_watcher
  fi
  WHY=
  if ! install_run; then unlock_snap; log "error start: $WHY"; say "start failed: $WHY"; return 1; fi
  unlock_snap
  heal_boot
  if command -v setsid > /dev/null 2>&1; then
    setsid "$SH" "$R$WATCH" < /dev/null > /dev/null 2>&1 &
  else
    "$SH" "$R$WATCH" < /dev/null > /dev/null 2>&1 &
  fi
  n=0
  while [ $n -lt 50 ]; do
    pid=$(watch_pid)
    [ -n "$pid" ] && break
    n=$((n + 1)); sleep 0.2
  done
  if [ -z "$pid" ]; then log "error start: the watcher did not come up"; say "start failed: the watcher did not come up"; return 1; fi
  say "running (pid $pid)"
}

cmd_stop() {
  stop_watcher
  say "stopped"
}

cmd_autostart() {
  case $1 in
    on|off) ;;
    *) say "autostart failed: use autostart on or autostart off"; return 2 ;;
  esac
  WHY=
  if [ "$1" = on ] && ! install_run; then log "error autostart: $WHY"; say "autostart failed: $WHY"; return 1; fi
  if [ "$1" = on ]; then : > "$WANTF"; else rm -f "$WANTF"; fi
  if ! boot_edit "$1"; then say "autostart $1 failed, see the log"; return 1; fi
  log "autostart $1"
  say "autostart $1"
}

# Never touches DEST.
cmd_uninstall() {
  if ! lock_snap; then say "uninstall: a snapshot or restore is in progress, try again"; return 3; fi
  cmd_stop
  rm -f "$WANTF"
  boot_edit off || { unlock_snap; say "uninstall failed: could not remove the line in $BOOTF"; return 1; }
  log "uninstall: removing $RUN, backups in $DEST kept"
  rm -rf "$R$RUN"
  say "uninstalled: removed $RUN and the boot line. Backups in $DEST are kept"
}
