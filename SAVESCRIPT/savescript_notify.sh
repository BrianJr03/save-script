# savescript_notify.sh: save sync messages, shown by ThorSM as toasts (#113, #123). Sourced
# by savescript_ctl.sh (and so by the watcher); uses its log, HERE and SYNC_NOTIFY. POSIX
# sh (dash, mksh, toybox).
#
# Android refuses "cmd notification post" from root (it posts as package "root"), so each
# message is a broadcast to ThorSM, which shows it as a toast (contract with ThorSM #205):
#   am broadcast -a jr.brian.thorsm.action.SCRIPT_TOAST -p <pkg> -f 0x20 --es text "<text>"
# for each of SS_TOAST_PKGS that is installed (0x20: also to a ThorSM not started since
# boot). One line of text per message. Nothing here ever fails its caller: each function
# returns 0. The first failed broadcast of a run is logged once as "warn notify <why>";
# later ones are quiet. SYNC_NOTIFY=0 in the config turns every message off.

SS_TOAST_ACTION=jr.brian.thorsm.action.SCRIPT_TOAST
SS_TOAST_PKGS="jr.brian.thorsm jr.brian.thorsm.debug"
NOTIFY_WARNED=0
SS_TOAST_TO=

notify_warn() {
  [ "$NOTIFY_WARNED" = 1 ] && return 0
  NOTIFY_WARNED=1
  command -v log > /dev/null 2>&1 && log "warn notify $1"
  return 0
}

# The installed ThorSM packages -> SS_TOAST_TO, looked up once per run ("-" for none).
ss_toast_to() {
  [ -n "$SS_TOAST_TO" ] && return 0
  SS_TOAST_TO=
  for tp in $SS_TOAST_PKGS; do
    case $(pm path "$tp" 2>/dev/null < /dev/null) in
      *package:*) SS_TOAST_TO="${SS_TOAST_TO:+$SS_TOAST_TO }$tp" ;;
    esac
  done
  SS_TOAST_TO=${SS_TOAST_TO:--}
}

# $1 text: one toast in each installed ThorSM. Line breaks become spaces; the text is only
# ever passed as one argument, never evaluated.
ss_toast() {
  [ "${SYNC_NOTIFY:-1}" = 0 ] && return 0
  tt=$(printf '%s' "$1" | tr '\r\n\t' '   ' 2>/dev/null) || tt=$1
  [ -n "$tt" ] || { notify_warn "no text"; return 0; }
  command -v am > /dev/null 2>&1 || { notify_warn "no am"; return 0; }
  ss_toast_to
  [ "$SS_TOAST_TO" = - ] && return 0
  for tp in $SS_TOAST_TO; do
    tout=$(am broadcast -a "$SS_TOAST_ACTION" -p "$tp" -f 0x20 --es text "$tt" 2>&1 < /dev/null)
    trc=$?
    [ $trc = 0 ] || notify_warn "$tp rc=$trc $(printf '%s' "$tout" | head -n 1)"
  done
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

# The sync messages (contract #112): $1 start|pending|done|conflict|shrink|error, $2 group
# id, $3 source emu, $4 target emu, $5 game key.
sync_notify() {
  sg=$(sync_game_name "$3" "$5")
  [ "$sg" = "$5" ] && sg=$(sync_game_name "$4" "$5")
  sa=$(sync_app_name "$4")
  case $1 in
    start) ss_toast "Syncing $sg. Wait before opening $sa" ;;
    pending) ss_toast "$sg. Close $sa to get your latest save" ;;
    done) ss_toast "$sg is ready in $sa" ;;
    conflict) ss_toast "$sg has different progress in both apps. Choose in ThorSM." ;;
    shrink) ss_toast "$sg in $(sync_app_name "$3") looks smaller than in $sa, so nothing was copied. Choose in ThorSM." ;;
    error) ss_toast "$sg didn't sync. Open ThorSM to try again." ;;
  esac
  return 0
}
