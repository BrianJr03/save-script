# savescript_apps.sh - whole app backups (#88): the app list, and the appbackup and
# apprestore commands. Sourced by savescript_ctl.sh, which has the config, the tools
# (detect_tools), the log and the status file. POSIX sh (dash, mksh, toybox).
#
#   applist            write savescript_apps.txt: the user apps (pm list packages -3)
#   appbackup request  back up the app named in savescript_app_request.txt
#                      (savescript_appbackup.sh)
#   apprestore request put an app backup back (savescript_apprestore.sh)
# list (savescript_ctl.sh) adds one APP line per app backup (app_list_lines).
#
# savescript_apps.txt (next to savescript_ctl.sh, a temp file then a rename) is tab
# separated, one record per line:
#   APPS  <unix time> <savescript version>                                   (first line)
#   APP   <package> <uid> <versionCode> <versionName> <installer> <apk bytes>
#         <data bytes> <cache bytes> <flags>
# One APP line per user app, sorted by package. A value SaveScript can't read is "-".
# installer is the package that installed the app (com.android.vending for Play), which a
# restore reinstalls it with. apk bytes is the size of the app's APK files. data bytes
# (cache included) and cache bytes are the system's last storage count (dumpsys
# diskstats), which can be a day old. versionName has its tabs turned into spaces. flags is
# a comma separated list, or "-":
#   thorsm      ThorSM itself: listed, but never backed up or restored
#   shared_uid  the app shares its user id with other apps (sharedUserId); a restore
#               can't give it back its own files safely
#   split       installed from more than one APK (split APKs)
#   debuggable  a debuggable app (pm install -d can downgrade it)
# Fields may be added at the end of a line; readers ignore the ones they don't know.
# Labels are not listed: Android's shell tools don't print them.
#
# savescript_app_request.txt (next to savescript_ctl.sh) names what appbackup and
# apprestore work on, so a caller that only passes plain words (ThorSM) can name any app.
# Tab separated, CR at line ends ignored, unknown lines skipped, the first line of a key
# wins:
#   APP       <package>                     (both)
#   ID        <backup id>                   (apprestore: which backup to put back)
#   GAMEFILES <skip|keep>                   (appbackup and the backup apprestore takes
#                                            first, optional, default skip: the game
#                                            installs inside an app's data, such as Steam
#                                            libraries and Wine game files in GameHub Lite
#                                            or GameNative; no effect on other apps)
# Android/data and obb are always backed up.
# It sits on shared storage, so it is checked like any argument.
#
# App backups go to $DEST/_apps/<package>/<id>/ (layout at the top of
# savescript_appbackup.sh); APP_KEEP (default 3) is how many are kept per app.

APPSF=$HERE/savescript_apps.txt
APP_REQ=$HERE/savescript_app_request.txt
APP_KEEP=$(conf_int APP_KEEP 3)

# True when $1 is a package name.
app_valid_pkg() {
  case $1 in ''|.*|*.|*..*|*[!A-Za-z0-9._]*) return 1 ;; esac
  return 0
}

# True when package $1 is ThorSM (release or debug build).
app_is_thorsm() {
  case $1 in jr.brian.thorsm|jr.brian.thorsm.*) return 0 ;; esac
  return 1
}

# The fields of package $1 from its dumpsys block (from dumpsys, or from file $2 that
# holds its output), tab separated: uid, versionCode, versionName, installer, codePath
# ("-" when empty), then shared user, split and debuggable (0|1).
app_fields() {
  { if [ -n "$2" ]; then cat "$2"; else dumpsys package "$1" 2>/dev/null; fi; } | tr -d '\r' | awk -v p="$1" '
    function val(s) { sub(/^[ \t]+/, "", s); sub(/^[^=]*=/, "", s); return s }
    function first(k, v) { if (!(k in f)) f[k] = v }
    !inb { if (index($0, "  Package [" p "]") == 1) inb = 1; next }
    NF { match($0, /^ */); if (RLENGTH < 4) exit }
    $1 ~ /^userId=/ { first("uid", val($1)) }
    $1 ~ /^versionCode=/ { first("vc", val($1)) }
    /^ +versionName=/ { first("vn", val($0)) }
    $1 ~ /^installerPackageName=/ { first("inst", val($1)) }
    $1 ~ /^codePath=/ { first("code", val($0)) }
    $1 ~ /^sharedUser=/ { first("shared", 1) }
    /^ +splits=\[/ { first("split", index($0, ",") ? 1 : 0) }
    /^ +(pkg)?[Ff]lags=\[/ && / DEBUGGABLE / { first("debug", 1) }
    END {
      if (f["inst"] == "null") f["inst"] = ""
      gsub(/\t/, " ", f["vn"])
      # "-" for an empty value: tab is IFS white space, so read would merge empty fields.
      n = split("uid vc vn inst code", k, " ")
      for (i = 1; i <= n; i++) if (f[k[i]] == "") f[k[i]] = "-"
      printf "%s\t%s\t%s\t%s\t%s\t%d\t%d\t%d\n", f["uid"], f["vc"], f["vn"], f["inst"], f["code"],
        f["shared"], f["split"], f["debug"]
    }'
}

# Total size of the APK files in device folder $1, or nothing.
app_apk_bytes() {
  case $1 in /data/app/?*|/mnt/expand/?*) ;; *) return 0 ;; esac
  case $1 in *'/../'*|*/..) return 0 ;; esac
  ad=$R$1
  set --
  for a in "$ad"/*.apk; do [ -f "$a" ] && set -- "$@" "$a"; done
  [ $# -gt 0 ] || return 0
  case $STAT_KIND in
    c) stat -c %s "$@" 2>/dev/null ;;
    f) stat -f %z "$@" 2>/dev/null ;;
    *) for a; do wc -c < "$a"; done 2>/dev/null ;;
  esac | awk '{ s += $1; n++ } END { if (n) print s }'
}

# dumpsys diskstats -> $W/appsizes, lines "<package>\t<data bytes>\t<cache bytes>".
app_sizes() {
  dumpsys diskstats 2>/dev/null | tr -d '\r' | awk '
    function arr(s, a,  n) { sub(/^[^[]*\[/, "", s); sub(/\].*$/, "", s); gsub(/"/, "", s); return split(s, a, ",") }
    /^Package Names: \[/ { np = arr($0, pn) }
    /^App Data Sizes: \[/ { arr($0, ds) }
    /^Cache Sizes: \[/ { arr($0, cs) }
    END {
      for (i = 1; i <= np; i++) {
        d = ds[i]; c = cs[i]; if (d !~ /^[0-9]+$/) d = "-"; if (c !~ /^[0-9]+$/) c = "-"
        print pn[i] "\t" d "\t" c
      }
    }' > "$W/appsizes"
}

# -> 0 written, 1 failed.
cmd_applist() {
  out=$(pm list packages -3 -U 2>/dev/null)
  if [ $? != 0 ] || [ -z "$out" ]; then
    log "error applist pm list packages failed"; say "applist failed: pm could not list the apps"; return 1
  fi
  printf '%s\n' "$out" | tr -d '\r' | awk '
    /^package:/ { p = $1; sub(/^package:/, "", p); u = "-"
      for (i = 2; i <= NF; i++) if ($i ~ /^uid:/) { u = substr($i, 5); sub(/,.*/, "", u) }
      print p "\t" u }' | LC_ALL=C sort -u > "$W/apppkgs"
  app_sizes
  : > "$W/apps"
  while IFS="$TAB" read -r pkg luid; do
    if ! app_valid_pkg "$pkg"; then log "skip applist bad package name"; continue; fi
    IFS="$TAB" read -r uid vc vn inst code shared split debug <<EOF
$(app_fields "$pkg")
EOF
    case $luid in ''|*[!0-9]*) ;; *) uid=$luid ;; esac
    bytes=$(app_apk_bytes "$code")
    sizes=$(awk -F '\t' -v p="$pkg" '$1 == p { print $2 "\t" $3; exit }' "$W/appsizes")
    flags=
    app_is_thorsm "$pkg" && flags=thorsm
    [ "$shared" = 1 ] && flags=${flags:+$flags,}shared_uid
    [ "$split" = 1 ] && flags=${flags:+$flags,}split
    [ "$debug" = 1 ] && flags=${flags:+$flags,}debuggable
    case $uid in ''|*[!0-9]*) uid=- ;; esac
    case $vc in ''|*[!0-9]*) vc=- ;; esac
    printf 'APP\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$pkg" "$uid" "$vc" "${vn:--}" "${inst:--}" "${bytes:--}" \
      "${sizes:--$TAB-}" "${flags:--}" >> "$W/apps"
  done < "$W/apppkgs"
  # Two packages with one uid share it even when dumpsys didn't say so.
  awk -F '\t' -v OFS='\t' 'NR == FNR { if ($3 != "-") n[$3]++; next }
    $3 != "-" && n[$3] > 1 && ("," $10 ",") !~ /,shared_uid,/ { $10 = ($10 == "-" ? "" : $10 ",") "shared_uid" }
    { print }' "$W/apps" "$W/apps" > "$W/apps.f"
  if ! { printf 'APPS\t%s\t%s\n' "$(date +%s)" "$VERSION"; cat "$W/apps.f"; } > "$APPSF.tmp" 2>/dev/null ||
      ! mv -f "$APPSF.tmp" "$APPSF" 2>/dev/null; then
    rm -f "$APPSF.tmp" 2>/dev/null
    say "applist failed: cannot write $APPSF"
    return 1
  fi
  say "applist written to $APPSF (apps: $(wc -l < "$W/apps.f" | tr -d ' '))"
}

# $1 command (appbackup|apprestore). Reads savescript_app_request.txt into APP_PKG, APP_ID
# and APP_GAMES. -> 0 usable, 2 refused (status line written).
app_request() {
  ac=$1
  if ! tr -d '\r' < "$APP_REQ" > "$W/appreq" 2>/dev/null; then
    say "$ac failed: cannot read $APP_REQ"; return 2
  fi
  arq() { awk -F '\t' -v k="$1" '$1 == k { print $2; exit }' "$W/appreq"; }
  APP_PKG=$(arq APP); APP_ID=$(arq ID); APP_GAMES=$(arq GAMEFILES)
  if ! app_valid_pkg "$APP_PKG"; then say "$ac failed: the request names no valid package"; return 2; fi
  if app_is_thorsm "$APP_PKG"; then say "$ac failed: ThorSM can't back up or restore itself"; return 2; fi
  case ${APP_GAMES:-skip} in skip|keep) APP_GAMES=${APP_GAMES:-skip} ;; *)
    say "$ac failed: GAMEFILES must be skip or keep"; return 2 ;; esac
  if [ "$ac" = apprestore ] && ! valid_id "$APP_ID"; then
    say "$ac failed: the request names no valid backup id"; return 2
  fi
  return 0
}

# appbackup and apprestore: only "request" is accepted.
# appbackup -> 0 backed up, 1 failed, 2 bad arguments or request, 3 refused or busy.
cmd_appbackup() {
  app_args appbackup "$@" || return 2
  PROG_SUBJ=$APP_PKG
  need_lib savescript_appbackup.sh appbackup || return 1
  app_backup
}

# apprestore -> 0 restored, 1 failed, 2 bad arguments, request or backup id, 3 refused or
# busy (savescript_apprestore.sh).
cmd_apprestore() {
  app_args apprestore "$@" || return 2
  PROG_SUBJ=$APP_PKG
  need_lib savescript_appbackup.sh apprestore && need_lib savescript_apprestore.sh apprestore || return 1
  app_restore
}

app_args() {
  if [ "$2" != request ] || [ $# -gt 2 ]; then say "$1 failed: use $1 request"; return 2; fi
  app_request "$1"
}

# ---- app backups on DEST ----

# An app backup id: YYYY-MM-DD_HHMMSS (snap_id_ok's plain form).
app_id_ok() {
  case $1 in [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]_[0-9][0-9][0-9][0-9][0-9][0-9]) return 0 ;; esac
  return 1
}

# Value of key $2 in app backup meta file $1.
app_meta() { sed -n "s/^$2=//p" "$1" 2>/dev/null | head -n 1 | tr -d '\r'; }

# The finished backup ids of package $1 (a folder with an app.meta), oldest first.
app_ids() {
  for d in "$R$DEST/_apps/$1"/*; do
    [ -d "$d" ] && [ ! -L "$d" ] && [ -f "$d/app.meta" ] && app_id_ok "${d##*/}" && printf '%s\n' "${d##*/}"
  done | LC_ALL=C sort
}

# APP lines for list: APP <package> <id> <unix time> <bytes> <versionName> <flags>.
app_list_lines() {
  for pd in "$R$DEST/_apps"/*; do
    pk=${pd##*/}
    [ -d "$pd" ] && [ ! -L "$pd" ] && app_valid_pkg "$pk" || continue
    app_ids "$pk" | while IFS= read -r id; do
      m=$pd/$id/app.meta
      awk -v pk="$pk" -v id="$id" '
        { i = index($0, "="); if (i && !(substr($0, 1, i - 1) in v)) v[substr($0, 1, i - 1)] = substr($0, i + 1) }
        END {
          t = v["time"]; b = v["bytes"]; ver = v["versionName"]; fl = v["flags"]
          if (t !~ /^[0-9]+$/) t = 0; if (b !~ /^[0-9]+$/) b = 0
          gsub(/[ \t]/, "_", ver); if (ver == "") ver = "-"; if (fl !~ /^[a-z_,]+$/) fl = "-"
          print "APP " pk " " id " " t " " b " " ver " " fl
        }' "$m"
    done
  done
}

# Keeps the newest APP_KEEP (at least 1) backups of package $1 and deletes the others,
# except the ids given after it (apprestore spares the backup it restored from and the one
# it took first, so up to APP_KEEP+2 can stay). Leftover <id>.part folders (a backup that
# was stopped) go too. -> PRUNED
app_prune() {
  PRUNED=0
  ak=$APP_KEEP; [ "$ak" -ge 1 ] 2>/dev/null || ak=1
  for d in "$R$DEST/_apps/$1"/*.part; do
    [ -d "$d" ] && [ ! -L "$d" ] && app_id_ok "$(basename "$d" .part)" && rm -rf "$d"
  done
  app_ids "$1" > "$W/apids"
  n=$(wc -l < "$W/apids" | tr -d ' ')
  ap_pkg=$1; shift
  head -n "$(( n > ak ? n - ak : 0 ))" "$W/apids" | while IFS= read -r id; do
    case " $* " in *" $id "*) continue ;; esac
    app_id_ok "$id" && rm -rf "$R$DEST/_apps/$ap_pkg/$id" && echo "$id"
  done > "$W/apdel"
  PRUNED=$(wc -l < "$W/apdel" | tr -d ' ')
  [ $PRUNED = 0 ] || log "prune _apps/$ap_pkg removed=$PRUNED"
}
