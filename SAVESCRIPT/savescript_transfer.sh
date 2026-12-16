# savescript_transfer.sh - export a snapshot to one file and import it on another device
# (#78). savescript_ctl.sh sources it after savescript_restore.sh and savescript_games.sh
# and uses their helpers (stage_snapshot, check_manifest, check_tree, check_types,
# restore_roots, pc_units, pc_skips, meta_field, games_switch_name, games_clean_name).
# POSIX sh (mksh, dash).
#
#   export <emu> <snapshot id>
#   export request
#   import <file> [plan] [as=<emu>] [profile=<user id>]
#          <file> is a device path in internal storage (/sdcard/..., /storage/emulated/0/...)
#          or on an SD card (/storage/<uuid>/...)
#   import request [plan]
#
# "export" writes <shared storage>/Download/SaveScript-export/<emu>_<id>.savescript.tar
# (a temp name, then a rename; exporting the same snapshot again replaces it): a plain
# tar of savescript_export.txt, <id>.tar.gz and <id>.meta. savescript_export.txt is tab
# separated:
#   EXPORT    <format, 1> <savescript version> <unix time>
#   EMU       <emu id> <package> <app versionName or ->
#   SNAPSHOT  <snapshot id> <bytes of the .tar.gz>
#   SPEC      <saves spec> <states spec>      (the exporting device's EMU_ line, for "as")
#
# "import" adds the snapshot in such a file to this device's backups in DEST/<emu>/ as
# <id>-imported, or, when that id is taken, <id>-imported2, <id>-imported3, ... (the
# first free one). A snapshot id that already ends in -imported or -imported<n> drops
# that first, so an imported snapshot exported again never becomes
# <id>-imported-imported. Its .meta has reason=imported (the exporter's reason is
# dropped), import=<exporter's emu> <package> <snapshot id> <exporting version>, and id,
# emu, package and bytes for this device. It never restores: "restore" does that, with all
# its checks. The file must be in internal storage or on an SD card; it is copied to the
# private run folder first and trusted no more than a snapshot (members, names, types,
# manifest hashes). The snapshot must land in this device's save folders of the target
# emulator (the exporter's id, or "as"). Paths are rewritten here, at import, so the new
# snapshot is an ordinary one for restore, move, list and prune (which never deletes it:
# its id isn't a dated one):
#   - as=<emu> an app whose EMU_ line is the same but for its package (Eden -> Eden
#     Nightly, PPSSPP Gold -> PPSSPP): each path part that is the exporter's package
#     becomes this app's. PC apps (@wine_saves) never map: a PC game goes to another app
#     with "move". The native Switch ports (@nxnative_saves) map only between the Switch 2
#     ports in TR_NX2_PKGS (Banana Native and Asterwake, which keep the same files for a
#     title id); Peanuts (Switch 1) and any other one only as the same app.
#   - Eden-family Switch saves (a saves path ending in nand/user/save): the profile user id
#     in nand/user/save/0000000000000000/<user id>/ becomes this device's. With several
#     profiles one must be chosen (profile=). The device's profiles are the ones in
#     nand/system/save/8000000000000010/su/avators/profiles.dat, or without it the
#     non-zero user id folders there. profiles.dat (yuzu's layout, checked on the Thor):
#     16 header bytes, then 8 entries of 0xC8 bytes: the uuid, then the name at 0x28,
#     32 bytes UTF-8; the folder is the uuid's high 8 bytes then its low 8 bytes, each
#     little endian, in capital hex.
#
# "import request" reads savescript_import_request.txt (tab separated, CR ignored,
# unknown lines skipped):
#   FILE     <path of the .savescript.tar>
#   AS       <emu id>          (optional)
#   PROFILE  <Eden user id>    (optional)
# "export request" reads savescript_export_request.txt: SRC <emu> <snapshot id>.
#
# savescript_transfer.txt (next to savescript_ctl.sh, a temp file then a rename), tab
# separated, in this order:
#   TRANSFER  <unix time> <savescript version> <export|import> <plan|done|failed>
#   FILE      <device path of the export file> <bytes>               (export done)
#   FILE      <the file as given>        (import: always, first, so an answer matches its request)
#   SRC       <emu> <package> <snapshot id> <snapshot unix time> <exporting version>
#   TARGET    <emu id> <ok|needs-as|refused>  each emulator here that could take it, and
#             the one asked for (refused when it can't, or when Android doesn't list its
#             app as installed: pm path)
#   PROFILE   <user id> <name or ->            each profile of an Eden-family target
#   GAME      <key> <name or ->                each game in the snapshot (the snapshot's
#             games= list; title ids for Switch saves; game keys for PC saves)
#   NEW       <emu> <new snapshot id>          (import done)
#   ERROR     <code> <message>
# A plan writes state plan and changes nothing; when the import would be refused, it
# still lists what it found and ends with ERROR. A profile never changes a plan: without
# one, a plan for several profiles checks the whole file and ends with needs-profile. A failed run lists what it found before
# the error. Codes:
#   bad-args       missing or bad arguments or request file
#   busy           a snapshot, restore or move is in progress
#   not-found      no such snapshot (export) or file (import)
#   bad-snapshot   the snapshot has no .tar.gz (a folder snapshot can't be exported)
#   no-tar         tar or gzip is missing
#   no-space       not enough free space
#   write-failed   writing the file or the new snapshot failed
#   bad-file       not a SaveScript export, or unsafe (links, odd names, files outside
#                  save folders, cut short)
#   bad-header     the header can't be read
#   newer-format   made by a newer SaveScript
#   damaged        the snapshot doesn't match its manifest
#   no-target      no emulator here can take it (or "as" names one that isn't set up or
#                  whose app isn't installed)
#   needs-as       the exporter's emulator isn't set up or installed here, a related one
#                  is: give as=
#   app-mismatch   the emulator asked for can't take this app's saves
#   paths-differ   the files are not in the target's save folders on this device
#   needs-profile  the Eden-family target has several profiles: give profile=
#   no-profile     the Eden-family target has no profile yet
#   bad-profile    profile= names no profile of the target
#   profile-clash  two of the snapshot's profiles have the same file
#   exists         this snapshot is already imported (same files)
#
# Restore of an imported PC snapshot (GameHub Lite, GameNative) whose container isn't on
# this device refuses before anything changes, with the status line
#   restore failed: needs-move: the container of <key> is gone (<container>), nothing changed
# needs-move is a stable code: the save goes into another container with "move".

XFERF=$HERE/savescript_transfer.txt
EXPORT_REQ=$HERE/savescript_export_request.txt
IMPORT_REQ=$HERE/savescript_import_request.txt
EXPORT_DIR=/sdcard/Download/SaveScript-export
TR_FORMAT=1
TR_ZERO16=0000000000000000
TR_NL='
'

tr_refuse() { TR_CODE=$1; TR_MSG=$2; return 1; }

# A deferred refusal: the first one wins, the run goes on listing what it finds.
tr_defer() { [ -n "$TR_CODE" ] || { TR_CODE=$1; TR_MSG=$2; }; return 0; }

# One record: its fields, tab between.
tr_rec() {
  tro=$1; shift
  for a; do tro="$tro$TAB$a"; done
  printf '%s\n' "$tro" >> "$W/trout"
}

# Writes savescript_transfer.txt: kind $1, state $2.
tr_write() {
  { printf 'TRANSFER\t%s\t%s\t%s\t%s\n' "$(date +%s)" "$VERSION" "$1" "$2"; cat "$W/trout"
    [ -z "$TR_CODE" ] || printf 'ERROR\t%s\t%s\n' "$TR_CODE" "$TR_MSG"
  } > "$XFERF.tmp" 2>/dev/null && mv -f "$XFERF.tmp" "$XFERF" 2>/dev/null
}

tr_fail() {
  log "error $1 $TR_CODE: $TR_MSG"
  tr_write "$1" failed
  say "$1 failed: $TR_MSG"
}

# Field $3 of the first line of request file $1 whose first field is $2.
tr_rq() { awk -F '\t' -v k="$2" -v f="$3" '$1 == k { print $f; exit }' "$1"; }

# Free KB in folder $1 (host path), or nothing when df can't tell.
tr_free_kb() {
  df -k "$1" 2>/dev/null | awk 'NR > 1 { a = (NF >= 6) ? $4 : (NF == 5 ? $3 : "") } END { if (a ~ /^[0-9]+$/) print a }'
}

# True when folder $1 (host path) has room for the sum of the byte counts after it and a
# margin. The math is in awk: mksh's integers are 32-bit, and snapshots pass 2 GB (#99).
tr_room() {
  kb=$(tr_free_kb "$1"); shift
  [ -z "$kb" ] || awk -v kb="$kb" -v b="$*" 'BEGIN { n = split(b, a, " "); for (i = 1; i <= n; i++) s += a[i]; exit !(kb + 0 >= s / 1024 + 256) }'
}

# The paths in the manifest of .meta $1, one per line.
tr_paths() {
  meta_manifest "$1" | awk '{ p = $0; for (i = 0; i < 6; i++) p = substr(p, index(p, "\t") + 1); if (p != "") print p }'
}

# ---- export ----

cmd_export() {
  : > "$W/trout"; TR_CODE=; TR_MSG=
  if [ "$1" = request ]; then
    if ! tr -d '\r' < "$EXPORT_REQ" > "$W/exreq" 2>/dev/null; then
      tr_refuse bad-args "cannot read $EXPORT_REQ"; tr_fail export; return 2
    fi
    set -- "$(tr_rq "$W/exreq" SRC 2)" "$(tr_rq "$W/exreq" SRC 3)"
  fi
  if ! valid_id "$1" || ! valid_id "$2"; then
    tr_refuse bad-args "give an emulator id and a snapshot id"; tr_fail export; return 2
  fi
  PROG_SUBJ=$1; PROG_ID=$2
  if ! lock_snap; then tr_refuse busy "a snapshot or restore is in progress"; tr_fail export; return 1; fi
  tr_export "$1" "$2"
  trc=$?
  unlock_snap
  if [ $trc != 0 ]; then tr_fail export; return 1; fi
  log "export $1 $2 file=$TR_NAME bytes=$TR_BYTES"
  tr_write export done
  say "export: $1 $2 written to $EXPORT_DIR/$TR_NAME"
}

tr_export() {
  rd=$R$DEST/$1; meta=$rd/$2.meta
  [ -f "$meta" ] && [ ! -L "$meta" ] || { tr_refuse not-found "no snapshot $2 of $1"; return; }
  if [ "$(meta_field "$meta" format)" != tgz ] || [ ! -f "$rd/$2.tar.gz" ] || [ -L "$rd/$2.tar.gz" ]; then
    tr_refuse bad-snapshot "snapshot $2 has no .tar.gz archive"; return
  fi
  [ "$HAS_TAR" = 1 ] || { tr_refuse no-tar "tar is missing"; return; }
  X=$W/exp
  rm -rf "$X"; mkdir -p "$X" || { tr_refuse write-failed "cannot write $RUN"; return; }
  prog_run read "$(prog_size "$rd/$2.tar.gz")" cp "$rd/$2.tar.gz" "$X/$2.tar.gz" && cp "$meta" "$X/$2.meta" 2>/dev/null ||
    { tr_refuse write-failed "cannot read snapshot $2"; return; }
  pkg=$(meta_field "$X/$2.meta" package); [ -n "$pkg" ] || pkg=-
  aver=$(meta_field "$X/$2.meta" version); [ -n "$aver" ] || aver=-
  ss=-; st=-
  emu_spec "$1" && { ss=$SAVES_SPEC; st=$STATES_SPEC; }
  bytes=$(wc -c < "$X/$2.tar.gz" | tr -d ' ')
  {
    printf 'EXPORT\t%s\t%s\t%s\n' "$TR_FORMAT" "$VERSION" "$(date +%s)"
    printf 'EMU\t%s\t%s\t%s\n' "$1" "$pkg" "$aver"
    printf 'SNAPSHOT\t%s\t%s\n' "$2" "$bytes"
    printf 'SPEC\t%s\t%s\n' "$ss" "$st"
  } > "$X/savescript_export.txt"
  od=$R$EXPORT_DIR
  mkdir -p "$od" 2>/dev/null && [ -d "$od" ] || { tr_refuse write-failed "cannot write $EXPORT_DIR"; return; }
  tr_room "$od" "$bytes" "$(wc -c < "$X/$2.meta" | tr -d ' ')" 10240 || { tr_refuse no-space "not enough free space in $EXPORT_DIR"; return; }
  TR_NAME=$1_$2.savescript.tar
  part=$od/.$TR_NAME.partial
  rm -f "$part"
  if ! prog_run write "$bytes" tar -cf "$part" -C "$X" savescript_export.txt "$2.tar.gz" "$2.meta" || ! mv -f "$part" "$od/$TR_NAME"; then
    rm -f "$part"; tr_refuse write-failed "cannot write $EXPORT_DIR/$TR_NAME"; return
  fi
  TR_BYTES=$(wc -c < "$od/$TR_NAME" | tr -d ' ')
  tr_rec FILE "$EXPORT_DIR/$TR_NAME" "$TR_BYTES"
}

# ---- import ----

cmd_import() {
  : > "$W/trout"; TR_CODE=; TR_MSG=; TR_MODE=run; TR_AS=; TR_PROF=
  for a in "$@"; do [ "$a" = plan ] && prog_off; done
  if [ "$1" = request ]; then
    case $2 in ''|plan) ;; *) tr_refuse bad-args "unknown option '$2'"; tr_fail import; return 2 ;; esac
    if ! tr -d '\r' < "$IMPORT_REQ" > "$W/imreq" 2>/dev/null; then
      tr_refuse bad-args "cannot read $IMPORT_REQ"; tr_fail import; return 2
    fi
    TR_AS=$(tr_rq "$W/imreq" AS 2); TR_PROF=$(tr_rq "$W/imreq" PROFILE 2)
    set -- "$(tr_rq "$W/imreq" FILE 2)" $2
  fi
  TR_FILE=$1
  [ $# -gt 0 ] && shift
  for a in "$@"; do
    case $a in
      plan) TR_MODE=plan ;;
      as=*) TR_AS=${a#as=} ;;
      profile=*) TR_PROF=${a#profile=} ;;
      *) tr_refuse bad-args "unknown option '$a'"; tr_fail import; return 2 ;;
    esac
  done
  [ -n "$TR_FILE" ] || { tr_refuse bad-args "give the file to import"; tr_fail import; return 2; }
  case $TR_FILE in *"$TAB"*|*"$TR_NL"*) TR_FILE=$(printf '%s' "$TR_FILE" | tr '\t\n' '  ') ;; esac
  tr_rec FILE "$TR_FILE"
  if [ -n "$TR_AS" ] && ! valid_id "$TR_AS"; then tr_refuse bad-args "'$TR_AS' is not an emulator id"; tr_fail import; return 2; fi
  if [ -n "$TR_PROF" ]; then
    case $TR_PROF in *[!0-9A-Fa-f]*) TR_PROF=x ;; esac
    [ ${#TR_PROF} = 32 ] || { tr_refuse bad-profile "'$TR_PROF' is not a profile user id"; tr_fail import; return 2; }
    TR_PROF=$(printf '%s\n' "$TR_PROF" | tr abcdef ABCDEF)
  fi
  PROG_SUBJ=${TR_AS:--}
  if ! lock_snap; then tr_refuse busy "a snapshot or restore is in progress"; tr_fail import; return 1; fi
  tr_import
  trc=$?
  rm -rf "$R$RUN/stage.$$" "$R$RUN/xfer.$$"
  unlock_snap
  if [ "$TR_MODE" = plan ]; then
    tr_write import plan
    if [ $trc = 0 ]; then say "import plan written to $XFERF"; else say "import plan written to $XFERF (refused: $TR_MSG)"; fi
    return $trc
  fi
  [ $trc = 0 ] || { tr_fail import; return 1; }
  log "import $TR_SEMU $TR_SID -> $TR_TGT $TR_NID as=${TR_AS:--} profile=${TR_UID:--} rewrite=$TR_RW"
  tr_write import done
  say "import: $TR_SID of $TR_SEMU added to $TR_TGT as $TR_NID (not restored)"
}

# Header field $2 of record $1.
tr_hf() { awk -F '\t' -v k="$1" -v f="$2" '$1 == k { print $f; exit }' "$W/imp/hdr"; }

tr_import() {
  # The file: a plain file in internal storage or on an SD card, copied in first.
  f=$(read_path "$TR_FILE")
  case $f in /*) ;; *) tr_refuse bad-args "give the file's full path"; return ;; esac
  case /$f/ in */../*|*/./*) tr_refuse bad-args "give the file's full path"; return ;; esac
  case $f in *.savescript.tar) ;; *) tr_refuse bad-file "not a .savescript.tar file"; return ;; esac
  [ -f "$R$f" ] && [ ! -L "$R$f" ] || { tr_refuse not-found "no file $TR_FILE"; return; }
  if ! ap=$(real_path "$f") || ! path_allowed "$ap" -; then
    tr_refuse bad-file "only a file in internal storage or on an SD card can be imported"; return
  fi
  [ "$HAS_TAR" = 1 ] && [ "$HAS_GZIP" = 1 ] || { tr_refuse no-tar "tar or gzip is missing"; return; }
  I=$W/imp
  rm -rf "$I"; mkdir -p "$I/x" || { tr_refuse write-failed "cannot write $RUN"; return; }
  prog_run read "$(prog_size "$R$f")" cp "$R$f" "$I/file.tar" || { tr_refuse not-found "cannot read $TR_FILE"; return; }
  tar -tf "$I/file.tar" > "$I/list" 2>/dev/null && tar -tvf "$I/file.tar" > "$I/vlist" 2>/dev/null ||
    { tr_refuse bad-file "not a SaveScript export"; return; }
  check_types "$I/vlist" || { tr_refuse bad-file "$WHY"; return; }
  if grep -v '^[A-Za-z0-9._-]*$' "$I/list" | grep -q . || grep -qx '\.\{0,2\}' "$I/list"; then
    tr_refuse bad-file "not a SaveScript export"; return
  fi
  prog_run unpack "$(prog_size "$I/file.tar")" tar $TAR_XOPTS -xf "$I/file.tar" -C "$I/x" || { tr_refuse bad-file "cannot unpack $TR_FILE"; return; }
  rm -f "$I/file.tar"
  [ -f "$I/x/savescript_export.txt" ] && tr -d '\r' < "$I/x/savescript_export.txt" > "$I/hdr" 2>/dev/null ||
    { tr_refuse bad-file "not a SaveScript export"; return; }

  # The header.
  fmt=$(tr_hf EXPORT 2)
  case $fmt in ''|*[!0-9]*) tr_refuse bad-header "the file's header can't be read"; return ;; esac
  TR_SVER=$(tr_hf EXPORT 3); [ -n "$TR_SVER" ] || TR_SVER=-
  [ "$fmt" -le $TR_FORMAT ] || { tr_refuse newer-format "made by a newer SaveScript ($TR_SVER): update SaveScript"; return; }
  TR_SEMU=$(tr_hf EMU 2); spkg=$(tr_hf EMU 3); TR_SID=$(tr_hf SNAPSHOT 2); sbytes=$(tr_hf SNAPSHOT 3)
  sspec=$(tr_hf SPEC 2); sstspec=$(tr_hf SPEC 3)
  valid_id "$TR_SEMU" && valid_id "$TR_SID" || { tr_refuse bad-header "the file's header can't be read"; return; }
  case $spkg in ''|*[!A-Za-z0-9._]*) tr_refuse bad-header "the file's header can't be read"; return ;; esac
  case $sbytes in ''|*[!0-9]*) tr_refuse bad-header "the file's header can't be read"; return ;; esac
  case $sspec in *"$TAB"*|*'|'*) sspec= ;; esac
  printf '%s\n' "$TR_SID.meta" "$TR_SID.tar.gz" savescript_export.txt | LC_ALL=C sort > "$I/want"
  LC_ALL=C sort "$I/list" | cmp -s - "$I/want" || { tr_refuse bad-file "the file holds other files than a snapshot"; return; }
  meta=$I/x/$TR_SID.meta
  [ "$(wc -c < "$I/x/$TR_SID.tar.gz" | tr -d ' ')" = "$sbytes" ] || { tr_refuse bad-file "the snapshot in the file is cut short"; return; }
  if [ "$(meta_field "$meta" id)" != "$TR_SID" ] || [ "$(meta_field "$meta" emu)" != "$TR_SEMU" ] ||
     [ "$(meta_field "$meta" package)" != "$spkg" ] || [ "$(meta_field "$meta" format)" != tgz ]; then
    tr_refuse bad-file "the snapshot's details don't match the file's header"; return
  fi
  stime=$(meta_field "$meta" time); case $stime in ''|*[!0-9]*) stime=0 ;; esac
  tr_rec SRC "$TR_SEMU" "$spkg" "$TR_SID" "$stime" "$TR_SVER"
  # Paths in the snapshot: relative, without "." or ".." parts, no tab (the manifest's too).
  gzip -dc "$I/x/$TR_SID.tar.gz" 2>/dev/null | tar -tf - > "$I/names" 2>/dev/null || { tr_refuse bad-file "cannot unpack the snapshot"; return; }
  tr_paths "$meta" > "$I/mpaths"
  if cat "$I/names" "$I/mpaths" | grep -q -e '^/' -e '\(^\|/\)\.\.\{0,1\}\(/\|$\)' -e "$TAB"; then
    tr_refuse bad-file "a path in the snapshot is not allowed"; return
  fi

  # The target, then (Switch) the profile and the games: choices are refused after all
  # three are listed, so a plan shows what to pick.
  TR_TGT=${TR_AS:-$TR_SEMU}; PROG_SUBJ=$TR_TGT; PROG_ID=$TR_SID
  tr_targets
  if [ -z "$TR_CODE" ]; then
    emu_spec "$TR_TGT"; TPKG=$PKG; TSAVES=$SAVES_SPEC
    tr_profile
  fi
  tr_games
  # A plan still checks the file when only the profile is missing (ThorSM sends PROFILE
  # with the run only); any other choice stops here.
  case $TR_MODE:$TR_CODE in
    *:) ;;
    plan:needs-profile|plan:no-profile|plan:bad-profile) trc0=$TR_CODE; trm0=$TR_MSG; TR_UID=
      tr_check && tr_rewrite && { TR_CODE=$trc0; TR_MSG=$trm0; }; return 1 ;;
    *) return 1 ;;
  esac

  tr_check || return
  tr_rewrite || return
  tr_exists || return
  [ "$TR_MODE" = plan ] && return 0
  tr_add
}

# Spec $1 with each path part that is package $2 put as %P.
tr_norm() {
  printf '%s\n' "$1" | awk -v p="$2" '{ n = split($0, a, "/"); o = ""
    for (i = 1; i <= n; i++) { if (a[i] == p) a[i] = "%P"; o = o (i > 1 ? "/" : "") a[i] }
    print o }'
}

# The Switch 2 ports whose saves go into each other (see the top).
TR_NX2_PKGS="dev.bananative.android dev.asterwake.android"

# True when package $1 is in TR_NX2_PKGS.
tr_nx2() { case " $TR_NX2_PKGS " in *" $1 "*) return 0 ;; esac; return 1; }

# True when emulator $1 here can take the snapshot: the exporter's app under its id, or
# an app whose EMU_ line is the exporter's but for the package. PC apps only as the same
# app; native Switch ports as the same app or between the TR_NX2_PKGS ports.
tr_related() {
  emu_spec "$1" || return 1
  # The same app under the same id: its folders may be set up differently here, which the
  # check of the files against this device's save folders finds (paths-differ).
  [ "$1" = "$TR_SEMU" ] && [ "$PKG" = "$spkg" ] && return 0
  if [ -n "$sspec" ]; then
    [ "$(tr_norm "$SAVES_SPEC|$STATES_SPEC" "$PKG")" = "$(tr_norm "$sspec|$sstspec" "$spkg")" ] || return 1
  else
    [ "$1" = "$TR_SEMU" ] || return 1
  fi
  [ "$PKG" = "$spkg" ] && return 0
  case $SAVES_SPEC in
    @wine_saves) return 1 ;;
    @nxnative_saves) tr_nx2 "$PKG" && tr_nx2 "$spkg" || return 1 ;;
  esac
  return 0
}

# TARGET lines, and a deferred refusal when TR_TGT can't take it.
tr_targets() {
  defined_emus > "$W/tdef"
  grep -qxF -- "$TR_TGT" "$W/tdef" || printf '%s\n' "$TR_TGT" >> "$W/tdef"
  tst=none
  while IFS= read -r e; do
    gone=0
    if tr_related "$e"; then
      # An app that isn't installed has no save folders to restore into.
      if not_installed "$PKG"; then s=refused; gone=1
      elif [ "$e" = "$TR_TGT" ]; then s=ok; else s=needs-as; fi
    elif [ "$e" = "$TR_TGT" ] && emu_spec "$e"; then s=refused
    else continue
    fi
    tr_rec TARGET "$e" "$s"
    if [ "$e" = "$TR_TGT" ]; then
      if [ $gone = 1 ]; then tst=gone; tgpkg=$PKG; else tst=$s; fi
    fi
  done < "$W/tdef"
  case $tst in
    ok) ;;
    gone)
      if [ -n "$TR_AS" ]; then tr_defer no-target "$TR_AS ($tgpkg) isn't installed on this device"
      elif grep -q "${TAB}needs-as\$" "$W/trout"; then tr_defer needs-as "$TR_SEMU ($tgpkg) isn't installed here: pick the app to add it to"
      else tr_defer no-target "$TR_SEMU ($tgpkg) isn't installed on this device: install it, then import again"
      fi ;;
    refused)
      case $sspec in
        @wine_saves) tr_defer app-mismatch "a PC save goes to another app with move: import it as $TR_SEMU first" ;;
        *) tr_defer app-mismatch "$TR_TGT can't take saves of $TR_SEMU ($spkg)" ;;
      esac ;;
    *)
      if [ -n "$TR_AS" ]; then tr_defer no-target "this device has no $TR_AS set up"
      elif grep -q "${TAB}needs-as\$" "$W/trout"; then tr_defer needs-as "$TR_SEMU isn't set up here: pick the app to add it to"
      else tr_defer no-target "no app here can take saves of $TR_SEMU ($spkg)"
      fi ;;
  esac
}

# The profiles of the Eden-family save folder $1 (device path) -> $W/tprof, lines
# "<user id>\t<name or ->", sorted. profiles.dat, when it lists any profile, is the list:
# a user id folder it doesn't have is a leftover (the Thor has
# BD07E2CF83793323AB00000000000000 beside its one profile, 08C5103E910BEEBD07E2CF83793323AB).
# Without profiles.dat, the non-zero user id folders are the profiles.
tr_profiles() {
  : > "$W/tprof.dirs"; : > "$W/tprof.dat"
  for d in "$R$1/$TR_ZERO16"/*; do
    [ -d "$d" ] && [ ! -L "$d" ] || continue
    n=${d##*/}
    case $n in *[!0-9A-Fa-f]*) continue ;; esac
    [ ${#n} = 32 ] || continue
    case $n in *[!0]*) ;; *) continue ;; esac
    printf '%s\t-\n' "$(printf '%s\n' "$n" | tr abcdef ABCDEF)" >> "$W/tprof.dirs"
  done
  pf=$R${1%/user/save}/system/save/8000000000000010/su/avators/profiles.dat
  if [ -f "$pf" ] && [ ! -L "$pf" ]; then
    od -An -v -tu1 -N 1616 "$pf" 2>/dev/null | awk "$GAMES_ENC"'
      function hx(p, i,  s) { s = ""; for (i = 7; i >= 0; i--) s = s sprintf("%02X", b[p + i]); return s }
      END {
        if (n < 1616) exit
        for (e = 0; e < 8; e++) {
          p = 16 + e * 200; z = 1
          for (i = 0; i < 16; i++) if (b[p + i] != 0) z = 0
          if (z) continue
          s = ""
          for (i = 40; i < 72 && b[p + i] != 0; i++) { c = b[p + i]; s = s ((c < 32 || c == 127) ? " " : (c < 128) ? ch(c) : o(c)) }
          print hx(p + 8) hx(p) "\t" s
        }
      }' | while IFS="$TAB" read -r u fm; do
        nm=$(games_clean_name "$(games_print "$fm")")
        printf '%s\t%s\n' "$u" "${nm:--}"
      done >> "$W/tprof.dat"
  fi
  if [ -s "$W/tprof.dat" ]; then tps=$W/tprof.dat; else tps=$W/tprof.dirs; fi
  awk -F '\t' '!s[$1]++' "$tps" | LC_ALL=C sort > "$W/tprof"
}

# Eden family: PROFILE lines, the profile to write the snapshot's user saves to -> TR_UID
# (empty: nothing to rewrite), the snapshot's user ids -> $W/suids.
tr_profile() {
  TR_UID=
  : > "$W/suids"
  case $TSAVES in */nand/user/save) ;; *) return 0 ;; esac
  troot=$(read_path "$TSAVES")
  tr_profiles "$troot"
  while IFS="$TAB" read -r u nm; do tr_rec PROFILE "$u" "$nm"; done < "$W/tprof"
  awk -F '/' -v z="$TR_ZERO16" '{ for (i = 5; i <= NF; i++)
      if ($(i - 4) == "nand" && $(i - 3) == "user" && $(i - 2) == "save" && $(i - 1) == z) {
        u = toupper($i); if (length(u) == 32 && u ~ /^[0-9A-F]+$/ && u !~ /^0+$/) print u } }' "$W/imp/mpaths" |
    LC_ALL=C sort -u > "$W/suids"
  [ -s "$W/suids" ] || return 0
  np=$(wc -l < "$W/tprof" | tr -d ' ')
  if [ -n "$TR_PROF" ]; then
    grep -q "^$TR_PROF$TAB" "$W/tprof" || { tr_defer bad-profile "$TR_TGT has no profile $TR_PROF"; return 0; }
    TR_UID=$TR_PROF
  elif [ "$np" = 1 ]; then
    TR_UID=$(cut -f 1 "$W/tprof")
  elif [ "$np" = 0 ]; then
    tr_defer no-profile "$TR_TGT has no profile yet: start a game in it once, then import again"
  else
    tr_defer needs-profile "$TR_TGT has $np profiles: pick the one to add the saves to"
  fi
  return 0
}

# GAME lines.
tr_games() {
  case $sspec in
    */nand/user/save)
      awk -F '/' '{ for (i = 4; i <= NF - 3; i++)
          if ($i == "nand" && $(i + 1) == "user" && $(i + 2) == "save" && i + 5 <= NF) {
            t = $(i + 5); if (length(t) == 16 && toupper(t) ~ /^[0-9A-F]+$/ && !s[t]++) print t; break } }' "$W/imp/mpaths" |
        while IFS= read -r t; do
          nm=$(games_switch_name "$t" 2>/dev/null)
          nm=$(games_clean_name "$nm")
          tr_rec GAME "$t" "${nm:--}"
        done ;;
    @wine_saves)
      PKG=$spkg; pc_skip_reset
      pc_units "$W/imp/x/$TR_SID.meta" > /dev/null 2>&1
      awk -F '\t' '$1 == "u" && !s[$4]++ { print $4 }' "$W/pcu" 2>/dev/null | while IFS= read -r k; do
        tr_rec GAME "$k" "${k##*/}"
      done ;;
    *)
      g=$(meta_field "$W/imp/x/$TR_SID.meta" games)
      [ "$g" = '*' ] || printf '%s\n' "$g" | tr '|' '\n' | while IFS= read -r k; do
        [ -n "$k" ] && tr_rec GAME "$k" -
      done ;;
  esac
  return 0
}

# Unpacks and checks the snapshot privately against the target's save folders (in the
# exporter's names: its package) and its manifest. -> SRC, $W/roots.dst.
tr_check() {
  prog check 0 0 -
  meta=$W/imp/x/$TR_SID.meta
  emu_spec "$TR_TGT"
  sstates=$(meta_field "$meta" states); [ "$sstates" = 1 ] || sstates=0
  TR_PC=0
  if [ "$SAVES_SPEC" = @wine_saves ]; then
    TR_PC=1; PC_LOOSE=1; pc_skip_reset
    pc_units "$meta"
    case $? in 0) ;; *) tr_refuse bad-file "${WHY%, nothing changed}"; return ;; esac
    awk -F '\t' '$1 == "u" { print substr($3, 2) }' "$W/pcu" | LC_ALL=C sort -u > "$W/roots"
    awk -F '\t' '$1 == "r" && !s[$3]++ { print $3 }' "$W/pcu" > "$W/pcskipk"
    pc_skips "$meta"
    cp "$W/roots" "$W/roots.dst"
  else
    restore_roots "$TR_TGT" "$sstates" "$meta"
    case $? in
      0) ;;
      1) tr_refuse bad-file "$WHY"; return ;;
      *) tr_refuse no-target "$TR_TGT has no save folders on this device"; return ;;
    esac
    cp "$W/roots" "$W/roots.dst"
    awk -v sp="$spkg" -v dp="$TPKG" '{ n = split($0, a, "/"); o = ""
      for (i = 1; i <= n; i++) { if (a[i] == dp) a[i] = sp; o = o (i > 1 ? "/" : "") a[i] }
      print o }' "$W/roots.dst" > "$W/roots"
  fi
  stage_snapshot "$W/imp/x" "$TR_SID" tgz
  case $? in
    0) ;;
    1) case $WHY in
         *"outside the save folders"*) tr_refuse paths-differ "the files are not in $TR_TGT's save folders on this device (${WHY#*: })" ;;
         *) tr_refuse bad-file "$WHY" ;;
       esac; return ;;
    *) tr_refuse bad-file "$WHY"; return ;;
  esac
  check_manifest "$meta" || { tr_refuse damaged "snapshot damaged ($WHY)"; return; }
  return 0
}

# The path rewrite (see the top): rw(p) of a path relative to the root.
TR_RW_AWK='function rw(p,  n, a, i, o) {
    n = split(p, a, "/"); o = ""
    for (i = 1; i <= n; i++) {
      if (sp != dp && a[i] == sp) a[i] = dp
      else if (uid != "" && i > 4 && a[i - 4] == "nand" && a[i - 3] == "user" && a[i - 2] == "save" &&
               a[i - 1] == z && length(a[i]) == 32 && toupper(a[i]) ~ /^[0-9A-F]+$/ && a[i] !~ /^0+$/) a[i] = uid
      o = o (i > 1 ? "/" : "") a[i]
    }
    return o
  }'

# Puts the staged tree at this device's paths when the package or the profile differs ->
# TR_RW (0|1), SRC, $W/newmf (the manifest at the new paths).
tr_rewrite() {
  meta=$W/imp/x/$TR_SID.meta
  TR_RW=0
  [ "$TPKG" != "$spkg" ] && TR_RW=1
  [ -n "$TR_UID" ] && grep -vqxF -- "$TR_UID" "$W/suids" && TR_RW=1
  if [ $TR_RW = 0 ]; then meta_manifest "$meta" > "$W/newmf"; return 0; fi
  prog rewrite 0 0 -
  meta_manifest "$meta" | awk -v sp="$spkg" -v dp="$TPKG" -v uid="$TR_UID" -v z="$TR_ZERO16" "$TR_RW_AWK"'
    { p = $0; for (i = 0; i < 6; i++) p = substr(p, index(p, "\t") + 1)
      print substr($0, 1, length($0) - length(p)) rw(p) }' | LC_ALL=C sort -u -t "$TAB" -k7 > "$W/newmf"
  ( cd "$SRC" && find . -type f ) | sed 's|^\./||' | awk -v sp="$spkg" -v dp="$TPKG" -v uid="$TR_UID" -v z="$TR_ZERO16" \
    "$TR_RW_AWK"'{ print rw($0) }' | LC_ALL=C sort | uniq -d > "$W/clash"
  [ -s "$W/clash" ] && { tr_refuse profile-clash "two profiles in the snapshot have $(head -n 1 "$W/clash")"; return; }
  XT=$R$RUN/xfer.$$
  rm -rf "$XT"; mkdir -p "$XT" || { tr_refuse write-failed "cannot write $RUN"; return; }
  ( cd "$SRC" && find . ) | sed 's|^\./||; /^\.$/d' | awk -v sp="$spkg" -v dp="$TPKG" -v uid="$TR_UID" -v z="$TR_ZERO16" \
    "$TR_RW_AWK"'{ print $0 "\t" rw($0) }' > "$W/rwmap"
  while IFS="$TAB" read -r a b; do
    if [ -d "$SRC/$a" ]; then
      mkdir -p "$XT/$b" || { tr_refuse write-failed "cannot write $RUN"; return; }
    else
      mkdir -p "$XT/${b%/*}" && mv "$SRC/$a" "$XT/$b" || { tr_refuse write-failed "cannot write $RUN"; return; }
    fi
  done < "$W/rwmap"
  rm -rf "$SRC"
  SRC=$XT
  cp "$W/roots.dst" "$W/roots"
  check_tree "$SRC" || { tr_refuse paths-differ "the files are not in $TR_TGT's save folders on this device ($WHY)"; return; }
  # The manifest at the new paths must match the moved files.
  { sed '/^manifest:$/q' "$meta"; cat "$W/newmf"; } > "$W/newmeta"
  check_manifest "$W/newmeta" || { tr_refuse damaged "snapshot damaged after the move to this device's paths ($WHY)"; return; }
  return 0
}

# The id without -imported or -imported<n> -> base, and a refusal when the same files
# were imported before (plan and run alike). Reads only.
tr_exists() {
  dir=$R$DEST/$TR_TGT
  base=$TR_SID
  while :; do
    case $base in
      *-imported) base=${base%-imported} ;;
      *-imported[0-9]*) n=${base##*-imported}; case $n in *[!0-9]*) break ;; esac; base=${base%-imported"$n"} ;;
      *) break ;;
    esac
  done
  # The same files imported before: refused.
  for m in "$dir/$base"-imported.meta "$dir/$base"-imported[0-9]*.meta; do
    [ -f "$m" ] || continue
    if meta_manifest "$m" | cmp -s - "$W/newmf"; then
      m=${m##*/}; tr_refuse exists "already imported as ${m%.meta}"; return
    fi
  done
  return 0
}

# Adds the checked snapshot to DEST/<target>/ (after tr_exists) -> TR_NID.
tr_add() {
  mkdir -p "$dir" 2>/dev/null && [ -d "$dir" ] || { tr_refuse write-failed "cannot write $DEST/$TR_TGT"; return; }
  TR_NID=$base-imported; n=2
  while [ -e "$dir/$TR_NID.meta" ] || [ -e "$dir/$TR_NID.tar.gz" ] || [ -e "$dir/$TR_NID" ]; do
    TR_NID=$base-imported$n; n=$((n + 1))
  done
  arc=$W/imp/x/$TR_SID.tar.gz
  if [ $TR_RW = 1 ]; then
    # The new archive holds the save folders that are in the tree, like a snapshot does.
    prog pack 0 0 -
    set --
    while IFS= read -r r; do [ -e "$SRC/$r" ] && set -- "$@" "$r"; done < "$W/roots.dst"
    rm -f "$W/new.tar" "$W/new.tar.gz"
    tar $TAR_OPTS -cf "$W/new.tar" -C "$SRC" "$@" > /dev/null 2>&1 && gzip -f "$W/new.tar" > /dev/null 2>&1 ||
      { tr_refuse write-failed "cannot pack the snapshot"; return; }
    # Checked once more as restore will: unpacked again, against the new manifest.
    stage_snapshot "$W" new tgz && check_manifest "$W/newmeta" || { tr_refuse write-failed "the repacked snapshot does not check ($WHY)"; return; }
    arc=$W/new.tar.gz
  fi
  bytes=$(wc -c < "$arc" | tr -d ' ')
  tr_room "$dir" "$bytes" "$bytes" || { tr_refuse no-space "not enough free space in $DEST"; return; }
  part=$dir/.$TR_NID.partial.tar.gz
  if ! prog_run write "$bytes" cp "$arc" "$part" || ! mv -f "$part" "$dir/$TR_NID.tar.gz"; then
    rm -f "$part"; tr_refuse write-failed "cannot write $DEST/$TR_TGT"; return
  fi
  awk -v id="$TR_NID" -v emu="$TR_TGT" -v pkg="$TPKG" -v by="$bytes" \
      -v imp="$TR_SEMU $spkg $TR_SID $TR_SVER" '
    /^manifest:$/ { print "import=" imp; print; exit }
    /^id=/ { print "id=" id; next } /^emu=/ { print "emu=" emu; next }
    /^package=/ { print "package=" pkg; next } /^bytes=/ { print "bytes=" by; next }
    /^reason=/ { print "reason=imported"; next } /^import=/ { next }
    { print }' "$W/imp/x/$TR_SID.meta" > "$W/addmeta"
  cat "$W/newmf" >> "$W/addmeta"
  if ! cp "$W/addmeta" "$dir/.$TR_NID.meta.tmp" 2>/dev/null || ! mv -f "$dir/.$TR_NID.meta.tmp" "$dir/$TR_NID.meta"; then
    rm -f "$dir/.$TR_NID.meta.tmp" "$dir/$TR_NID.tar.gz"; tr_refuse write-failed "cannot write $DEST/$TR_TGT"; return
  fi
  tr_rec NEW "$TR_TGT" "$TR_NID"
}
