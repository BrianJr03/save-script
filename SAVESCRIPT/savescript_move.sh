# savescript_move.sh - copy one PC game's save from a snapshot into another app or another
# container (GameHub Lite, GameNative and DroidDeck, or container to container in one app).
# savescript_ctl.sh sources it after savescript_restore.sh and savescript_games.sh and
# uses their helpers (pc_units, stage_snapshot, check_manifest, check_tree, plan_restore,
# apply_restore, fix_owners, stop_package, uid_procs, app_uid, games_steam_cloud).
# POSIX sh (mksh, dash).
#
#   move <src emu> <snapshot id> <key> <dst emu> <dst container> [plan] [profile=<a>:<b>]
#   move request [plan]
#
# "move request" reads the same arguments from savescript_move_request.txt next to
# savescript_ctl.sh, so a caller that only passes plain ids (ThorSM) can give a key with
# "/", ":" and spaces. It is tab separated, CR at line ends ignored, unknown lines skipped:
#   SRC      <src emu> <snapshot id> <key>
#   DST      <dst emu> <dst container or ->
#   PROFILE  <source folder> <target folder>      (optional, as profile=)
# It sits on shared storage, so it is checked like any argument (and copied first).
#
# The source is one game (unit, keyed as in savescript_games.txt) inside a snapshot of
# <src emu>, never the live files. It goes to <dst container>'s drive_c, under that
# prefix's own Wine user: the key's path after the container (which leaves out
# users/<Wine user>/) is put under users/<the target's Wine user>/, and users/Public/...
# stays as it is. Steam userdata/<steam id>/<appid> units (and DroidDeck's
# steam:userdata/... units) are refused (Steam ids differ per app), and so are DroidDeck's
# native Linux games (linux:... units, #85: no prefix to copy into; restore puts them
# back). "linux" is no target container either. The container must
# exist; folders below it are made. Files are merged: the
# source's files are written (same names are overwritten), the target's other files are
# kept, nothing is deleted. Like a restore: the target app is force-stopped and every
# process of its uid must end, a pre-move snapshot of <dst emu> (id ending in -premove)
# is taken first, owners, modes and labels come from the folder above in the target, and
# links and special files are refused.
#
# "plan" writes savescript_move.txt and changes nothing. <dst container> "-" (with plan)
# only lists the target app's containers. profile=<a>:<b> writes the source's top-level
# folder <a> as the target's existing top-level folder <b> (a Goldberg profile 0F74F4C4
# into a Social Club profile 638303EC): one level, a name the target already has.
#
# savescript_move.txt (next to savescript_ctl.sh, written by plan and by a move, a temp
# file then a rename) is tab separated, one record per line, in this order:
#   MOVE       <unix time> <savescript version> <plan|done|failed>
#   SRC        <src emu> <snapshot id> <key>
#   DST        <dst emu> <dst container or -> <target folder (device path) or ->
#   CONTAINER  <container> <has the game 0|1> <Wine user or ->     (every container of <dst emu>)
#   CHILD      <src|dst> <folder name> <profile-like 0|1>          (top-level folders of each side)
#   PROFILE    <source folder> <target folder>                    (with profile=)
#   FILE       <new|overwrite|same> <path in the target folder> <src bytes> <src mtime>
#              <dst bytes or -> <dst mtime or -> <newer: src|dst|equal|->
#   KEEP       <path in the target folder> <bytes> <mtime>        (target files the move leaves alone)
#   WARN       steam_cloud <dst key>
#   WARN       profile_mismatch <source profiles> <target profiles>  ("|" between names)
#   WARN       app_running <names, ", " between>                 (plan only: the app is closed first)
#   PRE        <pre-move snapshot id or none>                    (done and failed, once taken)
#   REFUSE     <code> <message>
#   END        <files> <bytes>                                   (FILE lines and their source bytes)
# REFUSE codes: bad_args, not_pc, no_snapshot, no_game, unsafe_snapshot, damaged,
# steam_userdata, linux_game, no_container, wine_user, unsafe_target, same_place, bad_profile, running,
# busy, failed (the copy stopped part way; PRE has the files from before).
# Times are unix seconds. A profile-like folder name is 8 to 16 hex digits. Names never
# hold a tab or newline (such a snapshot is refused).

MOVEF=$HERE/savescript_move.txt
MOVE_REQ=$HERE/savescript_move_request.txt
MV_NL='
'

mv_refuse() { MV_CODE=$1; MV_MSG=$2; return 1; }

mv_out() { printf '%s\n' "$*" >> "$W/mvout"; }

# Writes $W/mvout to savescript_move.txt with first line state $1.
mv_write() {
  { printf 'MOVE\t%s\t%s\t%s\n' "$(date +%s)" "$VERSION" "$1"; cat "$W/mvout"
    [ -n "$MV_CODE" ] && printf 'REFUSE\t%s\t%s\n' "$MV_CODE" "$MV_MSG"
    printf 'END\t%s\t%s\n' "${MV_FILES:-0}" "${MV_BYTES:-0}"
  } > "$MOVEF.tmp" 2>/dev/null && mv -f "$MOVEF.tmp" "$MOVEF" 2>/dev/null
}

# Size and modified time of host file $1, tab between.
mv_stat() {
  case $STAT_KIND in
    c) stat -c "%s$TAB%Y" "$1" 2>/dev/null ;;
    f) stat -f "%z$TAB%m" "$1" 2>/dev/null ;;
    *) printf -- '-\t-\n' ;;
  esac
}

# True when folder name $1 looks like a profile id (Goldberg, GSE, Social Club).
mv_profile_like() {
  case $1 in ''|*[!0-9A-Fa-f]*) return 1 ;; esac
  [ ${#1} -ge 8 ] && [ ${#1} -le 16 ]
}

# The folders (not links) directly in host folder $1, sorted, one per line.
mv_children() {
  [ -d "$1" ] && [ ! -L "$1" ] || return 0
  for d in "$1"/* "$1"/.[!.]* "$1"/..?*; do
    [ -d "$d" ] && [ ! -L "$d" ] && printf '%s\n' "${d##*/}"
  done | LC_ALL=C sort
}

# Profile-like names in file $1 (one per line), "|" between.
mv_profiles() {
  while IFS= read -r n; do mv_profile_like "$n" && printf '%s\n' "$n"; done < "$1" | tr '\n' '|' | sed 's/|$//'
}

# drive_c (device path) of container $2 of package $1. A container is containers/<n> or
# virtual_containers/<id> (GameHub Lite's layout), compatdata/<id> (DroidDeck's) or a
# home folder name (GameNative's).
mv_drive() {
  case $2 in
    containers/*|virtual_containers/*) echo "/data/data/$1/files/usr/home/$2/drive_c" ;;
    compatdata/*) echo "/data/data/$1/files/linuxfs/root/.local/share/Steam/steamapps/$2/pfx/drive_c" ;;
    *) echo "/data/data/$1/files/imagefs_shared/home/$2/.wine/drive_c" ;;
  esac
}

mv_container_ok() {
  case $1 in
    compatdata/*) n=${1#*/}; case $n in 0|*[!0-9]*) return 1 ;; esac ;;
    containers/*|virtual_containers/*) n=${1#*/} ;;
    steam|linux) return 1 ;;
    *) n=$1 ;;
  esac
  case $n in ''|.|..|-*|*[!A-Za-z0-9._-]*) return 1 ;; esac
  return 0
}

# The one Wine user (not Public) in device drive_c $1 -> MV_USER; fails when there is
# none or more than one (MV_USERS lists them).
mv_user() {
  MV_USER=; MV_USERS=
  for d in "$R$1/users"/*; do
    [ -d "$d" ] && [ ! -L "$d" ] || continue
    [ "${d##*/}" = Public ] && continue
    MV_USERS="$MV_USERS${MV_USERS:+, }${d##*/}"
    [ -z "$MV_USER" ] && MV_USER=${d##*/} || MV_USER=" "
  done
  case $MV_USER in ''|' ') MV_USER=; return 1 ;; esac
  return 0
}

# Target save folder for key path $1 (after the container) in drive_c $2 with Wine user $3.
mv_target() {
  case $1 in users/Public/*) echo "$2/$1" ;; *) echo "$2/users/$3/$1" ;; esac
}

# CONTAINER lines for every container of package $1 (key path $2 after the container).
mv_containers() {
  ( . "$RESOLVER" > /dev/null 2>&1 && sbr_wine_prefixes "$1" ) 2>/dev/null | while IFS= read -r dc; do
    case $dc in /*) ;; *) continue ;; esac
    case $dc in
      */files/imagefs_shared/home/*) c=${dc%/.wine/drive_c}; c=${c##*/} ;;
      */steamapps/compatdata/*/pfx/drive_c) c=${dc%/pfx/drive_c}; c=compatdata/${c##*/} ;;
      *) c=${dc%/drive_c}; c=${c#/data/data/"$1"/files/usr/home/} ;;
    esac
    has=0; u=-
    if mv_user "$dc"; then
      u=$MV_USER
      t=$(mv_target "$2" "$dc" "$u")
      [ -d "$R$t" ] && [ ! -L "$R$t" ] && has=1
    fi
    printf 'CONTAINER\t%s\t%s\t%s\n' "$c" "$has" "$u"
  done >> "$W/mvout"
}

# Everything up to the copy, for plan and move alike. -> MV_CODE/MV_MSG on a refusal;
# SRC (the tree to copy, laid out at the target's paths), $W/roots, $W/plan, MV_TU (the
# target folder), MV_DPKG, MV_WARN, MV_FILES, MV_BYTES and the lines in $W/mvout.
mv_prepare() {
  MV_WARN=; MV_TU=; MV_FILES=0; MV_BYTES=0; MV_NOTE=
  mv_out "$(printf 'SRC\t%s\t%s\t%s' "$1" "$2" "$3")"
  valid_id "$1" && valid_id "$2" && valid_id "$4" ||
    { mv_out "$(printf 'DST\t%s\t%s\t-' "$4" "$5")"; mv_refuse bad_args "give a source emulator, a snapshot id, a game key, a target emulator and a container"; return; }
  case $3 in *:?*) ;; *) mv_out "$(printf 'DST\t%s\t%s\t-' "$4" "$5")"; mv_refuse bad_args "'$3' is not a PC game key"; return ;; esac
  case $3 in *"$TAB"*|*"$MV_NL"*|*'|'*) mv_out "$(printf 'DST\t%s\t%s\t-' "$4" "$5")"; mv_refuse bad_args "the game key has a tab, newline or |"; return ;; esac
  emu_spec "$4" && [ "$SAVES_SPEC" = @wine_saves ] ||
    { mv_out "$(printf 'DST\t%s\t%s\t-' "$4" "$5")"; mv_refuse not_pc "$4 is not a PC app (GameHub Lite, GameNative, DroidDeck)"; return; }
  MV_DPKG=$PKG
  krel=${3#*:}
  if [ "$5" != - ] && ! mv_container_ok "$5"; then
    mv_out "$(printf 'DST\t%s\t%s\t-' "$4" "$5")"; mv_refuse bad_args "'$5' is not a container name"; return
  fi
  ddc=$(mv_drive "$MV_DPKG" "$5")
  MV_TU=-
  if [ "$5" != - ] && [ -d "$R$ddc" ] && [ ! -L "$R$ddc" ] && mv_user "$ddc"; then
    MV_TU=$(mv_target "$krel" "$ddc" "$MV_USER")
  fi
  mv_out "$(printf 'DST\t%s\t%s\t%s' "$4" "$5" "$MV_TU")"
  case $3 in steam:*|*:"Program Files"*)
    mv_refuse steam_userdata "Steam userdata can't be copied: each app has its own Steam id"; return ;; esac
  case $3 in linux:*)
    mv_refuse linux_game "a native Linux game's save can't be copied into a Windows container; restore puts it back"; return ;; esac
  mv_containers "$MV_DPKG" "$krel"
  if [ "$5" = - ]; then
    [ "$MV_MODE" = plan ] || { mv_refuse bad_args "give a container to copy to"; return; }
    return 0
  fi

  # The source: the unit with this key in the snapshot.
  emu_spec "$1" && [ "$SAVES_SPEC" = @wine_saves ] || { mv_refuse not_pc "$1 is not a PC app (GameHub Lite, GameNative, DroidDeck)"; return; }
  rd=$R$DEST/$1; meta=$rd/$2.meta
  fmt=$(meta_field "$meta" format)
  [ -f "$meta" ] && case $fmt in tgz) [ -f "$rd/$2.tar.gz" ] ;; dir) [ -d "$rd/$2" ] ;; *) false ;; esac ||
    { mv_refuse no_snapshot "no snapshot $2 of $1"; return; }
  pc_skip_reset; PC_LOOSE=1
  pc_units "$meta"
  case $? in
    0) ;;
    1) mv_refuse unsafe_snapshot "${WHY%, nothing changed}"; return ;;
    *) mv_refuse no_game "${WHY%, nothing changed}"; return ;;
  esac
  su=$(awk -F '\t' -v k="$3" '$1 == "u" && $4 == k { print $3; exit }' "$W/pcu")
  [ -n "$su" ] || { mv_refuse no_game "snapshot $2 has no $3"; return; }

  # The target container and its Wine user.
  if [ ! -d "$R$ddc" ] || [ -L "$R$ddc" ]; then mv_refuse no_container "container $5 of $4 is not there"; return; fi
  mv_user "$ddc" || { mv_refuse wine_user "cannot tell the Wine user of $5 (${MV_USERS:-none})"; return; }
  # The target must be a save folder by the same allow-list, in the app's own folder.
  chk=$( ( . "$RESOLVER" > /dev/null 2>&1 && sbr_wine_unit_of "$MV_DPKG" "$MV_TU/f" ) 2>/dev/null)
  [ "$chk" = "$ddc$TAB$MV_TU" ] || { mv_refuse unsafe_target "$MV_TU is not a save folder"; return; }
  if ! ap=$(real_path "$MV_TU") || ! path_allowed "$ap" "$MV_DPKG"; then
    mv_refuse unsafe_target "$MV_TU is not in the app's own folder"; return
  fi
  [ "$1" = "$4" ] && [ "$su" = "$MV_TU" ] && { mv_refuse same_place "that is where the save came from; use restore"; return; }

  # Unpack and check the whole snapshot privately, as a restore does. Folders a snapshot
  # made before #72 holds but that are no longer backed up are left out (pc_skips); they
  # are never part of the game being copied.
  awk -F '\t' '$1 == "u" { print substr($3, 2) }' "$W/pcu" | LC_ALL=C sort -u > "$W/roots"
  awk -F '\t' '$1 == "r" && !s[$3]++ { print $3 }' "$W/pcu" > "$W/pcskipk"
  pc_skips "$meta"
  stage_snapshot "$rd" "$2" "$fmt"
  case $? in
    0) ;;
    1) mv_refuse unsafe_snapshot "$WHY"; return ;;
    *) mv_refuse no_snapshot "$WHY"; return ;;
  esac
  prog check 0 0 -
  check_manifest "$meta" || { mv_refuse damaged "snapshot damaged ($WHY)"; return; }
  ssrc=$SRC/${su#/}
  [ -d "$ssrc" ] && [ ! -L "$ssrc" ] || { mv_refuse no_game "snapshot $2 has no $3"; return; }

  # Top-level folders on both sides, and the profile mapping.
  mv_children "$ssrc" > "$W/mvsc"
  mv_children "$R$MV_TU" > "$W/mvdc"
  while IFS= read -r n; do
    p=0; mv_profile_like "$n" && p=1; printf 'CHILD\tsrc\t%s\t%s\n' "$n" $p
  done < "$W/mvsc" >> "$W/mvout"
  while IFS= read -r n; do
    p=0; mv_profile_like "$n" && p=1; printf 'CHILD\tdst\t%s\t%s\n' "$n" $p
  done < "$W/mvdc" >> "$W/mvout"
  pa=; pb=
  if [ -n "$MV_MAP" ]; then
    pa=${MV_MAP%%:*}; pb=${MV_MAP#*:}
    case $MV_MAP in *:*) ;; *) pa= ;; esac
    for n in "$pa" "$pb"; do
      case $n in ''|.|..|*/*|*"$TAB"*|*"$MV_NL"*) mv_refuse bad_profile "profile=$MV_MAP: give <source folder>:<target folder>"; return ;; esac
    done
    grep -qxF -- "$pa" "$W/mvsc" || { mv_refuse bad_profile "the source has no folder $pa"; return; }
    grep -qxF -- "$pb" "$W/mvdc" || { mv_refuse bad_profile "the target has no folder $pb"; return; }
    [ "$pa" = "$pb" ] || ! grep -qxF -- "$pb" "$W/mvsc" ||
      { mv_refuse bad_profile "the source has a folder $pb too"; return; }
    mv_out "$(printf 'PROFILE\t%s\t%s' "$pa" "$pb")"
  fi

  # The tree to copy, laid out at the target's paths: SRC from here on.
  MV_TREE=$R$RUN/move.$$
  rm -rf "$MV_TREE"
  mkdir -p "$MV_TREE$MV_TU" || { mv_refuse failed "cannot write $RUN"; return; }
  for e in "$ssrc"/* "$ssrc"/.[!.]* "$ssrc"/..?*; do
    [ -e "$e" ] || [ -L "$e" ] || continue
    n=${e##*/}; t=$n
    [ -n "$pa" ] && [ "$n" = "$pa" ] && t=$pb
    cp -RPp "$e" "$MV_TREE$MV_TU/$t" 2>/dev/null || { mv_refuse failed "cannot copy $n"; return; }
  done
  SRC=$MV_TREE
  printf '%s\n' "${MV_TU#/}" > "$W/roots"
  check_tree "$SRC" || { [ "$WHY" = "the snapshot is empty" ] && { mv_refuse no_game "snapshot $2 has no files for $3"; return; }
    mv_refuse unsafe_snapshot "$WHY"; return; }
  if grep -q "$TAB" "$W/inroot"; then mv_refuse unsafe_snapshot "a file name has a tab"; return; fi
  pc=1
  plan_restore || { mv_refuse unsafe_target "$WHY"; return; }

  # What each file does.
  while IFS="$TAB" read -r ty new ref p; do
    [ "$ty" = f ] || continue
    s=$(mv_stat "$SRC/$p"); ssz=${s%%"$TAB"*}; smt=${s#*"$TAB"}
    if [ "$new" = 1 ]; then
      st=new; dsz=-; dmt=-; nw=-
    else
      d=$(mv_stat "$R/$p"); dsz=${d%%"$TAB"*}; dmt=${d#*"$TAB"}
      if cmp -s "$SRC/$p" "$R/$p"; then st=same; else st=overwrite; fi
      if [ "$smt" -gt "$dmt" ] 2>/dev/null; then nw=src
      elif [ "$smt" -lt "$dmt" ] 2>/dev/null; then nw=dst
      else nw=equal; fi
    fi
    printf 'FILE\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' $st "${p#"${MV_TU#/}"/}" "$ssz" "$smt" "$dsz" "$dmt" $nw >> "$W/mvout"
    MV_FILES=$((MV_FILES + 1))
  done < "$W/plan"
  # Summed in awk: mksh's integers are 32-bit and the files can pass 2 GB (#99).
  MV_BYTES=$(awk -F '\t' '$1 == "FILE" && $4 ~ /^[0-9]+$/ { s += $4 } END { printf "%.0f\n", s }' "$W/mvout")
  if [ -d "$R$MV_TU" ]; then
    ( cd "$R$MV_TU" && find . -type f ) 2>/dev/null | sed 's|^\./||' | LC_ALL=C sort | while IFS= read -r f; do
      [ -e "$SRC$MV_TU/$f" ] && continue
      k=$(mv_stat "$R$MV_TU/$f")
      printf 'KEEP\t%s\t%s\n' "$f" "$k"
    done >> "$W/mvout"
  fi

  # Warnings.
  dkey=$5:$krel
  if games_steam_cloud "$dkey" "$MV_TU"; then
    MV_WARN="$MV_WARN${MV_WARN:+,}steam_cloud"; mv_out "$(printf 'WARN\tsteam_cloud\t%s' "$dkey")"
  fi
  if [ -z "$pa" ]; then
    sp=$(mv_profiles "$W/mvsc"); dp=$(mv_profiles "$W/mvdc")
    if [ -n "$sp" ] && [ -n "$dp" ]; then
      miss=$(printf '%s\n' "$sp" | tr '|' '\n' | grep -vxF -f "$W/mvdc")
      if [ -n "$miss" ]; then
        MV_WARN="$MV_WARN${MV_WARN:+,}profile_mismatch"; MV_NOTE="$sp vs $dp"
        mv_out "$(printf 'WARN\tprofile_mismatch\t%s\t%s' "$sp" "$dp")"
      fi
    fi
  fi
  return 0
}

# The names of package $1's running processes (its uid $2), ", " between, or nothing.
mv_running() {
  { pidof "$1" > /dev/null 2>&1 && echo "x $1"; [ -n "$2" ] && uid_procs "$2"; } 2>/dev/null |
    awk 'NF { $1 = ""; sub(/^ +/, ""); if (!s[$0]++) o = o (o == "" ? "" : ", ") $0 } END { print o }' | tr '\\' /
}

mv_fail() {
  log "error move $MV_SRC $MV_KEY -> $MV_DST $MV_DC: $MV_MSG"
  mv_write failed
  say "move failed: $MV_MSG${1:-, nothing changed}"
  return 1
}

cmd_move() {
  : > "$W/mvout"; MV_CODE=; MV_MSG=; MV_MODE=run; MV_MAP=; MV_TREE=
  for a in "$@"; do [ "$a" = plan ] && prog_off; done
  if [ "$1" = request ]; then
    case $2 in ''|plan) ;; *) mv_refuse bad_args "unknown option '$2'"; mv_write failed; say "move failed: $MV_MSG"; return 2 ;; esac
    if ! tr -d '\r' < "$MOVE_REQ" > "$W/mvreq" 2>/dev/null; then
      mv_refuse bad_args "cannot read $MOVE_REQ"; mv_write failed; say "move failed: $MV_MSG"; return 2
    fi
    rq() { awk -F '\t' -v k="$1" -v f="$2" '$1 == k { print $f; exit }' "$W/mvreq"; }
    set -- "$(rq SRC 2)" "$(rq SRC 3)" "$(rq SRC 4)" "$(rq DST 2)" "$(rq DST 3)" $2
    pa=$(rq PROFILE 2); pb=$(rq PROFILE 3)
    [ -n "$pa$pb" ] && set -- "$@" "profile=$pa:$pb"
  fi
  MV_SRC=$1; MV_SNAP=$2; MV_KEY=$3; MV_DST=$4; MV_DC=$5
  if [ $# -lt 5 ]; then
    mv_refuse bad_args "give a source emulator, a snapshot id, a game key, a target emulator and a container"
    mv_write failed; say "move failed: $MV_MSG"; return 2
  fi
  shift 5
  for a in "$@"; do
    case $a in
      plan) MV_MODE=plan ;;
      profile=*) MV_MAP=${a#profile=} ;;
      *) mv_refuse bad_args "unknown option '$a'"; mv_write failed; say "move failed: $MV_MSG"; return 2 ;;
    esac
  done
  valid_id "$MV_SRC" && PROG_SUBJ=$MV_SRC; valid_id "$MV_SNAP" && PROG_ID=$MV_SNAP
  if ! lock_snap; then
    mv_refuse busy "a snapshot or restore is in progress"; mv_write failed; say "move: $MV_MSG"; return 1
  fi
  MARKER=$R$RUN/restoring.$MV_DST
  valid_id "$MV_DST" && echo $$ > "$MARKER" || MARKER=
  mv_go
  mrc=$?
  [ -n "$MARKER" ] && rm -f "$MARKER"; MARKER=
  rm -rf "$R$RUN/stage.$$" "$R$RUN/move.$$"
  unlock_snap
  return $mrc
}

mv_go() {
  prog unpack 0 0 -
  if ! mv_prepare "$MV_SRC" "$MV_SNAP" "$MV_KEY" "$MV_DST" "$MV_DC"; then
    if [ "$MV_MODE" = plan ]; then
      mv_write plan; say "move plan written to $MOVEF (refused: $MV_MSG)"; return 1
    fi
    mv_fail; return 1
  fi
  duid=$(app_uid "$MV_DPKG")
  case $duid in ''|*[!0-9]*) duid=0 ;; esac
  if [ "$MV_MODE" = plan ]; then
    if [ "$MV_DC" != - ]; then
      [ "$duid" -ge "${SB_APP_UID_MIN:-10000}" ] && run=$(mv_running "$MV_DPKG" "$duid") || run=
      [ -n "$run" ] && mv_out "$(printf 'WARN\tapp_running\t%s' "$run")"
    fi
    mv_write plan
    say "move plan written to $MOVEF ($MV_FILES files)"
    return 0
  fi

  [ "$duid" -ge "${SB_APP_UID_MIN:-10000}" ] || { mv_refuse running "cannot read the app's user from /data/data/$MV_DPKG"; mv_fail; return 1; }
  prog stop 0 0 -
  stop_package "$MV_DPKG" "$duid" || { mv_refuse running "$MV_DPKG did not stop${WHY:+ ($WHY)}"; mv_fail; return 1; }

  SNAP_FORCE=1; SNAP_SUFFIX=-premove; PROG_SUB=prebackup
  snap_emu "$MV_DST" premove
  case $RESULT in
    backup) pre=$SNAP_ID ;;
    missing) pre=none ;;
    *) mv_refuse failed "pre-move snapshot failed"; mv_fail; return 1 ;;
  esac
  mv_out "$(printf 'PRE\t%s' "$pre")"
  # The app was stopped after the plan: check the target again right before the copy.
  printf '%s\n' "${MV_TU#/}" > "$W/roots"
  pc=1
  plan_restore || { mv_refuse unsafe_target "$WHY"; mv_fail ", nothing changed; pre-move snapshot $pre"; return 1; }
  if ! apply_restore; then
    mv_refuse failed "${WHY:+unsafe target: $WHY, }copy stopped after $RESTORED files"
    mv_fail "; pre-move snapshot $pre has the files from before"; return 1
  fi
  prog owners "$RESTORED" "$RESTORED" files
  fix_owners "$MV_DST"
  name=${MV_KEY##*/}
  note=
  case ,$MV_WARN, in *,steam_cloud,*)
    log "warn $MV_DST $MV_DC:${MV_KEY#*:} in Steam Cloud, Steam may overwrite the copied save"
    note="; Steam Cloud may overwrite it" ;; esac
  case ,$MV_WARN, in *,profile_mismatch,*)
    log "warn $MV_DST $MV_DC:${MV_KEY#*:} profile folders differ: $MV_NOTE"
    note="$note; profile folders differ ($MV_NOTE)" ;; esac
  # Folders of the snapshot that are no longer backed up (pc_skips) were left out, as in
  # a restore: logged, but not in the status line, as they are never part of this game.
  if [ -s "$W/pcskipf" ]; then
    log "skip $MV_SRC $(wc -l < "$W/pcskipf" | tr -d ' ') files no longer backed up ($(awk 'NR > 1 { printf ", " } { printf "%s", $0 }' "$W/pcskipk"))"
  fi
  log "move $MV_SRC $MV_KEY -> $MV_DST $MV_DC files=$RESTORED pre=$pre warn=${MV_WARN:-none}"
  mv_write done
  say "move: $name save copied from $MV_SRC to $MV_DST $MV_DC ($RESTORED files), pre-move snapshot $pre$note"
}
