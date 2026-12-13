# savescript_appbackup.sh - appbackup (#90): back up one whole app. savescript_ctl.sh
# sources it from cmd_appbackup (savescript_apps.sh), after savescript_restore.sh
# (stop_package, app_uid) and savescript_transfer.sh (tr_free_kb). POSIX sh (dash, mksh,
# toybox).
#
# The app is force-stopped first (every process of its uid has to end, as before a
# restore) and the snapshot lock is held, so files can't change while they are read.
# Refused: ThorSM, apps that share their user id (sharedUserId), system apps (not in
# pm list packages -3), apps that aren't installed.
#
# A backup is the folder $DEST/_apps/<package>/<id>/, id YYYY-MM-DD_HHMMSS. It is written
# as <id>.part and renamed when every part is there, so a stopped or failed backup never
# looks finished (the next backup of the app deletes a leftover .part):
#   apk/<name>.apk  the app's APK files from pm path (base.apk and every split)
#   data.tar.gz     data/data/<package> and data/user_de/0/<package> (CE and DE data)
#   ext.tar.gz      data/media/0/Android/data/<package> and .../Android/obb/<package>
#                   (only when one of them exists)
#   perms.txt       the runtime permissions granted to user 0: <permission>\t<flags>
#   app.meta        written last, KEY=value lines (below)
# Tar members are device paths without the leading "/", with owners as numbers
# (--numeric-owner) and modes, so the backup keeps them on exFAT too. Always left out:
# cache, code_cache and lib in both data folders, sockets and fifos (links are kept as
# links). With GAMEFILES skip (the default), the game installs in APPEXCL are left out too.
#
# app.meta, one KEY=value per line, in this order:
#   id, package, time (unix), uid, versionCode, versionName, installer (or -),
#   signatures (the signature hash dumpsys prints in signatures:[...], or -),
#   splits (the APK file names, "," between), flags (as in savescript_apps.txt, or -),
#   gamefiles (skip|keep), apk_bytes, data_bytes, ext_bytes (the files read, before
#   compression), bytes (the backup's size on disk), ext (0|1), ctl (SaveScript version)
#   apk=<name>\t<bytes>\t<md5 or sha1, or ->   (one line per APK)
#
# While it runs, savescript_app_progress.txt (next to savescript_ctl.sh, a temp file then
# a rename) holds one tab separated line:
#   APPPROGRESS <unix time> <savescript version> appbackup <package> <id or -> <phase>
#               <bytes done> <bytes total> [<message>]
# phase: stop, apk, data, ext, finish, then done or failed (message says why). Bytes are
# the files read so far (from /proc/<tar pid>/io while a tar runs) and in all.
#
# APPEXCL: game installs left out with GAMEFILES skip. One row per line, tab separated:
#   <package> <data|ext> <folder glob> <names kept in it, "|" between, or ->
# The glob is relative to the app's data folder (data/data/<package>) or its Android/data
# folder (ext); "*" never matches "/". With "-" the matching folders are left out whole;
# otherwise everything directly inside them is left out except the names kept (compared in
# any case). Links are never followed. Kept on purpose: the Wine prefixes' users/ and
# ProgramData folders (saves), windows/ and Wine's own Program Files folders (the prefix
# needs them), Steam's userdata (Steam saves) and the apps' settings. When unsure whether
# a folder holds saves, it isn't listed here.
#   GameHub Lite: Steam game installs (files/Steam/steamapps), and games installed in
#     a prefix's Program Files (containers/<n> and virtual_containers/<id>).
#   GameNative: its Linux runtime and Proton files (files/imagefs, files/imagefs_shared;
#     both keep home/, where the prefixes are), games in a prefix's Program Files, and
#     Steam game installs (Steam/steamapps; where GameNative puts them wasn't seen on the
#     Thor, so each likely place is listed).
APP_WINE_KEEP='Common Files|Internet Explorer|Windows Media Player|Windows NT|Steam'
APPEXCL="gamehub.lite	data	files/Steam/steamapps/common	-
gamehub.lite	data	files/Steam/steamapps/downloading	-
gamehub.lite	data	files/Steam/steamapps/shadercache	-
gamehub.lite	data	files/usr/home/*/*/drive_c/Program Files	$APP_WINE_KEEP
gamehub.lite	data	files/usr/home/*/*/drive_c/Program Files (x86)	$APP_WINE_KEEP
gamehub.lite	data	files/usr/home/*/*/drive_c/Program Files*/Steam/steamapps	-
app.gamenative	data	files/imagefs	home
app.gamenative	data	files/imagefs_shared	home
app.gamenative	data	files/imagefs_shared/home/*/.wine/drive_c/Program Files	$APP_WINE_KEEP
app.gamenative	data	files/imagefs_shared/home/*/.wine/drive_c/Program Files (x86)	$APP_WINE_KEEP
app.gamenative	data	files/imagefs_shared/home/*/.wine/drive_c/Program Files*/Steam/steamapps	-
app.gamenative	data	Steam/steamapps/common	-
app.gamenative	data	files/Steam/steamapps/common	-
app.gamenative	ext	files/Steam/steamapps/common	-"

APPPF=$HERE/savescript_app_progress.txt
APP_POLL=${SB_APP_POLL:-1}

# Writes the progress line: phase $1, bytes done $2, total $3, message $4. apprestore
# (savescript_apprestore.sh) sets APP_CMD and APP_RID (the backup it restores); the backup
# it takes first (APP_PRE=1) shows as phase prebackup, with this file's phase as the message.
app_progress() {
  [ "$APP_PRE" = 1 ] && set -- prebackup "$2" "$3" "$1${4:+: $4}"
  { printf 'APPPROGRESS\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s' "$(date +%s)" "$VERSION" "${APP_CMD:-appbackup}" \
      "$APP_PKG" "${APP_RID:-${APP_BID:--}}" "$1" "${2:-0}" "${3:-0}"
    [ -z "$4" ] || printf '\t%s' "$4"
    echo
  } > "$APPPF.tmp" 2>/dev/null && mv -f "$APPPF.tmp" "$APPPF" 2>/dev/null
  return 0
}

# Byte math in awk: mksh's numbers are 32 bits. $1 + $2.
app_add() { awk -v a="$1" -v b="$2" 'BEGIN { printf "%.0f\n", a + b }'; }

# $1 with \, *, ? and [ escaped, for a tar --exclude or find -path pattern.
app_glob_quote() { printf '%s\n' "$1" | sed 's/[][\\*?]/\\&/g'; }

# Adds the APPEXCL rows of package $APP_PKG for kind $1 (data|ext) under device folder $2
# to $W/excl (patterns relative to the root).
app_game_excludes() {
  printf '%s\n' "$APPEXCL" | while IFS="$TAB" read -r xp xk xg xkeep; do
    [ "$xp" = "$APP_PKG" ] && [ "$xk" = "$1" ] || continue
    oifs=$IFS; IFS='
'
    for d in "$R$2/"$xg; do
      IFS=$oifs
      [ -d "$d" ] && [ ! -L "$d" ] || continue
      app_no_link_below "$2" "${d#"$R"}" || continue
      if [ "$xkeep" = - ]; then app_glob_quote "${d#"$R"/}" >> "$W/excl"; continue; fi
      for c in "$d"/* "$d"/.[!.]* "$d"/..?*; do
        [ -e "$c" ] || [ -L "$c" ] || continue
        lc=$(printf '%s' "${c##*/}" | tr 'A-Z' 'a-z')
        case "|$(printf '%s' "$xkeep" | tr 'A-Z' 'a-z')|" in *"|$lc|"*) continue ;; esac
        app_glob_quote "${c#"$R"/}" >> "$W/excl"
      done
    done
    IFS=$oifs
  done
}

# True when no folder from device folder $1 down to $2 is a link.
app_no_link_below() {
  q=$2
  while [ "$q" != "$1" ] && [ -n "$q" ]; do
    [ -L "$R$q" ] && return 1
    q=${q%/*}
  done
  return 0
}

# Sockets and fifos below the sources in $W/srcs -> $W/excl.
app_special_excludes() {
  walk_args
  set --
  while IFS= read -r a; do set -- "$@" "$a"; done < "$W/walk"
  ( cd "$R/" && find "$@" \( -type s -o -type p \) -print ) 2>/dev/null | while IFS= read -r x; do
    app_glob_quote "$x"
  done >> "$W/excl"
}

# Bytes of the files below $W/srcs, without what $W/excl leaves out (the same walk and
# excludes as the tar), on stdout. Fails, printing nothing, unless every file got a size.
# Not find -exec {} +: toybox sizes those batches by sysconf(_SC_ARG_MAX), which can be
# more than the kernel takes, and a batch that can't run is lost without a word (a 19 GB
# GameHub Lite data folder counted as 6 GB, #90). xargs gets a small, fixed batch size.
app_src_bytes() {
  walk_args
  set --
  while IFS= read -r a; do set -- "$@" "$a"; done < "$W/walk"
  ( cd "$R/" && find "$@" -type f -print0 ) > "$W/files0" 2>/dev/null || return 1
  files=$(tr -cd '\000' < "$W/files0" | wc -c | tr -d ' ')
  [ "$files" = 0 ] && { echo 0; return 0; }
  case $STAT_KIND in
    c) ( cd "$R/" && xargs -0 -s 65536 stat -c %s ) ;;
    f) ( cd "$R/" && xargs -0 -s 65536 stat -f %z ) ;;
    *) ( cd "$R/" && xargs -0 -s 65536 wc -c ) | awk '$2 != "total" { print $1 }' ;;
  esac < "$W/files0" > "$W/sizes" 2>/dev/null || return 1
  awk -v n="$files" '$0 !~ /^[0-9]+$/ { bad = 1 } { s += $1 } END { if (bad || NR != n) exit 1; printf "%.0f\n", s }' "$W/sizes"
}

# Sets $W/srcs and $W/excl for part $1 (data|ext). -> 1 when nothing exists.
app_part_sources() {
  : > "$W/srcs"; : > "$W/excl"
  if [ "$1" = data ]; then
    for b in "/data/data/$APP_PKG" "/data/user_de/0/$APP_PKG"; do
      [ -d "$R$b" ] && [ ! -L "$R$b" ] || continue
      printf '%s\n' "${b#/}" >> "$W/srcs"
      for x in cache code_cache lib; do printf '%s/%s\n' "${b#/}" "$x" >> "$W/excl"; done
    done
    [ "$APP_GAMES" = keep ] || app_game_excludes data "/data/data/$APP_PKG"
  else
    for b in "/data/media/0/Android/data/$APP_PKG" "/data/media/0/Android/obb/$APP_PKG"; do
      [ -d "$R$b" ] && [ ! -L "$R$b" ] && printf '%s\n' "${b#/}" >> "$W/srcs"
    done
    [ "$APP_GAMES" = keep ] || app_game_excludes ext "/data/media/0/Android/data/$APP_PKG"
  fi
  [ -s "$W/srcs" ] || return 1
  app_special_excludes
  return 0
}

# Tars the sources in $W/srcs (without $W/excl) into $1 (host path, gzip). Progress
# phase $2, bytes done before it $3, its own bytes $4, the total $5. -> 0 written.
app_tar() {
  at_out=$1; at_ph=$2; at_before=$3; at_part=$4; at_total=$5
  set --
  while IFS= read -r x; do set -- "$@" "--exclude=$x"; done < "$W/excl"
  set -- "$@" -cf - -C "$R/"
  while IFS= read -r s; do set -- "$@" "$s"; done < "$W/srcs"
  rm -f "$W/tar.pid" "$W/tar.rc" "$W/gz.rc"
  ( ( tar $TAR_OPTS "$@" 2> "$W/tar.err" & echo $! > "$W/tar.pid"; wait $!; echo $? > "$W/tar.rc" ) |
      gzip -c > "$at_out" 2>/dev/null; echo $? > "$W/gz.rc" ) &
  while [ ! -s "$W/gz.rc" ]; do
    tp=$(cat "$W/tar.pid" 2>/dev/null)
    rc=$(awk '$1 == "rchar:" { print $2 }' "$R$PROC/${tp:-none}/io" 2>/dev/null)
    app_progress "$at_ph" "$(awk -v b="$at_before" -v r="${rc:-0}" -v p="$at_part" \
      'BEGIN { if (r !~ /^[0-9]+$/) r = 0; if (r > p) r = p; printf "%.0f\n", b + r }')" "$at_total"
    sleep "$APP_POLL"
  done
  wait
  [ "$(cat "$W/tar.rc" 2>/dev/null)" = 0 ] && [ "$(cat "$W/gz.rc" 2>/dev/null)" = 0 ] && [ -s "$at_out" ] && return 0
  WHY="tar failed: $(head -n 1 "$W/tar.err" 2>/dev/null)"
  return 1
}

# The APK paths of $APP_PKG from pm path -> $W/apks. -> 1 when there is none or one is
# outside /data/app (or an adopted SD card's app folder).
app_apk_paths() {
  pm path "$APP_PKG" 2>/dev/null | tr -d '\r' | sed -n 's/^package://p' > "$W/apks"
  [ -s "$W/apks" ] || return 1
  while IFS= read -r a; do
    case $a in */../*|*/./*) return 1 ;; esac
    case $a in /data/app/?*.apk|/mnt/expand/?*.apk) ;; *) return 1 ;; esac
    [ -f "$R$a" ] && [ ! -L "$R$a" ] || return 1
  done < "$W/apks"
  [ "$(awk -F / '{ print $NF }' "$W/apks" | LC_ALL=C sort | uniq -d)" = "" ]
}

# Size of host file $1.
app_size() {
  case $STAT_KIND in
    c) stat -c %s "$1" 2>/dev/null ;;
    f) stat -f %z "$1" 2>/dev/null ;;
    *) wc -c < "$1" 2>/dev/null | tr -d ' ' ;;
  esac
}

# The granted runtime permissions of user 0 in dumpsys file $1 -> stdout.
app_perms() {
  tr -d '\r' < "$1" | awk -v p="$APP_PKG" '
    !inb { if (index($0, "  Package [" p "]") == 1) inb = 1; next }
    NF { match($0, /^ */); if (RLENGTH < 4) exit }
    /^ +User [0-9]+:/ { u0 = ($2 == "0:"); rp = 0; next }
    u0 && /^ +runtime permissions:/ { rp = 1; next }
    rp && /^ +[A-Za-z0-9._]+: granted=/ {
      if ($2 != "granted=true,") next
      n = $1; sub(/:$/, "", n); f = $0; sub(/^.*flags=\[ */, "", f); sub(/ *\].*$/, "", f)
      print n "\t" (f == "" ? "-" : f); next }
    rp { rp = 0 }'
}

# The signature hash in dumpsys file $1, or -.
app_signature() {
  tr -d '\r' < "$1" | awk -v p="$APP_PKG" '
    !inb { if (index($0, "  Package [" p "]") == 1) inb = 1; next }
    NF { match($0, /^ */); if (RLENGTH < 4) exit }
    /^ +signatures=/ {
      i = index($0, " signatures:["); if (!i) exit
      s = substr($0, i + 13); sub(/\].*$/, "", s)
      if (s ~ /^[0-9a-fA-F, ]+$/) { gsub(/ /, "", s); print s }
      exit }'
}

app_fail() {
  log "error appbackup $APP_PKG: $1"
  app_progress failed "$APP_DONE" "$APP_TOTAL" "$1"
  say "appbackup failed: $1"
}

# -> 0 backed up, 1 failed, 3 refused or busy.
app_backup() {
  APP_BID=; APP_DONE=0; APP_TOTAL=0
  app_progress stop 0 0
  pm list packages -3 2>/dev/null | tr -d '\r' | awk '{ sub(/^package:/, "", $1); print $1 }' > "$W/user3"
  if not_installed "$APP_PKG"; then app_fail "$APP_PKG is not installed"; return 3; fi
  if ! grep -qxF "$APP_PKG" "$W/user3"; then app_fail "$APP_PKG is a system app or isn't installed"; return 3; fi
  dumpsys package "$APP_PKG" > "$W/appdump" 2>/dev/null
  IFS="$TAB" read -r duid vc vn inst code shared split debug <<EOF
$(app_fields "$APP_PKG" "$W/appdump")
EOF
  uid=$(app_uid "$APP_PKG")
  case $uid in ''|*[!0-9]*) uid=$duid ;; esac
  case $uid in ''|*[!0-9]*) app_fail "cannot read the app's user from /data/data/$APP_PKG"; return 1 ;; esac
  # Another app with the same uid (pm list -U) shares it too.
  others=$(pm list packages -3 -U 2>/dev/null | tr -d '\r' | awk -v p="$APP_PKG" -v u="uid:$uid" \
    '{ n = $1; sub(/^package:/, "", n); for (i = 2; i <= NF; i++) { x = $i; sub(/,.*/, "", x); if (x == u && n != p) c++ } } END { print c + 0 }')
  if [ "$shared" = 1 ] || [ "$others" != 0 ]; then
    app_fail "$APP_PKG shares its user id with other apps, so it can't be backed up on its own"; return 3
  fi
  if [ "$uid" -lt "${SB_APP_UID_MIN:-10000}" ]; then app_fail "$APP_PKG has a system user id ($uid)"; return 3; fi
  if ! app_apk_paths; then app_fail "pm path gave no usable APK for $APP_PKG"; return 1; fi
  if ! lock_snap; then app_fail "a snapshot, restore or backup is in progress"; return 3; fi
  app_backup_body "$uid" "$vc" "$vn" "$inst" "$split" "$debug"
  rc=$?
  [ -n "$APP_PART" ] && rm -rf "$APP_PART"
  unlock_snap
  return $rc
}

app_backup_body() {
  APP_PART=
  if ! stop_package "$APP_PKG" "$1"; then app_fail "$APP_PKG did not stop${WHY:+ ($WHY)}"; return 1; fi
  adir=$R$DEST/_apps/$APP_PKG
  if ! mkdir -p "$adir" 2>/dev/null; then app_fail "cannot write $DEST/_apps/$APP_PKG"; return 1; fi
  app_prune "$APP_PKG" > /dev/null
  n=0
  while :; do
    APP_BID=$(date '+%Y-%m-%d_%H%M%S')
    [ -e "$adir/$APP_BID" ] || [ -e "$adir/$APP_BID.part" ] || break
    n=$((n + 1)); [ $n -gt 3 ] && { app_fail "no free backup id"; return 1; }
    sleep 1
  done
  APP_PART=$adir/$APP_BID.part

  # Sizes first: the free space check needs them all.
  abytes=0
  while IFS= read -r a; do abytes=$(app_add "$abytes" "$(app_size "$R$a")"); done < "$W/apks"
  dbytes=0; ebytes=0; has_ext=0
  if app_part_sources data; then
    dbytes=$(app_src_bytes) || { app_fail "cannot measure the app's data"; return 1; }
    cp "$W/srcs" "$W/srcs.data"; cp "$W/excl" "$W/excl.data"
  fi
  if app_part_sources ext; then
    ebytes=$(app_src_bytes) || { app_fail "cannot measure Android/data and obb"; return 1; }
    has_ext=1; cp "$W/srcs" "$W/srcs.ext"; cp "$W/excl" "$W/excl.ext"
  fi
  APP_TOTAL=$(app_add "$(app_add "$abytes" "$dbytes")" "$ebytes")
  kb=$(tr_free_kb "$adir")
  if [ -n "$kb" ] && ! awk -v kb="$kb" -v b="$APP_TOTAL" 'BEGIN { exit !(kb >= b / 1024 + 65536) }'; then
    app_fail "not enough free space in $DEST (needs $APP_TOTAL bytes and 64 MB to spare)"; return 1
  fi

  if ! mkdir -p "$APP_PART/apk" 2>/dev/null; then app_fail "cannot write $DEST/_apps/$APP_PKG"; return 1; fi
  app_progress apk 0 "$APP_TOTAL"
  : > "$W/apklines"
  while IFS= read -r a; do
    nm=${a##*/}
    if ! cp "$R$a" "$APP_PART/apk/$nm" 2>/dev/null; then app_fail "cannot copy $nm"; return 1; fi
    sz=$(app_size "$APP_PART/apk/$nm")
    if [ "$sz" != "$(app_size "$R$a")" ]; then app_fail "$nm changed while it was copied"; return 1; fi
    h=-
    [ -n "$HASH" ] && h=$(cd "$APP_PART/apk" && $HASH "$nm" 2>/dev/null | cut -c "1-$HASH_LEN")
    printf 'apk=%s\t%s\t%s\n' "$nm" "$sz" "${h:--}" >> "$W/apklines"
    APP_DONE=$(app_add "$APP_DONE" "$sz")
    app_progress apk "$APP_DONE" "$APP_TOTAL"
  done < "$W/apks"

  if [ -s "$W/srcs.data" ]; then
    cp "$W/srcs.data" "$W/srcs"; cp "$W/excl.data" "$W/excl"
    app_tar "$APP_PART/data.tar.gz" data "$APP_DONE" "$dbytes" "$APP_TOTAL" || { app_fail "data: $WHY"; return 1; }
    APP_DONE=$(app_add "$APP_DONE" "$dbytes")
  fi
  if [ $has_ext = 1 ]; then
    cp "$W/srcs.ext" "$W/srcs"; cp "$W/excl.ext" "$W/excl"
    app_tar "$APP_PART/ext.tar.gz" ext "$APP_DONE" "$ebytes" "$APP_TOTAL" || { app_fail "Android/data and obb: $WHY"; return 1; }
    APP_DONE=$(app_add "$APP_DONE" "$ebytes")
  fi
  : > "$W/excl"

  app_progress finish "$APP_DONE" "$APP_TOTAL"
  app_perms "$W/appdump" > "$APP_PART/perms.txt"
  sig=$(app_signature "$W/appdump")
  flags=
  [ "$5" = 1 ] && flags=split
  [ "$6" = 1 ] && flags=${flags:+$flags,}debuggable
  on_disk=0
  for f in "$APP_PART"/apk/* "$APP_PART"/*.tar.gz "$APP_PART/perms.txt"; do
    [ -f "$f" ] && on_disk=$(app_add "$on_disk" "$(app_size "$f")")
  done
  {
    echo "id=$APP_BID"
    echo "package=$APP_PKG"
    echo "time=$(date +%s)"
    echo "uid=$1"
    echo "versionCode=$2"
    echo "versionName=$3"
    echo "installer=$4"
    echo "signatures=${sig:--}"
    echo "splits=$(awk -F / '{ printf "%s%s", (NR > 1 ? "," : ""), $NF }' "$W/apks")"
    echo "flags=${flags:--}"
    echo "gamefiles=$APP_GAMES"
    echo "apk_bytes=$abytes"
    echo "data_bytes=$dbytes"
    echo "ext_bytes=$ebytes"
    echo "bytes=$on_disk"
    echo "ext=$has_ext"
    echo "ctl=$VERSION"
    cat "$W/apklines"
  } > "$APP_PART/app.meta.tmp" && mv -f "$APP_PART/app.meta.tmp" "$APP_PART/app.meta" ||
    { app_fail "cannot write $DEST/_apps/$APP_PKG"; return 1; }
  if ! mv "$APP_PART" "$adir/$APP_BID" 2>/dev/null; then app_fail "cannot write $DEST/_apps/$APP_PKG"; return 1; fi
  APP_PART=
  app_prune "$APP_PKG"
  log "appbackup $APP_PKG id=$APP_BID bytes=$on_disk read=$APP_DONE gamefiles=$APP_GAMES ext=$has_ext"
  app_progress done "$APP_DONE" "$APP_TOTAL"
  say "appbackup: $APP_PKG backed up ($APP_BID, $on_disk bytes)"
  return 0
}
