# savescript_apprestore.sh - apprestore (#94): put a whole app backup back. savescript_ctl.sh
# sources it from cmd_apprestore (savescript_apps.sh), after savescript_appbackup.sh (the
# backup taken first, app_progress, app_apk_paths, app_signature, app_game_excludes),
# savescript_restore.sh (stop_package, app_uid) and savescript_transfer.sh (tr_free_kb).
# POSIX sh (dash, mksh, toybox).
#
# A backup sits on shared storage, where any app with storage access can change it, so
# nothing in it is trusted: the APKs and archives are copied into the private run folder
# first and checked there, the APKs against app.meta's sizes and hashes, the archives'
# members against the app's own folders (no "..", no member below a link, no hard links,
# devices or fifos). Owners and labels come from the fresh install, never from the archive.
#
# Order (nothing changes before step 5, and the app's data changes only in step 7):
#   1 check     the request, app.meta and the APK list; refuse ThorSM (in the request),
#               system apps, apps sharing their user id, and an installed app signed with
#               another key; free space for the private copies, the unpacked data and the
#               install
#   2 copy      the APKs and archives into the run folder; APK sizes and hashes checked
#   3 unpack    each archive into a folder next to the app's (/data/data/.<package>.unpack-<id>
#               and Android/data/.<package>.unpack-<id>: renames stay on one file system and
#               keep the folder's encryption), checked again on disk, then each part moved
#               to /<parent>/.<package>.restore-<id>
#   4 prebackup an installed app is backed up first, like appbackup (GAMEFILES from the
#               request), so the restore can be undone with that backup
#   5 install   the backup's APKs: pm install -r -d (one APK) or install-create, -write and
#               -commit (splits), with the backup's installer when it is installed. A
#               different signature or a refused downgrade stops here, data untouched
#   6 owners    the app is force-stopped; each staged folder gets the new install's uid
#               (Android/data gid 1078, obb 1079; cache and code_cache copied from the fresh
#               ones, uid+10000 and mode 2771), the live folder's mode and its SELinux label
#               (chcon -hR; Android/data's label carries the app's categories, so a missing
#               one is made from the private data's label; restorecon -R after the swap when
#               there is no label)
#   7 swap      for each folder: live -> .<package>.old-<id>, staged -> live. Any failure
#               swaps every folder back (rollback); a folder the backup doesn't have is left
#               as it is
#   8 perms     pm grant for each line of perms.txt (failures are logged, not fatal)
#   9 finish    with a GAMEFILES skip backup, the game installs it left out (APPEXCL) are
#               moved over from the old folders, then the old folders are deleted
# After a restore that worked, APP_KEEP is applied to the app's backups, sparing the one
# restored from and the one taken first (so up to APP_KEEP+2 can stay until the next
# appbackup). A failed restore deletes no backup.
#
# Leftovers of a stopped restore (a reboot) are cleaned at the next one: .unpack- and
# .restore- folders are deleted; an .old- folder goes back in place when the live one is
# missing, else it is deleted (its data is in the backup taken before that restore).
#
# Progress: savescript_app_progress.txt, as for appbackup, with command apprestore, the
# backup id being restored and phase check, copy, unpack, prebackup (the backup's own phase
# is the message), install, data, ext, perms, finish, then done or failed.
# Status: "apprestore: <package> restored from <id> (pre-restore backup <id|none>)[; ...]",
# exit 0. Failures write "apprestore failed: <reason>": exit 2 for a bad request or a backup
# that isn't there, 3 when the app is refused or another snapshot, restore or backup runs,
# 1 otherwise. Reasons that start with "signature-mismatch:" or "downgrade-refused:" are
# stable for ThorSM (Android refused the APK, nothing changed).

APR_DATA_GID=1078
APR_OBB_GID=1079

apr_fail() {
  log "error apprestore $APP_PKG: $1"
  app_progress failed "$APR_DONE" "$APR_TOTAL" "$1"
  say "apprestore failed: $1"
  return "${2:-1}"
}

# The folders a restore replaces, "<kind>\t<device path>": ce, de, ext (Android/data), obb.
apr_roots() {
  printf 'ce\t/data/data/%s\nde\t/data/user_de/0/%s\next\t/data/media/0/Android/data/%s\nobb\t/data/media/0/Android/obb/%s\n' \
    "$APP_PKG" "$APP_PKG" "$APP_PKG" "$APP_PKG"
}

# Host path of the folder named $2 (unpack|restore|old) beside device folder $1.
apr_side() { echo "$R${1%/*}/.$APP_PKG.$2-$APP_ID"; }

# "uid gid mode" of host path $1.
apr_stat() {
  case $STAT_KIND in
    c) stat -c '%u %g %a' "$1" 2>/dev/null ;;
    f) stat -f '%u %g %Lp' "$1" 2>/dev/null ;;
  esac
}

# Reads and checks app.meta and the APK list. -> M_* and $W/ar/apks ("<name>\t<bytes>\t<hash>").
apr_meta() {
  am=$W/ar/meta
  tr -d '\r' < "$APR_BK/app.meta" > "$am" 2>/dev/null || { WHY="cannot read app.meta"; return 1; }
  if [ "$(app_meta "$am" package)" != "$APP_PKG" ] || [ "$(app_meta "$am" id)" != "$APP_ID" ]; then
    WHY="app.meta names another app or backup"; return 1
  fi
  M_VC=$(app_meta "$am" versionCode); case $M_VC in ''|*[!0-9]*) M_VC= ;; esac
  M_INST=$(app_meta "$am" installer); app_valid_pkg "$M_INST" || M_INST=
  M_SIG=$(app_meta "$am" signatures); case $M_SIG in ''|*[!0-9a-fA-F,]*) M_SIG= ;; esac
  M_GAMES=$(app_meta "$am" gamefiles); [ "$M_GAMES" = keep ] || M_GAMES=skip
  M_BYTES=0
  for k in data_bytes ext_bytes; do
    v=$(app_meta "$am" $k); case $v in ''|*[!0-9]*) v=0 ;; esac
    M_BYTES=$(app_add "$M_BYTES" "$v")
  done
  sed -n 's/^apk=//p' "$am" > "$W/ar/apks"
  [ -s "$W/ar/apks" ] || { WHY="app.meta lists no APK"; return 1; }
  app_meta "$am" splits | tr ',' '\n' | LC_ALL=C sort > "$W/ar/splits"
  cut -f 1 "$W/ar/apks" | LC_ALL=C sort > "$W/ar/names"
  if ! cmp -s "$W/ar/splits" "$W/ar/names" || [ -n "$(uniq -d "$W/ar/names")" ]; then
    WHY="app.meta's APK list doesn't match its splits"; return 1
  fi
  while IFS="$TAB" read -r n b h; do
    case $n in ''|.*|*[!A-Za-z0-9._-]*) WHY="bad APK name in app.meta"; return 1 ;; *.apk) ;; *)
      WHY="bad APK name in app.meta"; return 1 ;; esac
    case $b in ''|*[!0-9]*) WHY="bad APK size in app.meta"; return 1 ;; esac
    [ -f "$APR_BK/apk/$n" ] && [ ! -L "$APR_BK/apk/$n" ] || { WHY="$n is missing"; return 1; }
  done < "$W/ar/apks"
  APR_ARCS=
  [ -f "$APR_BK/data.tar.gz" ] && [ ! -L "$APR_BK/data.tar.gz" ] && APR_ARCS=data
  if [ "$(app_meta "$am" ext)" = 1 ]; then
    [ -f "$APR_BK/ext.tar.gz" ] && [ ! -L "$APR_BK/ext.tar.gz" ] || { WHY="ext.tar.gz is missing"; return 1; }
    APR_ARCS="$APR_ARCS ext"
  fi
  return 0
}

# Refusals for an installed app (dumpsys in $W/appdump). -> 3 with WHY.
apr_refuse_installed() {
  pm list packages -3 2>/dev/null | tr -d '\r' | awk '{ sub(/^package:/, "", $1); print $1 }' > "$W/ar/user3"
  grep -qxF "$APP_PKG" "$W/ar/user3" || { WHY="$APP_PKG is a system app"; return 3; }
  IFS="$TAB" read -r duid vc vn inst code shared split debug <<EOF
$(app_fields "$APP_PKG" "$W/appdump")
EOF
  uid=$(app_uid "$APP_PKG"); case $uid in ''|*[!0-9]*) uid=$duid ;; esac
  others=$(pm list packages -3 -U 2>/dev/null | tr -d '\r' | awk -v p="$APP_PKG" -v u="uid:$uid" \
    '{ n = $1; sub(/^package:/, "", n); for (i = 2; i <= NF; i++) { x = $i; sub(/,.*/, "", x); if (x == u && n != p) c++ } } END { print c + 0 }')
  if [ "$shared" = 1 ] || [ "$others" != 0 ]; then
    WHY="$APP_PKG shares its user id with other apps, so it can't be restored on its own"; return 3
  fi
  sig=$(app_signature "$W/appdump")
  if [ -n "$sig" ] && [ -n "$M_SIG" ] && [ "$sig" != "$M_SIG" ]; then
    WHY="signature-mismatch: the installed $APP_PKG is signed with another key than the backup, nothing changed"; return 3
  fi
  return 0
}

# Moves .old- folders back or away and deletes .unpack- and .restore- folders of this app
# (any id) left by a restore that was stopped.
apr_leftovers() {
  apr_roots | while IFS="$TAB" read -r k p; do
    par=$R${p%/*}
    for d in "$par/.$APP_PKG.unpack-"* "$par/.$APP_PKG.restore-"*; do
      [ -e "$d" ] || [ -L "$d" ] || continue
      rm -rf "$d"; log "apprestore $APP_PKG removed a leftover ${d#"$R"}"
    done
    for d in "$par/.$APP_PKG.old-"*; do
      [ -e "$d" ] || [ -L "$d" ] || continue
      if [ "$APR_INST" = 1 ] && [ ! -e "$R$p" ] && [ ! -L "$R$p" ] && [ -d "$d" ] && [ ! -L "$d" ] &&
          mv "$d" "$R$p" 2>/dev/null; then
        log "apprestore $APP_PKG put ${d#"$R"} back in place"
      else
        rm -rf "$d"; log "apprestore $APP_PKG removed a leftover ${d#"$R"}"
      fi
    done
  done
}

# Copies the backup's APKs and archives into $W/ar and checks the APKs.
apr_copy() {
  mkdir -p "$W/ar/apk" || { WHY="cannot write $RUN"; return 1; }
  while IFS="$TAB" read -r n b h; do
    cp "$APR_BK/apk/$n" "$W/ar/apk/$n" 2>/dev/null || { WHY="cannot read $n"; return 1; }
    [ "$(app_size "$W/ar/apk/$n")" = "$b" ] || { WHY="$n is damaged (its size differs from app.meta)"; return 1; }
    if [ -n "$HASH" ] && [ ${#h} = "$HASH_LEN" ]; then
      [ "$(cd "$W/ar/apk" && $HASH "$n" 2>/dev/null | cut -c "1-$HASH_LEN")" = "$h" ] ||
        { WHY="$n is damaged (its checksum differs from app.meta)"; return 1; }
    else
      log "warn apprestore $APP_PKG $n checked by size only"
    fi
    APR_DONE=$(app_add "$APR_DONE" "$b"); app_progress copy "$APR_DONE" "$APR_TOTAL"
  done < "$W/ar/apks"
  for a in $APR_ARCS; do
    cp "$APR_BK/$a.tar.gz" "$W/ar/$a.tar.gz" 2>/dev/null || { WHY="cannot read $a.tar.gz"; return 1; }
    APR_DONE=$(app_add "$APR_DONE" "$(app_size "$W/ar/$a.tar.gz")"); app_progress copy "$APR_DONE" "$APR_TOTAL"
  done
  return 0
}

# The roots of archive part $1 (data|ext), relative, -> $W/ar/roots.
apr_part_roots() {
  apr_roots | awk -F '\t' -v k="$1" '(k == "data") == ($1 == "ce" || $1 == "de") { print substr($2, 2) }' > "$W/ar/roots"
}

# Member list of archive $1 (part $2): every member under a root, no "." or "..", no
# member below a link member, only files, folders and links (no hard links), and in the
# data folders no cache, code_cache or lib (the fresh install's are kept). -> WHY.
apr_check_members() {
  gzip -dc "$1" 2>/dev/null | tar -tf - > "$W/ar/mnames" 2>/dev/null || { WHY="cannot read $2.tar.gz"; return 1; }
  gzip -dc "$1" 2>/dev/null | tar -tvf - > "$W/ar/mtypes" 2>/dev/null || { WHY="cannot read $2.tar.gz"; return 1; }
  [ -s "$W/ar/mnames" ] || { WHY="$2.tar.gz is empty"; return 1; }
  WHY=$(awk -v kind="$2" '
    FILENAME == ARGV[1] { r[++n] = $0; next }
    FILENAME == ARGV[2] { ty[++nt] = substr($0, 1, 1)
      if (index($0, " link to ") || (index($0, " -> ") && ty[nt] != "l")) hl[nt] = 1; next }
    {
      i++; p = $0; sub(/\/+$/, "", p); nm[i] = p
      if (p == "" || p ~ /^\// || p ~ /(^|\/)\.\.?(\/|$)/) { print "unsafe member: " $0; bad = 1; exit }
      rr = ""
      for (k = 1; k <= n; k++) if (p == r[k] || index(p, r[k] "/") == 1) { rr = r[k]; break }
      if (rr == "") { print "member outside the app'"'"'s folders: " $0; bad = 1; exit }
      top = substr(p, length(rr) + 2); sub(/\/.*/, "", top)
      if (kind == "data" && (top == "cache" || top == "code_cache" || top == "lib")) { print "unexpected member: " $0; bad = 1; exit }
      c = ty[i]
      if ((c != "-" && c != "d" && c != "l") || hl[i]) { print "special file or hard link: " $0; bad = 1; exit }
      if (c == "l") { if (p == rr) { print "the app folder is a link: " $0; bad = 1; exit }; lk[p] = 1 }
    }
    END {
      if (bad) exit
      if (i != nt) { print "cannot read the member list"; exit }
      for (j = 1; j <= i; j++) { q = nm[j]; while (sub(/\/[^\/]*$/, "", q)) if (q in lk) { print "member below a link: " nm[j]; exit } }
    }' "$W/ar/roots" "$W/ar/mtypes" "$W/ar/mnames")
  [ -z "$WHY" ]
}

# Unpacks archive $1 into container $2 (host path), progress phase $3, this part's bytes $4.
apr_untar() {
  rm -f "$W/ar/tar.pid" "$W/ar/tar.rc" "$W/ar/gz.rc" "$W/ar/untar.end"
  ( umask 000
    { gzip -dc "$1" 2>/dev/null; echo $? > "$W/ar/gz.rc"; } |
      # A command run with & reads /dev/null unless its input is named: fd 3 is the pipe.
      ( exec 3<&0; cd "$2" && { tar $TAR_XOPTS -xf - 0<&3 2> "$W/ar/tar.err" & echo $! > "$W/ar/tar.pid"; wait $!; echo $? > "$W/ar/tar.rc"; } )
    : > "$W/ar/untar.end" ) &
  while [ ! -e "$W/ar/untar.end" ]; do
    tp=$(cat "$W/ar/tar.pid" 2>/dev/null)
    rc=$(awk '$1 == "rchar:" { print $2 }' "$R$PROC/${tp:-none}/io" 2>/dev/null)
    app_progress "$3" "$(awk -v b="$APR_DONE" -v r="${rc:-0}" -v p="$4" \
      'BEGIN { if (r !~ /^[0-9]+$/) r = 0; if (r > p) r = p; printf "%.0f\n", b + r }')" "$APR_TOTAL"
    sleep "$APP_POLL"
  done
  wait
  [ "$(cat "$W/ar/gz.rc" 2>/dev/null)" = 0 ] && [ "$(cat "$W/ar/tar.rc" 2>/dev/null)" = 0 ] && return 0
  WHY="cannot unpack ${1##*/}: $(head -n 1 "$W/ar/tar.err" 2>/dev/null)"
  return 1
}

# The unpacked tree in container $1 against $W/ar/roots: only files with one link,
# folders and links, each under a root or above one. Clears set-id bits on files.
apr_check_tree() {
  odd=$(cd "$1" && find . ! -type f ! -type d ! -type l | head -n 1)
  [ -z "$odd" ] || { WHY="special file: $odd"; return 1; }
  odd=$(cd "$1" && find . -type f -links +1 | head -n 1)
  [ -z "$odd" ] || { WHY="hard link: $odd"; return 1; }
  WHY=$( (cd "$1" && find .) | sed 's|^\./||; /^\.$/d' | awk 'NR == FNR { r[++n] = $0; next }
    { for (i = 1; i <= n; i++) if ($0 == r[i] || index($0, r[i] "/") == 1 || index(r[i], $0 "/") == 1) next
      print "outside the app'"'"'s folders: " $0; exit }' "$W/ar/roots" -)
  [ -z "$WHY" ] || return 1
  ( cd "$1" && find . -type f \( -perm -4000 -o -perm -2000 \) -exec chmod ug-s {} \; ) 2>/dev/null
  return 0
}

# Copies, checks and unpacks part $1 (data|ext), then moves each root to its .restore- folder.
apr_stage() {
  apr_part_roots "$1"
  apr_check_members "$W/ar/$1.tar.gz" "$1" || { WHY="unsafe backup ($WHY)"; return 1; }
  first=$(head -n 1 "$W/ar/roots")
  c=$(apr_side "/$first" unpack)
  rm -rf "$c"; mkdir -m 700 "$c" 2>/dev/null || { WHY="cannot write ${c#"$R"}"; return 1; }
  if [ "$1" = data ]; then pb=$(app_meta "$W/ar/meta" data_bytes); else pb=$(app_meta "$W/ar/meta" ext_bytes); fi
  case $pb in ''|*[!0-9]*) pb=0 ;; esac
  apr_untar "$W/ar/$1.tar.gz" "$c" unpack "$pb" || return 1
  rm -f "$W/ar/$1.tar.gz"
  apr_check_tree "$c" || { WHY="unsafe backup ($WHY)"; return 1; }
  APR_DONE=$(app_add "$APR_DONE" "$pb")
  staged=0
  while IFS= read -r rt; do
    [ -d "$c/$rt" ] && [ ! -L "$c/$rt" ] || continue
    staged=1
    x=$(apr_side "/$rt" restore)
    [ -d "${x%/*}" ] || { WHY="${x%/*} is missing"; WHY=${WHY#"$R"}; return 1; }
    rm -rf "$x"
    mv "$c/$rt" "$x" 2>/dev/null || { WHY="cannot move the unpacked /$rt into place"; return 1; }
  done < "$W/ar/roots"
  rm -rf "$c"
  [ $staged = 1 ] || { WHY="nothing could be unpacked from $1.tar.gz"; return 1; }
}

# The backup of the installed app before the restore (APP_PRE: its phases show as
# prebackup). -> APR_PRE.
apr_prebackup() {
  IFS="$TAB" read -r duid vc vn inst code shared split debug <<EOF
$(app_fields "$APP_PKG" "$W/appdump")
EOF
  app_apk_paths || { WHY="pm path gave no usable APK for $APP_PKG"; return 1; }
  # No pruning here: the backup being restored must stay. APP_KEEP is applied after the
  # restore works, sparing that backup and this one.
  keep=$APP_KEEP; APP_KEEP=1000000; APP_PRE=1
  app_backup_body "$APR_UID" "$vc" "$vn" "$inst" "$split" "$debug"
  prc=$?
  APP_KEEP=$keep; APP_PRE=
  [ -n "$APP_PART" ] && rm -rf "$APP_PART"; APP_PART=
  if [ $prc != 0 ]; then
    WHY=$(tail -n 1 "$LOG" 2>/dev/null | sed -n 's/^.* error appbackup [^:]*: //p')
    return 1
  fi
  APR_PRE=$APP_BID; APP_BID=
}

# pm output $1 -> 0 success, else WHY and 3 (refused by Android) or 1.
apr_pm_ok() {
  case $1 in *Success*) return 0 ;; esac
  code=$(printf '%s\n' "$1" | sed -n 's/.*\(INSTALL_[A-Z_]*\).*/\1/p' | head -n 1)
  case $code in
    INSTALL_FAILED_UPDATE_INCOMPATIBLE|INSTALL_FAILED_SHARED_USER_INCOMPATIBLE|INSTALL_PARSE_FAILED_INCONSISTENT_CERTIFICATES)
      WHY="signature-mismatch: Android refused the backup's APK, the installed app is signed with another key ($code), nothing changed"; return 3 ;;
    INSTALL_FAILED_VERSION_DOWNGRADE)
      WHY="downgrade-refused: Android won't put back an older version over the installed one ($code), nothing changed"; return 3 ;;
  esac
  WHY="pm could not install the backup's APK (${code:-$(printf '%s' "$1" | tr '\n' ' ' | cut -c 1-120)}), nothing changed"
  return 1
}

# Installs the APKs in $W/ar/apk. -> 0, 1 or 3 with WHY.
apr_install() {
  set -- -r -d
  if [ -n "$M_INST" ]; then
    if not_installed "$M_INST"; then log "warn apprestore $APP_PKG installer $M_INST is not installed, installing without it"
    else set -- "$@" -i "$M_INST"; fi
  fi
  ad=${W#"$R"}/ar/apk
  if [ "$(wc -l < "$W/ar/apks" | tr -d ' ')" = 1 ]; then
    out=$(pm install "$@" "$ad/$(cut -f 1 "$W/ar/apks")" 2>&1)
    apr_pm_ok "$out"; return
  fi
  total=$(awk -F '\t' '{ s += $2 } END { printf "%.0f\n", s }' "$W/ar/apks")
  out=$(pm install-create "$@" -S "$total" 2>&1)
  sid=$(printf '%s\n' "$out" | sed -n 's/.*\[\([0-9][0-9]*\)\].*/\1/p' | head -n 1)
  [ -n "$sid" ] || { apr_pm_ok "$out"; return; }
  while IFS="$TAB" read -r n b h; do
    out=$(pm install-write -S "$b" "$sid" "$n" "$ad/$n" 2>&1)
    apr_pm_ok "$out" || { arc=$?; pm install-abandon "$sid" > /dev/null 2>&1; return $arc; }
  done < "$W/ar/apks"
  out=$(pm install-commit "$sid" 2>&1)
  apr_pm_ok "$out" || { arc=$?; pm install-abandon "$sid" > /dev/null 2>&1; return $arc; }
}

# The empty cache and code_cache of live folder $1 (host) recreated in staged folder $2.
apr_cache_dirs() {
  for cd_ in cache code_cache; do
    [ -d "$1/$cd_" ] && [ ! -L "$1/$cd_" ] || continue
    set -- "$1" "$2" $(apr_stat "$1/$cd_")
    [ $# = 5 ] || set -- "$1" "$2" "$APR_UID" $((APR_UID + 10000)) 2771
    mkdir "$2/$cd_" 2>/dev/null && chown "$3:$4" "$2/$cd_" && chmod "$5" "$2/$cd_" || return 1
  done
  if [ -L "$1/lib" ] && t=$(readlink "$1/lib"); then ln -s "$t" "$2/lib" && chown -h "$APR_UID:$APR_UID" "$2/lib"; fi
  return 0
}

# Owner, mode and label for the staged folder of root $1 (kind) at device path $2.
apr_owners() {
  x=$(apr_side "$2" restore)
  [ -d "$x" ] || return 0
  lv=$R$2; gid=$APR_UID; mode=; lab=
  case $1 in ext) gid=$APR_DATA_GID; mode=2770 ;; obb) gid=$APR_OBB_GID; mode=2770 ;; esac
  set -- "$1" "$2"
  if [ -d "$lv" ] && [ ! -L "$lv" ]; then
    set -- "$1" "$2" $(apr_stat "$lv")
    if [ $# = 5 ] && [ "$3" = "$APR_UID" ]; then
      gid=$4; mode=$5; lab=$(label_of "$lv")
    fi
  fi
  case $1 in
    ce|de) [ -n "$mode" ] || mode=700; [ -n "$lab" ] || lab=$APR_CE_LABEL ;;
    *) [ -n "$lab" ] || case $APR_CE_LABEL in
         *:app_data_file:s0*) lab=$(printf '%s\n' "$APR_CE_LABEL" | sed 's/:app_data_file:/:media_rw_data_file:/') ;;
       esac ;;
  esac
  chown -hR "$APR_UID:$gid" "$x" 2>/dev/null || { WHY="cannot set the owner of ${x#"$R"}"; return 1; }
  chmod "$mode" "$x" 2>/dev/null || { WHY="cannot set the mode of ${x#"$R"}"; return 1; }
  case $1 in ce|de) apr_cache_dirs "$lv" "$x" || { WHY="cannot make the cache folders in ${x#"$R"}"; return 1; } ;; esac
  if [ "$APR_LTOOL" = chcon ] && [ -n "$lab" ]; then
    chcon -hR "$lab" "$x" 2>/dev/null || { WHY="cannot label ${x#"$R"}"; return 1; }
  elif [ "$APR_LTOOL" != none ]; then
    printf '%s\n' "$2" >> "$W/ar/relabel"
  fi
  return 0
}

# Swaps each staged folder in. -> $W/ar/swapped "<device path>\t<had a live one 0|1>".
apr_swap() {
  : > "$W/ar/swapped"
  while IFS="$TAB" read -r k p; do
    x=$(apr_side "$p" restore); o=$(apr_side "$p" old)
    [ -d "$x" ] || continue
    had=0
    if [ -e "$R$p" ] || [ -L "$R$p" ]; then
      [ -L "$R$p" ] && { WHY="$p is a link"; return 1; }
      rm -rf "$o"
      mv "$R$p" "$o" 2>/dev/null || { WHY="cannot move $p aside"; return 1; }
      had=1
    fi
    if ! mv "$x" "$R$p" 2>/dev/null; then
      [ $had = 1 ] && mv "$o" "$R$p" 2>/dev/null
      WHY="cannot move the restored $p into place"; return 1
    fi
    printf '%s\t%s\n' "$p" "$had" >> "$W/ar/swapped"
  done < "$W/ar/rootlist"
  # restorecon needs the final path (the label depends on it).
  [ -f "$W/ar/relabel" ] || return 0
  while IFS= read -r p; do
    restorecon -R -D "$R$p" 2>/dev/null || restorecon -R "$R$p" 2>/dev/null || { WHY="cannot label $p"; return 1; }
  done < "$W/ar/relabel"
}

# Puts every swapped folder back as it was. -> 0 when all went back.
apr_rollback() {
  [ -s "$W/ar/swapped" ] || return 0
  rbad=0
  awk '{ l[NR] = $0 } END { for (i = NR; i > 0; i--) print l[i] }' "$W/ar/swapped" > "$W/ar/swapped.r"
  while IFS="$TAB" read -r p had; do
    x=$(apr_side "$p" restore); o=$(apr_side "$p" old)
    rm -rf "$x"
    mv "$R$p" "$x" 2>/dev/null || { rbad=1; continue; }
    [ "$had" = 1 ] && { mv "$o" "$R$p" 2>/dev/null || rbad=1; }
  done < "$W/ar/swapped.r"
  : > "$W/ar/swapped"
  return $rbad
}

# Grants the permissions in perms.txt. -> APR_PERMS_BAD.
apr_perms() {
  APR_PERMS_OK=0; APR_PERMS_BAD=0
  [ -f "$APR_BK/perms.txt" ] && [ ! -L "$APR_BK/perms.txt" ] || return 0
  tr -d '\r' < "$APR_BK/perms.txt" | cut -f 1 > "$W/ar/perms"
  while IFS= read -r pm_; do
    case $pm_ in ''|*[!A-Za-z0-9._]*) continue ;; esac
    if pm grant "$APP_PKG" "$pm_" > /dev/null 2>&1; then APR_PERMS_OK=$((APR_PERMS_OK + 1))
    else APR_PERMS_BAD=$((APR_PERMS_BAD + 1)); log "warn apprestore $APP_PKG could not grant $pm_"; fi
  done < "$W/ar/perms"
}

# GAMEFILES skip backups: the game installs they left out are moved from the old folders
# into the restored ones (same place, when its folder is there and the backup has none).
# -> APR_KEEP_OLD=1 when one could not be moved (the old folder then stays).
apr_carry_games() {
  APR_CARRIED=0; APR_KEEP_OLD=0
  [ "$M_GAMES" = skip ] || return 0
  while IFS="$TAB" read -r p had; do
    [ "$had" = 1 ] || continue
    case $p in /data/data/*) kd=data ;; /data/media/0/Android/data/*) kd=ext ;; *) continue ;; esac
    o=$(apr_side "$p" old); od=${o#"$R"}
    : > "$W/excl"
    app_game_excludes "$kd" "$od"
    sed 's/\\\(.\)/\1/g' "$W/excl" > "$W/ar/carry"
    : > "$W/excl"
    while IFS= read -r g; do
      rel=${g#"${od#/}"/}
      [ "$rel" != "$g" ] && [ -n "$rel" ] || continue
      [ -e "$R$p/$rel" ] || [ -L "$R$p/$rel" ] && continue
      case $rel in */*) up=${rel%/*} ;; *) up= ;; esac
      [ -z "$up" ] || { [ -d "$R$p/$up" ] && no_link_on_path "${p#/}/$up"; } || continue
      if mv "$R/$g" "$R$p/$rel" 2>/dev/null; then APR_CARRIED=$((APR_CARRIED + 1))
      else APR_KEEP_OLD=1; log "warn apprestore $APP_PKG could not keep /$g"; fi
    done < "$W/ar/carry"
  done < "$W/ar/swapped"
}

# Deletes this restore's .unpack- and .restore- folders.
apr_clean() {
  while IFS="$TAB" read -r k p; do
    rm -rf "$(apr_side "$p" unpack)" "$(apr_side "$p" restore)"
  done < "$W/ar/rootlist"
}

# -> 0 restored, 1 failed, 2 no such backup, 3 refused or busy.
app_restore() {
  APP_CMD=apprestore; APP_RID=$APP_ID; APP_PRE=; APP_BID=; APP_PART=
  APR_DONE=0; APR_TOTAL=0; APR_PRE=none
  APR_BK=$R$DEST/_apps/$APP_PKG/$APP_ID
  mkdir -p "$W/ar" || { say "apprestore failed: cannot write $RUN"; return 1; }
  apr_roots > "$W/ar/rootlist"
  app_progress check 0 0
  if ! app_id_ok "$APP_ID" || [ -L "$R$DEST/_apps" ] || [ -L "$R$DEST/_apps/$APP_PKG" ] || [ -L "$APR_BK" ] ||
      [ ! -d "$APR_BK" ] || [ ! -f "$APR_BK/app.meta" ]; then
    apr_fail "no backup $APP_ID of $APP_PKG" 2; return
  fi
  apr_meta || { apr_fail "unusable backup: $WHY, nothing changed"; return; }
  if ! lock_snap; then apr_fail "a snapshot, restore or backup is in progress" 3; return; fi
  app_restore_body
  rc=$?
  [ $rc = 0 ] || apr_clean
  [ -n "$APP_PART" ] && rm -rf "$APP_PART"
  unlock_snap
  return $rc
}

app_restore_body() {
  APR_INST=0
  not_installed "$APP_PKG" || APR_INST=1
  if [ $APR_INST = 1 ]; then
    dumpsys package "$APP_PKG" > "$W/appdump" 2>/dev/null
    apr_refuse_installed; r=$?
    [ $r = 0 ] || { apr_fail "$WHY" $r; return; }
  fi
  apr_leftovers
  abytes=$(awk -F '\t' '{ s += $2 } END { printf "%.0f\n", s }' "$W/ar/apks")
  arcs=0
  for a in $APR_ARCS; do arcs=$(app_add "$arcs" "$(app_size "$APR_BK/$a.tar.gz")"); done
  APR_TOTAL=$(app_add "$(app_add "$abytes" "$arcs")" "$M_BYTES")
  # Private copies, the unpacked data and the installed APKs, with 64 MB to spare.
  kb=$(tr_free_kb "$R/data/data")
  if [ -n "$kb" ] && ! awk -v kb="$kb" -v b="$(app_add "$APR_TOTAL" "$abytes")" 'BEGIN { exit !(kb >= b / 1024 + 65536) }'; then
    apr_fail "not enough free space on /data (needs $(app_add "$APR_TOTAL" "$abytes") bytes and 64 MB to spare), nothing changed"; return
  fi

  app_progress copy 0 "$APR_TOTAL"
  apr_copy || { apr_fail "$WHY, nothing changed"; return; }
  for a in $APR_ARCS; do
    apr_stage "$a" || { apr_fail "$WHY, nothing changed"; return; }
  done

  if [ $APR_INST = 1 ]; then
    APR_UID=$(app_uid "$APP_PKG")
    case $APR_UID in ''|*[!0-9]*) apr_fail "cannot read the app's user from /data/data/$APP_PKG, nothing changed"; return ;; esac
    app_progress prebackup 0 0
    apr_prebackup || { apr_fail "the backup before the restore failed${WHY:+ ($WHY)}, nothing changed"; return; }
  fi

  app_progress install "$APR_DONE" "$APR_TOTAL"
  apr_install; r=$?
  [ $r = 0 ] || { apr_fail "$WHY" $r; return; }
  log "apprestore $APP_PKG installed $(wc -l < "$W/ar/apks" | tr -d ' ') APKs"
  dumpsys package "$APP_PKG" > "$W/appdump" 2>/dev/null
  IFS="$TAB" read -r duid vc vn inst code shared split debug <<EOF
$(app_fields "$APP_PKG" "$W/appdump")
EOF
  kept="the backup's APK is installed, the app's data is unchanged"
  [ "$APR_PRE" = none ] || kept="$kept; pre-restore backup $APR_PRE has the app from before"
  if [ -n "$M_VC" ] && [ "$vc" != "$M_VC" ]; then
    apr_fail "the installed version is ${vc:-unknown}, not the backup's $M_VC; $kept"; return
  fi
  if [ "$shared" = 1 ]; then apr_fail "$APP_PKG shares its user id with other apps; $kept" 3; return; fi
  APR_UID=$(app_uid "$APP_PKG")
  case $APR_UID in ''|*[!0-9]*) APR_UID=$duid ;; esac
  case $APR_UID in ''|*[!0-9]*) apr_fail "cannot read the app's user after the install; $kept"; return ;; esac
  if [ "$APR_UID" -lt "${SB_APP_UID_MIN:-10000}" ]; then apr_fail "$APP_PKG has a system user id ($APR_UID); $kept" 3; return; fi
  if ! stop_package "$APP_PKG" "$APR_UID"; then apr_fail "$APP_PKG did not stop${WHY:+ ($WHY)}; $kept"; return; fi

  app_progress data "$APR_DONE" "$APR_TOTAL"
  APR_CE_LABEL=$(label_of "$R/data/data/$APP_PKG")
  if command -v chcon > /dev/null 2>&1; then APR_LTOOL=chcon
  elif command -v restorecon > /dev/null 2>&1; then APR_LTOOL=restorecon
  else APR_LTOOL=none; log "warn apprestore $APP_PKG no chcon or restorecon, labels not set"; fi
  [ -n "$APR_CE_LABEL" ] || [ "$APR_LTOOL" != chcon ] || APR_LTOOL=restorecon
  rm -f "$W/ar/relabel"
  while IFS="$TAB" read -r k p; do
    [ "$k" = ext ] && app_progress ext "$APR_DONE" "$APR_TOTAL"
    apr_owners "$k" "$p" || { apr_fail "$WHY; $kept"; return; }
  done < "$W/ar/rootlist"
  if ! apr_swap; then
    why=$WHY
    if apr_rollback; then apr_fail "$why, every folder was put back; $kept"
    else apr_fail "$why, and a folder could not be put back: look for .$APP_PKG.old-$APP_ID folders"; fi
    return
  fi

  app_progress perms "$APR_DONE" "$APR_TOTAL"
  apr_perms
  app_progress finish "$APR_DONE" "$APR_TOTAL"
  apr_carry_games
  while IFS="$TAB" read -r p had; do
    [ "$had" = 1 ] && [ "$APR_KEEP_OLD" = 0 ] && rm -rf "$(apr_side "$p" old)"
  done < "$W/ar/swapped"
  apr_clean
  if [ "$APR_PRE" = none ]; then app_prune "$APP_PKG" "$APP_ID"; else app_prune "$APP_PKG" "$APP_ID" "$APR_PRE"; fi
  extra=
  [ "$APR_PERMS_BAD" = 0 ] || extra="; $APR_PERMS_BAD permissions could not be granted again"
  [ "$APR_CARRIED" = 0 ] || extra="$extra; kept $APR_CARRIED installed game folders"
  [ "$APR_KEEP_OLD" = 0 ] || extra="$extra; some game files stayed in the .$APP_PKG.old-$APP_ID folders"
  log "apprestore $APP_PKG id=$APP_ID pre=$APR_PRE uid=$APR_UID perms=$APR_PERMS_OK/$((APR_PERMS_OK + APR_PERMS_BAD)) games=$APR_CARRIED"
  app_progress done "$APR_TOTAL" "$APR_TOTAL"
  say "apprestore: $APP_PKG restored from $APP_ID (pre-restore backup $APR_PRE)$extra"
  return 0
}
