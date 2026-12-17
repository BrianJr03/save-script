# savescript_sync.sh - save sync between the Switch 2 ports (Banana Native and
# Asterwake), #112. savescript_ctl.sh sources it for "sync"; savescript_watch.sh sources
# the run folder's copy for its hooks. It uses the ctl's helpers (conf_get, emu_spec,
# enabled_emus, latest_id, snap_emu, lock_snap, not_installed, log, say, ...) and the
# restore_title and title_hash of savescript_title.sh (#111), which the ctl sources
# first. POSIX sh (mksh, dash).
#
# Config (savescript.conf): SYNC (default 1, 0 = no sync at all), SYNC_KEEP_DAYS (for
# -presync snapshots, prune_emu) and one line per group, written by ThorSM:
#   SYNC_<id>="<emu>=<key>|<emu>=<key>"     id: [a-z0-9]{1,16}, key: the game key
# A group is exactly 2 different Switch 2 apps, both in ENABLED, the same key in both,
# and in each one's GAMES_<emu> (which must be set). A member is in one group only.
#
# Ledger, per group, never pruned: DEST/_sync/<id>.state, tab separated
#   MEMBER <emu> <key> <title_hash of its save after the last sync, or ->
#   LAST   <unix time> <src emu> <dst emu> <-presync snapshot id or ->
#   STATE  <ok|pending|conflict|error> <reason or -> [<target emu, for pending open>]
# Reasons: pending open|busy; conflict - (both changed), undo or shrink (A17: after the
# copy, the target's save would be under half its bytes); error <why>. The target field
# (A19) tells the watcher whose app to wait for; older ledgers lack it.
# Without a ledger (or one for other members) a group is not linked yet ("error
# never_synced" in the output): only "sync request" copies, from the member the user
# picked, and that starts the ledger. "sync request" with UNDO 1 instead of SRC puts the
# title back in LAST's target from LAST's -presync snapshot (sy_undo).
#
# Request file savescript_sync_request.txt, tab separated: GROUP <id>, then SRC <emu> or
# UNDO 1, and optionally FORCE 1: copy even when it looks like a shrink (A17; ThorSM
# sends it only after the user confirms its warning).
#
# sync <id> close [retry] (the watcher, after a close snapshot, and "retry" while a group
# is pending): the member whose live save differs from the ledger is the source. Both
# changed is a conflict: nothing is copied. Only the target can make it pending (A19): it
# is open (sy_open: at OPEN_ADJ or less, as the watcher counts an app open) or restoring.
# The source never does: the copy comes from its latest (close) snapshot. Each close call
# that stays pending logs a line, a retry only when the state changes. Else: a -presync
# snapshot of the target, then restore_title from the source's latest snapshot. A copy
# that would shrink the target's save (sy_shrinks) is held as "conflict shrink" instead.
#
# Output (sync request, sync status): savescript_sync.txt, tab separated
#   SYNC   <unix time> <version> <plan|done|failed|status>
#   GROUP  <id> <ok|pending|conflict|error|invalid> <reason or ->
#   MEMBER <id> <emu> <key> <installed 0|1> <live mtime or -> <live bytes or -> <changed 0|1>
#   LAST   <id> <unix time or -> <src emu or -> <dst emu or -> <presync id or ->

SY_NX2_PKGS="dev.bananative.android dev.asterwake.android"
SY_OUT=$HERE/savescript_sync.txt
SY_REQ=$HERE/savescript_sync_request.txt

# ---- groups ----

# The ids of the SYNC_<id> lines. Upper case keys (SYNC_KEEP_DAYS, SYNC_NOTIFY) are settings.
sy_ids() {
  [ -n "$CONFF" ] || return 0
  sed -n "s/^[ $TAB]*SYNC_\([a-z0-9][a-z0-9]*\)[ $TAB]*=.*/\1/p" "$CONFF" 2>/dev/null | LC_ALL=C sort -u
}

# $1 id -> SY_A SY_B (emus), SY_PA SY_PB (packages), SY_K (key). -> 1 with SY_WHY.
sy_check() {
  SY_WHY=; SY_A=; SY_B=; SY_PA=; SY_PB=; SY_K=
  [ ${#1} -le 16 ] || { SY_WHY=bad-id; return 1; }
  sy_v=$(conf_get "SYNC_$1")
  case $sy_v in *"|"*"|"*|*"$TAB"*) SY_WHY=bad-members; return 1 ;; *"|"*) ;; *) SY_WHY=bad-members; return 1 ;; esac
  sy_m1=${sy_v%%"|"*}; sy_m2=${sy_v#*"|"}
  for sy_m in "$sy_m1" "$sy_m2"; do
    case $sy_m in ?*=?*) ;; *) SY_WHY=bad-members; return 1 ;; esac
    sy_e=${sy_m%%=*}; sy_k=${sy_m#*=}
    valid_id "$sy_e" || { SY_WHY=bad-members; return 1; }
    case $sy_k in *[!0-9A-Fa-f]*) SY_WHY=bad-key:$sy_e; return 1 ;; esac
    [ ${#sy_k} = 16 ] || { SY_WHY=bad-key:$sy_e; return 1; }
    if [ -z "$SY_A" ]; then SY_A=$sy_e; SY_K=$sy_k; else SY_B=$sy_e; fi
    [ "$sy_k" = "$SY_K" ] || { SY_WHY=key-mismatch; return 1; }
  done
  [ "$SY_A" != "$SY_B" ] || { SY_WHY=same-app; return 1; }
  enabled_emus > "$W/sy.en"
  for sy_e in "$SY_A" "$SY_B"; do
    emu_spec "$sy_e" || { SY_WHY=no-emu:$sy_e; return 1; }
    case " $SY_NX2_PKGS " in *" $PKG "*) ;; *) SY_WHY=not-switch2:$sy_e; return 1 ;; esac
    if [ "$sy_e" = "$SY_A" ]; then SY_PA=$PKG; else SY_PB=$PKG; fi
    grep -qxF -- "$sy_e" "$W/sy.en" || { SY_WHY=not-enabled:$sy_e; return 1; }
    sy_g=$(conf_get "GAMES_$sy_e")
    printf '%s\n' "$sy_g" | tr '|' '\n' | grep -qxF -- "$SY_K" || { SY_WHY=not-in-games:$sy_e; return 1; }
  done
  return 0
}

# Every group -> $1, one line each: "<id> valid <emu a> <emu b> <key>" or
# "<id> invalid <why>" (tab separated). A member already in an earlier group (by id)
# makes the later one invalid: two groups would copy the same save.
sy_scan() {
  : > "$1"; : > "$W/sy.used"
  for sy_id in $(sy_ids); do
    if ! sy_check "$sy_id"; then printf '%s\tinvalid\t%s\n' "$sy_id" "$SY_WHY" >> "$1"; continue; fi
    sy_o=$(awk -F '\t' -v a="$SY_A" -v b="$SY_B" -v k="$SY_K" '($1 == a || $1 == b) && $2 == k { print $3; exit }' "$W/sy.used")
    if [ -n "$sy_o" ]; then printf '%s\tinvalid\toverlap:%s\n' "$sy_id" "$sy_o" >> "$1"; continue; fi
    printf '%s\t%s\t%s\n%s\t%s\t%s\n' "$SY_A" "$SY_K" "$sy_id" "$SY_B" "$SY_K" "$sy_id" >> "$W/sy.used"
    printf '%s\tvalid\t%s\t%s\t%s\n' "$sy_id" "$SY_A" "$SY_B" "$SY_K" >> "$1"
  done
}

# $1 id, $2 scan file -> SY_A SY_B SY_K SY_PA SY_PB. -> 0 valid, 1 invalid (SY_WHY), 2 no such group.
sy_load() {
  sy_line=$(awk -F '\t' -v i="$1" '$1 == i { print; exit }' "$2")
  [ -n "$sy_line" ] || { SY_WHY=no-group; return 2; }
  IFS="$TAB" read -r _ sy_ok SY_A SY_B SY_K <<EOF
$sy_line
EOF
  if [ "$sy_ok" != valid ]; then SY_WHY=$SY_A; SY_A=; SY_B=; SY_K=; return 1; fi
  emu_spec "$SY_A"; SY_PA=$PKG
  emu_spec "$SY_B"; SY_PB=$PKG
  return 0
}

# ---- ledger ----

# $1 id -> SY_LED, SY_HA SY_HB (ledger hashes of SY_A SY_B), SY_LT SY_LS SY_LD SY_LP (LAST),
# SY_ST SY_SR SY_SW (STATE, SY_SW the target it waits for or empty). -> 1 when there is no
# ledger for these members (not linked).
sy_ledger_read() {
  SY_LED=$R$DEST/_sync/$1.state
  SY_HA=; SY_HB=; SY_LT=-; SY_LS=-; SY_LD=-; SY_LP=-; SY_ST=; SY_SR=-; SY_SW=
  [ -f "$SY_LED" ] || return 1
  tr -d '\r' < "$SY_LED" > "$W/sy.led" 2>/dev/null || return 1
  while IFS="$TAB" read -r f1 f2 f3 f4 f5; do
    case $f1 in
      MEMBER)
        case $f4 in -) ;; ''|*[!0-9A-Za-z]*) f4=unreadable ;; esac
        [ "$f3" = "$SY_K" ] || continue
        if [ "$f2" = "$SY_A" ]; then SY_HA=$f4; elif [ "$f2" = "$SY_B" ]; then SY_HB=$f4; fi ;;
      LAST)
        case $f2 in ''|*[!0-9]*) continue ;; esac
        valid_id "$f3" && valid_id "$f4" || continue
        SY_LT=$f2; SY_LS=$f3; SY_LD=$f4; SY_LP=${f5:--}
        valid_id "$SY_LP" || SY_LP=- ;;
      STATE) SY_ST=$f2; SY_SR=${f3:--}; SY_SW=$f4 ;;
    esac
  done < "$W/sy.led"
  [ -n "$SY_HA" ] && [ -n "$SY_HB" ] || return 1
  case $SY_ST in ok|pending|conflict|error) ;; *) SY_ST=ok; SY_SR=- ;; esac
  case $SY_SW in "$SY_A"|"$SY_B") ;; *) SY_SW= ;; esac
  return 0
}

# $1 state, $2 reason, $3 the target a pending open waits for: writes SY_LED from SY_HA
# SY_HB SY_L* (a temp file, then a rename).
sy_ledger_write() {
  mkdir -p "${SY_LED%/*}" 2>/dev/null
  {
    printf 'MEMBER\t%s\t%s\t%s\n' "$SY_A" "$SY_K" "${SY_HA:--}"
    printf 'MEMBER\t%s\t%s\t%s\n' "$SY_B" "$SY_K" "${SY_HB:--}"
    printf 'LAST\t%s\t%s\t%s\t%s\n' "$SY_LT" "$SY_LS" "$SY_LD" "$SY_LP"
    printf 'STATE\t%s\t%s%s\n' "$1" "${2:--}" "${3:+$TAB$3}"
  } > "$SY_LED.tmp" 2>/dev/null && mv -f "$SY_LED.tmp" "$SY_LED" 2>/dev/null
  rc_=$?
  [ $rc_ = 0 ] || { rm -f "$SY_LED.tmp" 2>/dev/null; log "error sync ${SY_LED##*/} cannot write the ledger"; }
  SY_ST=$1; SY_SR=${2:--}; SY_SW=$3
  return $rc_
}

# $1 state, $2 reason: only the STATE line of SY_LED, as the file is now (A13: without
# the lock, the hashes may have changed since they were read).
sy_ledger_state() {
  [ -f "$SY_LED" ] || return 1
  awk -v s="$1" -v r="${2:--}" '$1 == "STATE" { next } { print } END { print "STATE\t" s "\t" r }' "$SY_LED" > "$SY_LED.tmp" 2>/dev/null &&
    mv -f "$SY_LED.tmp" "$SY_LED" 2>/dev/null || { rm -f "$SY_LED.tmp" 2>/dev/null; return 1; }
  SY_ST=$1; SY_SR=${2:--}; SY_SW=
}

# $1 why: STATE error (hashes kept), logged once per reason, error posted after a start
# or pending.
sy_error() {
  SY_WHY=$1
  [ "$SY_ST $SY_SR" = "error $1" ] || log "error sync $SY_ID $1"
  sy_ledger_write error "$1"
  sy_note_error
  return 1
}

# True when EXCLUDE_<emu> can leave files of SY_K out (A15: its hash could never match).
sy_excluded() {
  conf_get "EXCLUDE_$1" | tr ',' '\n' | sed "s/^[ $TAB]*//; s/[ $TAB]*$//; s|^/*||" > "$W/sy.excl"
  while IFS= read -r sy_g; do
    case $sy_g in "$SY_K"|"$SY_K"/*|"${SY_K}_device"|"${SY_K}_device"/*|'*'*|'?'*|'['*) return 0 ;; esac
  done < "$W/sy.excl"
  return 1
}

# TITLE_PRECHECK for restore_title, right before it writes (A14): the target is still
# closed and its save is still the one measured (SY_DST_H, * = any). In a subshell with
# its own W: restore_title's work files stay as they are. -> SY_PRE 0 ok, 3 open, 4 changed.
sy_precheck() {
  (
    W=$W/precheck; rm -rf "$W"; mkdir -p "$W" || exit 1; : > "$W/excl"; TMPDIR=$W
    sy_open "$SY_DST" && exit 3
    [ "$SY_DST_H" = '*' ] || [ "$(sy_hash "$SY_DST" live)" = "$SY_DST_H" ] || exit 4
    exit 0
  )
  SY_PRE=$?
  rm -rf "$W/precheck"
  return $SY_PRE
}

# ---- apps ----

# True while a restore (or a sync into it, not ours) holds emu $1's marker.
sy_restoring() {
  sy_mk=$R$RUN/restoring.$1
  [ -e "$sy_mk" ] || return 1
  sy_rp=$(cat "$sy_mk" 2>/dev/null)
  [ "$sy_rp" = $$ ] && return 1
  case $sy_rp in ''|*[!0-9]*) return 0 ;; esac
  [ -d "$R$PROC/$sy_rp" ]
}

# True when emu $1's app is open (a process of it, or a <package>:<name> one, at OPEN_ADJ
# or less: app_state 2 in the watcher) or being restored. One that just left the screen,
# or sits cached in the background, is not (A19). -> SY_OPEN = open|restoring.
sy_open() {
  SY_OPEN=
  if sy_restoring "$1"; then SY_OPEN=restoring; return 0; fi
  emu_spec "$1" || return 1
  for sy_p in $(pidof "$PKG" 2>/dev/null) $(ps -A -o PID,NAME 2>/dev/null | awk -v n="$PKG:" 'index($2, n) == 1 { print $1 }'); do
    sy_adj=$(cat "$R$PROC/$sy_p/oom_score_adj" 2>/dev/null)
    case $sy_adj in ''|-|*[!0-9-]*) continue ;; esac
    [ "$sy_adj" -le "$OPEN_ADJ" ] && { SY_OPEN=open; return 0; }
  done
  return 1
}

# ---- notifications (sync_notify in savescript_notify.sh, #113; none without it) ----

# $1 start|pending|done|conflict|shrink|error, for SY_ID SY_SRC SY_DST SY_K. SY_NOTED: a start
# or pending was posted, so a failure after it posts error.
sy_note() {
  case $1 in start|pending) SY_NOTED=1 ;; esac
  command -v sync_notify > /dev/null 2>&1 && sync_notify "$1" "$SY_ID" "$SY_SRC" "$SY_DST" "$SY_K" > /dev/null 2>&1
  return 0
}

sy_note_error() { [ "$SY_NOTED" = 1 ] && sy_note error; return 0; }

# ---- the copy ----

# title_hash: "-" for no save, "?" when it could not be read.
sy_hash() {
  sy_h=$(title_hash "$1" "$2" "$SY_K" 2>/dev/null) || sy_h='?'
  sy_h=$(printf '%s\n' "$sy_h" | tr -d '\r' | head -n 1)
  case $sy_h in ''|*[!0-9A-Za-z-]*) sy_h='?' ;; esac
  printf '%s\n' "$sy_h"
}

# $1 emu, $2 snapshot id|live -> $3: "<bytes or ->\t<path below the save folder>" for each
# file of SY_K's save (title_hash's lines: <tid>/ and <tid>_device/, never the .work copies).
sy_files() {
  sy_sh=$(title_hash "$1" "$2" "$SY_K" 2>/dev/null) || return 1
  if [ "$sy_sh" = - ]; then : > "$3"; return 0; fi
  awk -F '\t' '{ print ($1 ~ /^[0-9]+$/ ? $1 : "-") "\t" $3 }' "$W/thn" > "$3"
}

# A17: true when copying snapshot $1 of SY_SRC (keep-folders, #118) would leave SY_DST's
# live save under half its bytes now. What stays of the target: its files in a folder
# (<tid>, <tid>_device) the snapshot lacks, or in a top-level folder of one that the
# snapshot lacks. Skipped without sizes. -> 0 shrink, 1 not, 2 unreadable.
sy_shrinks() {
  sy_files "$SY_SRC" "$1" "$W/sy.ss" && sy_files "$SY_DST" live "$W/sy.sd" || return 2
  awk -F '\t' '
    { n = split($2, p, "/") }
    $1 == "-" { u = 1 }
    FILENAME == ARGV[1] { r[p[1]] = 1; t[p[1] "/" p[2]] = 1; sb += $1; next }
    { db += $1; if (!(p[1] in r) || (n >= 3 && !((p[1] "/" p[2]) in t))) kb += $1 }
    END { exit !(!u && (sb + kb) * 2 < db) }' "$W/sy.ss" "$W/sy.sd"
}

# Copies SY_K from SY_SRC's latest snapshot into SY_DST, with the snapshot lock held and
# the target closed (the source may run: A19). $1 is the reason for a fresh source snapshot
# (close|manual).
# -> 0 done (ledger ok), 1 failed (SY_WHY), 4 target opened, 5 target changed meanwhile,
# 6 held as a shrink (A17, not with SY_FORCE=1; a target without a save never is).
sy_copy() {
  emu_spec "$SY_DST" && ! not_installed "$PKG" || { SY_WHY=not-installed:$SY_DST; return 1; }
  if sy_excluded "$SY_SRC" || sy_excluded "$SY_DST"; then SY_WHY="excluded files"; return 1; fi
  SY_DST_H=$(sy_hash "$SY_DST" live)
  [ "$SY_DST_H" != '?' ] || { SY_WHY=unreadable:$SY_DST; return 1; }
  # The source's latest snapshot must hold its live save: a fresh one when it doesn't.
  sy_live=$(sy_hash "$SY_SRC" live)
  case $sy_live in -) SY_WHY=no-save:$SY_SRC; return 1 ;; '?') SY_WHY=unreadable:$SY_SRC; return 1 ;; esac
  sy_sid=$(latest_id "$SY_SRC")
  if [ -z "$sy_sid" ] || [ "$(sy_hash "$SY_SRC" "$sy_sid")" != "$sy_live" ]; then
    snap_emu "$SY_SRC" "$1"
    case $RESULT in backup|skip) ;; *) SY_WHY=snapshot-failed:$SY_SRC; return 1 ;; esac
    rm -f "$W/key"
    sy_sid=$(latest_id "$SY_SRC")
    [ -n "$sy_sid" ] && [ "$(sy_hash "$SY_SRC" "$sy_sid")" = "$sy_live" ] || { SY_WHY=no-snapshot:$SY_SRC; return 1; }
  fi
  if [ "$SY_FORCE" != 1 ] && [ "$SY_DST_H" != - ]; then
    sy_shrinks "$sy_sid"
    case $? in 0) return 6 ;; 1) ;; *) SY_WHY=unreadable:$SY_DST; return 1 ;; esac
  fi
  sy_note start
  MARKER=$R$RUN/restoring.$SY_DST
  echo $$ > "$MARKER"
  SNAP_FORCE=1; SNAP_SUFFIX=-presync
  snap_emu "$SY_DST" presync
  rm -f "$W/key"
  case $RESULT in
    backup) sy_pre=$SNAP_ID ;;
    missing) sy_pre=- ;;
    *) rm -f "$MARKER"; MARKER=; SY_WHY=presync-failed; return 1 ;;
  esac
  # The snapshot took a while: the user may have opened the target meanwhile.
  if sy_open "$SY_DST"; then rm -f "$MARKER"; MARKER=; return 4; fi
  TITLE_FILES=; TITLE_WHY=; SY_PRE=0
  TITLE_PRECHECK=sy_precheck; TITLE_MODE=keep-folders
  restore_title "$SY_SRC" "$sy_sid" "$SY_DST" "$SY_K"
  sy_rc=$?
  TITLE_PRECHECK=; TITLE_MODE=
  rm -f "$MARKER"; MARKER=
  case $sy_rc:$SY_PRE in
    0:*) ;;
    *:3) return 4 ;;
    *:4) return 5 ;;
    1:*) SY_WHY="copy-refused pre=$sy_pre${TITLE_WHY:+ ($TITLE_WHY)}"; return 1 ;;
    *) SY_WHY="copy-failed pre=$sy_pre${TITLE_WHY:+ ($TITLE_WHY)}"; return 1 ;;
  esac
  sy_files=${TITLE_FILES:-0}
  # A12: a hash that can't be read is never stored; the old ones stay.
  sy_dh=$(sy_hash "$SY_DST" live)
  [ "$sy_dh" != '?' ] || { SY_WHY="unreadable:$SY_DST pre=$sy_pre"; return 1; }
  if [ "$SY_SRC" = "$SY_A" ]; then SY_HA=$sy_live; SY_HB=$sy_dh; else SY_HB=$sy_live; SY_HA=$sy_dh; fi
  SY_LT=$(date +%s); SY_LS=$SY_SRC; SY_LD=$SY_DST; SY_LP=$sy_pre
  sy_ledger_write ok - || { SY_WHY="ledger-write pre=$sy_pre"; return 1; }
  log "sync $SY_ID $SY_K $SY_SRC -> $SY_DST pre=$sy_pre files=$sy_files kept=${TITLE_KEPT:-0}"
  sy_note done
  prune_emu "$SY_DST" quiet
  return 0
}

# ---- sync <id> close ----

# -> 0 nothing to do, done, pending (open) or conflict; 1 failed; 3 busy.
sync_close() {
  SY_ID=$1
  [ "$SYNC" = 1 ] || return 0
  sy_scan "$W/sy.groups"
  sy_load "$SY_ID" "$W/sy.groups"
  case $? in 0) ;; 1) log "error sync $SY_ID $SY_WHY"; return 1 ;; *) return 0 ;; esac
  [ -f "$R$DEST/_sync/$SY_ID.state" ] || return 0
  if ! lock_snap; then
    # Busy: only the STATE line changes (A13), a conflict stays a conflict.
    sy_ledger_read "$SY_ID" || return 3
    [ "$SY_ST" = conflict ] || [ "$SY_ST $SY_SR" = "pending busy" ] || sy_ledger_state pending busy
    return 3
  fi
  if ! sy_ledger_read "$SY_ID"; then unlock_snap; return 0; fi
  [ "$SY_ST $SY_SR" = "pending open" ] && SY_NOTED=1
  sy_close_locked
  sy_crc=$?
  unlock_snap
  return $sy_crc
}

sy_close_locked() {
  # A10: a conflict (or an undo) holds until a request with SRC settles it.
  [ "$SY_ST" = conflict ] && return 0
  sy_la=$(sy_hash "$SY_A" live); sy_lb=$(sy_hash "$SY_B" live)
  if [ "$sy_la" = '?' ] || [ "$sy_lb" = '?' ]; then sy_error unreadable; return 1; fi
  sy_ca=0; [ "$sy_la" != "$SY_HA" ] && sy_ca=1
  sy_cb=0; [ "$sy_lb" != "$SY_HB" ] && sy_cb=1
  if [ $sy_ca = 0 ] && [ $sy_cb = 0 ]; then
    case $SY_ST in pending|error) sy_ledger_write ok - ;; esac
    return 0
  fi
  # A target whose ledger hash is "-" had no save at the last sync: not a conflict.
  if [ $sy_ca = 1 ] && [ $sy_cb = 1 ]; then
    if [ "$SY_HB" = - ]; then sy_cb=0; elif [ "$SY_HA" = - ]; then sy_ca=0; fi
  fi
  if [ $sy_ca = 1 ]; then SY_SRC=$SY_A; SY_DST=$SY_B; else SY_SRC=$SY_B; SY_DST=$SY_A; fi
  if [ $sy_ca = 1 ] && [ $sy_cb = 1 ]; then sy_conflict; return 0; fi
  # A19: only the target waits; the source's close snapshot is what gets copied.
  if sy_open "$SY_DST"; then sy_pending_open "$SY_DST"; return 0; fi
  sy_copy close
  case $? in
    0) return 0 ;;
    4) sy_pending_open "$SY_DST"; return 0 ;;
    5) sy_conflict; return 0 ;;
    6) sy_conflict shrink; return 0 ;;
  esac
  sy_error "$SY_WHY"
}

# $1 reason (- or shrink, which also picks the notification). $2 non-zero: the group is not linked yet (a first request), so
# no ledger is written.
sy_conflict() {
  [ "${2:-0}" = 0 ] && sy_ledger_write conflict "${1:--}"
  log "warn sync $SY_ID $SY_K ${1:-conflict}"
  sy_note "${1:-conflict}"
}

# Target $1 is open: pending (with $1 for the watcher's retry), posted once. Logged on
# each close call, and on a retry only when the state changes (A19).
sy_pending_open() {
  if [ "$SY_ST $SY_SR" = "pending open" ]; then
    [ "$SY_SW" = "$1" ] || sy_ledger_write pending open "$1"
    [ "$SY_RETRY" = 1 ] || log "skip sync $SY_ID $1 open"
    return 0
  fi
  sy_ledger_write pending open "$1"
  log "skip sync $SY_ID $1 open"
  sy_note pending
}

# ---- sync request [plan] ----

# -> 0 done or planned, 1 failed, 2 bad request, 3 busy. Writes savescript_sync.txt.
sync_request() {
  SY_ID=; sy_src=
  if [ -n "$1" ] && [ "$1" != plan ]; then say "sync failed: '$1' is not plan"; return 2; fi
  if [ -r "$SY_REQ" ]; then
    sy_kv=$(tr -d '\r' < "$SY_REQ" | awk -F '\t' '$1 == "GROUP" { g = $2 } $1 == "SRC" { s = $2 } $1 == "UNDO" { u = $2 } $1 == "FORCE" { f = $2 }
      END { print g "\t" (f == "1" ? 1 : 0) "\t" (u == "1" ? "-undo" : s) }')
    SY_ID=${sy_kv%%"$TAB"*}; sy_src=${sy_kv#*"$TAB"}
    SY_FORCE=${sy_src%%"$TAB"*}; sy_src=${sy_src#*"$TAB"}
  fi
  case $SY_ID in ''|*[!a-z0-9]*) sy_out failed; say "sync failed: no group in $SY_REQ"; return 2 ;; esac
  [ "$sy_src" = -undo ] && { sy_undo "$1"; return; }
  valid_id "$sy_src" || { sy_fail bad-src; return 2; }
  [ "$SYNC" = 1 ] || { sy_fail off; return 1; }
  sy_scan "$W/sy.groups"
  sy_load "$SY_ID" "$W/sy.groups"
  case $? in 0) ;; *) log "error sync $SY_ID $SY_WHY"; sy_fail "$SY_WHY"; return 1 ;; esac
  if [ "$sy_src" = "$SY_A" ]; then SY_SRC=$SY_A; SY_DST=$SY_B
  elif [ "$sy_src" = "$SY_B" ]; then SY_SRC=$SY_B; SY_DST=$SY_A
  else sy_fail bad-src; return 2; fi
  # A19: only an open target refuses; the source's save comes from a snapshot.
  if sy_open "$SY_DST"; then log "skip sync $SY_ID $SY_DST open"; sy_fail open; return 1; fi
  emu_spec "$SY_DST" && ! not_installed "$PKG" || { sy_fail "not-installed:$SY_DST"; return 1; }
  case $(sy_hash "$SY_SRC" live) in -) sy_fail "no-save:$SY_SRC"; return 1 ;; '?') sy_fail "unreadable:$SY_SRC"; return 1 ;; esac
  if [ "$1" = plan ]; then sy_out plan; say "sync plan: $SY_ID $SY_K $SY_SRC -> $SY_DST"; return 0; fi
  lock_snap || { sy_fail busy; say "sync: another snapshot or restore is in progress"; return 3; }
  sy_ledger_read "$SY_ID"; sy_linked=$?
  [ $sy_linked = 0 ] || { SY_HA=-; SY_HB=-; SY_ST=; SY_SR=-; }
  sy_copy manual
  sy_crc=$?
  [ $sy_crc = 5 ] && [ $sy_linked = 0 ] && sy_conflict
  [ $sy_crc = 6 ] && sy_conflict shrink "$sy_linked"
  unlock_snap
  case $sy_crc in
    0) sy_out done; say "sync: $SY_K copied from $SY_SRC to $SY_DST"; return 0 ;;
    4) log "skip sync $SY_ID $SY_DST open"; sy_note_error; sy_fail open; return 1 ;;
    5) sy_fail conflict; return 1 ;;
    6) sy_fail shrink; return 1 ;;
  esac
  log "error sync $SY_ID $SY_WHY"
  sy_note_error
  sy_fail "$SY_WHY"
  return 1
}

# UNDO 1 (A7, A10): the group's title in LAST's target put back from LAST's -presync
# snapshot, nothing else, even with SYNC=0. No new snapshot; the hashes stay and STATE
# becomes "conflict undo", so closes copy nothing until a request with SRC.
sy_undo() {
  sy_scan "$W/sy.groups"
  sy_load "$SY_ID" "$W/sy.groups"
  case $? in 0) ;; *) log "error sync $SY_ID $SY_WHY"; sy_fail "$SY_WHY"; return 1 ;; esac
  sy_ledger_read "$SY_ID" || { sy_fail never_synced; return 1; }
  case $SY_LP in *-presync) ;; *) sy_fail no-presync; return 1 ;; esac
  case $SY_LD in "$SY_A"|"$SY_B") ;; *) sy_fail no-presync; return 1 ;; esac
  [ -f "$R$DEST/$SY_LD/$SY_LP.meta" ] || { sy_fail no-presync; return 1; }
  SY_DST=$SY_LD; SY_SRC=$SY_LD
  if sy_open "$SY_DST"; then log "skip sync $SY_ID $SY_DST open"; sy_fail open; return 1; fi
  if [ "$1" = plan ]; then sy_out plan; say "sync plan: $SY_ID $SY_K undo $SY_DST from $SY_LP"; return 0; fi
  lock_snap || { sy_fail busy; say "sync: another snapshot or restore is in progress"; return 3; }
  sy_up=$SY_LP
  if ! sy_ledger_read "$SY_ID" || [ "$SY_LP" != "$sy_up" ]; then unlock_snap; sy_fail changed; return 1; fi
  MARKER=$R$RUN/restoring.$SY_DST
  echo $$ > "$MARKER"
  TITLE_FILES=; TITLE_WHY=; SY_PRE=0; SY_DST_H='*'
  TITLE_ALLOW_EMPTY=1; TITLE_PRECHECK=sy_precheck; TITLE_MODE=exact
  restore_title "$SY_DST" "$SY_LP" "$SY_DST" "$SY_K"
  sy_crc=$?
  TITLE_ALLOW_EMPTY=; TITLE_PRECHECK=; TITLE_MODE=
  rm -f "$MARKER"; MARKER=
  if [ $sy_crc = 0 ]; then sy_ledger_write conflict undo || sy_crc=1; TITLE_WHY=${TITLE_WHY:-cannot write the ledger}; fi
  unlock_snap
  if [ "$SY_PRE" = 3 ]; then log "skip sync $SY_ID $SY_DST open"; sy_fail open; return 1; fi
  if [ $sy_crc != 0 ]; then
    SY_WHY="undo-failed${TITLE_WHY:+ ($TITLE_WHY)}"
    log "error sync $SY_ID $SY_WHY"; sy_fail "$SY_WHY"; return 1
  fi
  log "sync $SY_ID $SY_K undo $SY_DST pre=$SY_LP files=${TITLE_FILES:-0}"
  sy_out done
  say "sync: $SY_K in $SY_DST put back from $SY_LP"
}

# A failed request: the requested group's line says why.
sy_fail() {
  SY_FAIL=$1
  sy_out failed
  say "sync failed: ${SY_ID:+$SY_ID }$1"
}

# ---- output ----

# Live mtime and bytes of SY_K in emu $1, from the games listing -> "<mtime>\t<bytes>" or "-\t-".
sy_live_stat() {
  if [ ! -f "$W/sy.games.$1" ]; then
    GSCAN_T=$(date +%s)
    games_emu "$1" > "$W/sy.games.$1" 2>/dev/null
  fi
  awk -F '\t' -v k="$SY_K" '$1 == "GAME" && $3 == k { b += $5; if ($6 > m) m = $6; n++ }
    END { if (n) printf "%d\t%d\n", m, b; else print "-\t-" }' "$W/sy.games.$1"
}

# $1 plan|done|failed|status: savescript_sync.txt for every group (a temp file, then a
# rename). SY_FAIL (after a failed request) is the requested group's error.
sy_out() {
  [ "$GAMES_LOADED" = 1 ] || { [ -r "$CODE/savescript_games.sh" ] && . "$CODE/savescript_games.sh" && GAMES_LOADED=1; }
  sy_req=$SY_ID
  sy_scan "$W/sy.groups"
  {
    printf 'SYNC\t%s\t%s\t%s\n' "$(date +%s)" "$VERSION" "$1"
    cut -f 1 "$W/sy.groups" | while IFS= read -r SY_ID; do sy_out_group; done
    # A requested group that is not in the config.
    if [ -n "$sy_req" ] && [ -n "$SY_FAIL" ] && ! cut -f 1 "$W/sy.groups" | grep -qxF -- "$sy_req"; then
      printf 'GROUP\t%s\terror\t%s\n' "$sy_req" "$SY_FAIL"
    fi
  } > "$SY_OUT.tmp" 2>/dev/null && mv -f "$SY_OUT.tmp" "$SY_OUT" 2>/dev/null || { rm -f "$SY_OUT.tmp" 2>/dev/null; log "error sync cannot write $SY_OUT"; }
  SY_ID=$sy_req
}

sy_out_group() {
  sy_load "$SY_ID" "$W/sy.groups"
  if [ $? != 0 ]; then
    printf 'GROUP\t%s\tinvalid\t%s\n' "$SY_ID" "$SY_WHY"
    printf 'LAST\t%s\t-\t-\t-\t-\n' "$SY_ID"
    return 0
  fi
  if sy_ledger_read "$SY_ID"; then sy_st=$SY_ST; sy_sr=$SY_SR; else SY_HA=-; SY_HB=-; sy_st=error; sy_sr=never_synced; fi
  [ "$SYNC" = 1 ] || { sy_st=error; sy_sr=off; }
  [ -n "$SY_FAIL" ] && [ "$SY_ID" = "$sy_req" ] && { sy_st=error; sy_sr=$SY_FAIL; }
  printf 'GROUP\t%s\t%s\t%s\n' "$SY_ID" "$sy_st" "$sy_sr"
  for sy_e in "$SY_A" "$SY_B"; do
    if [ "$sy_e" = "$SY_A" ]; then sy_lh=$SY_HA; sy_pk=$SY_PA; else sy_lh=$SY_HB; sy_pk=$SY_PB; fi
    sy_in=1; not_installed "$sy_pk" && sy_in=0
    sy_ch=0; [ "$(sy_hash "$sy_e" live)" != "$sy_lh" ] && sy_ch=1
    printf 'MEMBER\t%s\t%s\t%s\t%s\t%s\t%s\n' "$SY_ID" "$sy_e" "$SY_K" "$sy_in" "$(sy_live_stat "$sy_e")" "$sy_ch"
  done
  printf 'LAST\t%s\t%s\t%s\t%s\t%s\n' "$SY_ID" "$SY_LT" "$SY_LS" "$SY_LD" "$SY_LP"
}

# ---- the command ----

cmd_sync() {
  SY_FAIL=; SY_NOTED=0; SY_FORCE=0; SY_RETRY=0
  case $1 in
    status) SY_ID=; sy_out status; say "sync status written to $SY_OUT"; return 0 ;;
    request) sync_request "$2" ;;
    *)
      case $1 in ''|*[!a-z0-9]*) say "sync failed: give a group id"; return 2 ;; esac
      [ "$2" = close ] || { say "sync failed: '$2' is not close"; return 2; }
      case $3 in '') ;; retry) SY_RETRY=1 ;; *) say "sync failed: '$3' is not retry"; return 2 ;; esac
      sync_close "$1" ;;
  esac
}

# ---- the watcher (savescript_watch.sh; W, WS, RUND, SH, app_state are its) ----

# After each config load: the valid groups to $WS/sync.groups, each invalid one logged.
sync_watch_conf() {
  : > "$WS/sync.groups"
  [ "$SYNC" = 1 ] || return 0
  [ -n "$(sy_ids)" ] || return 0
  sy_scan "$WS/sync.groups"
  awk -F '\t' '$2 == "invalid" { print $1 " " $3 }' "$WS/sync.groups" | while IFS= read -r sy_l; do
    log "error sync $sy_l"
  done
}

# $1 group, $2 retry or nothing.
sy_watch_run() {
  SAVESCRIPT_WATCHER=$$ SAVESCRIPT_HERE=$HERE "$SH" "$RUND/savescript_ctl.sh" sync "$1" close $2 < /dev/null > /dev/null 2>&1
}

# After each close snapshot of emu $1 (written or unchanged, A11): each group it is in.
sync_watch_close() {
  [ -s "$WS/sync.groups" ] || return 0
  awk -F '\t' -v e="$1" '$2 == "valid" && ($3 == e || $4 == e) { print $1 }' "$WS/sync.groups" > "$W/sy.close"
  while IFS= read -r sy_g; do sy_watch_run "$sy_g"; done < "$W/sy.close"
}

# Every check: a pending group is tried again once its target (the ledger's STATE target,
# A19) is not open by app_state (2 = at OPEN_ADJ or less) and not restoring. Whether the
# source runs doesn't matter. A member whose close snapshot is still due (SETTLE) waits
# for it: that snapshot runs "sync <id> close" itself. Without a target (pending busy, or
# a ledger from before A19) either member will do; the retry then records the target.
sync_watch_retry() {
  [ -s "$WS/sync.groups" ] || return 0
  storage_ready || return 0
  awk -F '\t' '$2 == "valid" { print $1, $3, $4 }' "$WS/sync.groups" > "$W/sy.retry"
  while read -r sy_g sy_a sy_b; do
    sy_t=$(awk -F '\t' '$1 == "STATE" { s = $2; t = $4 } END { if (s == "pending") print (t == "" ? "-" : t) }' "$R$DEST/_sync/$sy_g.state" 2>/dev/null)
    [ -n "$sy_t" ] || continue
    [ -f "$WS/$sy_a.closed" ] || [ -f "$WS/$sy_b.closed" ] && continue
    case $sy_t in "$sy_a"|"$sy_b") sy_wait=$sy_t ;; *) sy_wait="$sy_a $sy_b" ;; esac
    for sy_e in $sy_wait; do
      restoring "$sy_e" && continue
      emu_spec "$sy_e" || continue
      app_state "$PKG"
      [ $? = 2 ] && continue
      sy_watch_run "$sy_g" retry
      break
    done
  done < "$W/sy.retry"
}
