# savescript_notify.sh: Android notifications for save sync (#113). Sourced by
# savescript_ctl.sh (and so by the watcher); uses its log, HERE and SYNC_NOTIFY. POSIX sh
# (dash, mksh, toybox).
#
# Posts with "cmd notification post", which only root and shell may call. As root the
# notification belongs to the "root" package (shown as Android System), in the "Shell
# command" channel; every post has id 2020, so a post with the same tag replaces the last
# one. Nothing here ever fails its caller: each function returns 0. The first failed post
# of a run is logged once as "warn notify <tag> <why>"; later ones are quiet.
# SYNC_NOTIFY=0 in the config turns every post off.

NOTIFY_WARNED=0

notify_warn() {
  [ "$NOTIFY_WARNED" = 1 ] && return 0
  NOTIFY_WARNED=1
  command -v log > /dev/null 2>&1 && log "warn notify $1"
  return 0
}

# $1 tag ([A-Za-z0-9._-]), $2 title (empty = none), $3 text.
ss_notify() {
  [ "${SYNC_NOTIFY:-1}" = 0 ] && return 0
  case $1 in ''|*[!A-Za-z0-9._-]*) notify_warn "${1:--} bad tag"; return 0 ;; esac
  [ -n "$3" ] || { notify_warn "$1 no text"; return 0; }
  command -v cmd > /dev/null 2>&1 || { notify_warn "$1 no cmd"; return 0; }
  if [ -n "$2" ]; then
    nout=$(cmd notification post -S bigtext -t "$2" -- "$1" "$3" 2>&1 < /dev/null)
  else
    nout=$(cmd notification post -S bigtext -- "$1" "$3" 2>&1 < /dev/null)
  fi
  nrc=$?
  [ $nrc = 0 ] || notify_warn "$1 rc=$nrc $(printf '%s' "$nout" | head -n 1)"
  return 0
}

# cmd notification has no cancel, so a tag's last post can only be replaced: this posts
# nothing and is here so callers can say what they mean once a way exists.
ss_notify_cancel() {
  return 0
}

# $1 emu, $2 game key -> the game's name from savescript_games.txt (the GAME line's name
# column), else the key.
sync_game_name() {
  gn=$(awk -F '\t' -v e="$1" -v k="$2" '$1 == "GAME" && $2 == e && $3 == k && $8 != "" && $8 != "-" { print $8; exit }' \
    "$HERE/savescript_games.txt" 2>/dev/null | tr -d '\r')
  printf '%s\n' "${gn:-$2}"
}

# $1 emu -> the app's name, else the id.
sync_app_name() {
  case $1 in
    bananative) echo "Banana Native" ;;
    asterwake) echo "Asterwake" ;;
    *) printf '%s\n' "$1" ;;
  esac
}

# The sync notifications (contract #112), one per group, tag savescript_sync_<id>:
# $1 start|pending|done|conflict|shrink|error, $2 group id, $3 source emu, $4 target emu, $5 game key.
sync_notify() {
  sg=$(sync_game_name "$3" "$5")
  [ "$sg" = "$5" ] && sg=$(sync_game_name "$4" "$5")
  sa=$(sync_app_name "$4")
  case $1 in
    start) ss_notify "savescript_sync_$2" "Syncing $sg" "Wait before opening $sa" ;;
    pending) ss_notify "savescript_sync_$2" "$sg" "Close $sa to get your latest save" ;;
    done) ss_notify "savescript_sync_$2" "" "$sg is ready in $sa" ;;
    conflict) ss_notify "savescript_sync_$2" "" "$sg has different progress in both apps. Choose in ThorSM." ;;
    shrink) ss_notify "savescript_sync_$2" "" "$sg in $(sync_app_name "$3") looks smaller than in $sa, so nothing was copied. Choose in ThorSM." ;;
    error) ss_notify "savescript_sync_$2" "" "$sg didn't sync. Open ThorSM to try again." ;;
  esac
  return 0
}
