# savescript_title.sh - the Switch 2 pair (Banana Native, Asterwake) and one game's save
# put back into either of them. savescript_ctl.sh sources this file after
# savescript_restore.sh (and import before savescript_transfer.sh); it uses their helpers
# and variables (R, RUN, DEST, W, TAB, emu_spec, restore_roots, stage_snapshot,
# check_manifest, plan_restore, apply_restore, fix_owners, refresh_work_copies, ...).
# POSIX sh (mksh, dash).

# The Switch 2 ports whose saves go into each other: both keep the same files for a title
# id in Android/data/<package>/files/saves (@nxnative_saves).
TR_NX2_PKGS="dev.bananative.android dev.asterwake.android"

# True when package $1 is in TR_NX2_PKGS.
tr_nx2() { case " $TR_NX2_PKGS " in *" $1 "*) return 0 ;; esac; return 1; }

# The path rewrite for import and restore_title: rw(p) of a path relative to the root.
# Each path part that is package sp becomes dp; with uid set, the Eden-family profile
# user id in nand/user/save/<z>/<user id>/ becomes uid (import only).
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

# A Switch title id: 16 hex digits.
title_key_ok() {
  case $1 in *[!0-9A-Fa-f]*) return 1 ;; esac
  [ ${#1} = 16 ]
}

# Emulator $1 is a Switch 2 port with one save folder -> TITLE_PKG, TITLE_ROOT (relative
# to the root). Uses $W/roots. -> 1 with TITLE_WHY.
title_root() {
  emu_spec "$1" || { TITLE_WHY="no usable EMU_$1 line"; return 1; }
  if [ "$SAVES_SPEC" != @nxnative_saves ] || ! tr_nx2 "$PKG"; then
    TITLE_WHY="$1 ($PKG) is not a Switch 2 port"; return 1
  fi
  TITLE_PKG=$PKG
  restore_roots "$1" 0 || { TITLE_WHY="${WHY:-no save folder for $1}"; return 1; }
  [ "$(wc -l < "$W/roots" | tr -d ' ')" = 1 ] || { TITLE_WHY="$1 has more than one save folder"; return 1; }
  TITLE_ROOT=$(cat "$W/roots")
}

# Lines of manifest $1 (stdin when -) in the save of title $3 under root $2: <tid>/ and
# <tid>_device/, never their .work copies.
title_lines() {
  awk -v r="$2/$3" '{ p = $0; for (i = 0; i < 6; i++) p = substr(p, index(p, "\t") + 1)
      if (index(p, r "/") == 1 || index(p, r "_device/") == 1) print }' "$1"
}

# restore_title <src emu> <snapshot id> <dst emu> <key>
# Puts the save of title <key> (saves/<key> and saves/<key>_device) from snapshot <id> of
# <src emu> into <dst emu>, both Switch 2 ports in TR_NX2_PKGS, with the package part of
# each path rewritten. <src emu> = <dst emu> puts one game back from the app's own
# snapshot (no rewrite), for undo from a -presync snapshot. The whole snapshot is checked
# first (names, types, manifest hashes), as for restore. Each of the two folders the
# snapshot has gets the snapshot's files; what the target has there that the snapshot
# doesn't is removed (title_prune), as TITLE_MODE says:
#   keep-folders (the default between two apps, #118): each top-level folder the snapshot
#     has becomes an exact copy, a top-level folder only the target has is kept whole
#     (the other app may never write it, and the game needs it), top-level files and links
#     only the target has are removed.
#   exact (the default when <src emu> = <dst emu> or TITLE_ALLOW_EMPTY=1, i.e. undo): the
#     whole folder becomes an exact copy, and a title folder the snapshot doesn't have
#     (<tid>_device made by a sync, say) is emptied, its .work too.
# In keep-folders a title folder the snapshot doesn't have is left as it is. With
# <src emu> = <dst emu> each file also gets its mode from the snapshot's manifest. Writes nothing else but, where the
# app has them, their .work copies (refresh_work_copies); other games are never touched.
# No force-stop, no pre-snapshot and no lock here: the caller stops nothing that is open,
# takes the snapshot (it holds the removed files) and holds lock_snap. -> 0 done
# (TITLE_FILES copied, TITLE_REMOVED removed, TITLE_KEPT top-level folders kept), 1
# refused or failed with nothing changed, 2 failed after the copy began (the caller's
# snapshot has the files from before). TITLE_WHY says why. Logs only fix_owners' "owner"
# line.
# TITLE_ALLOW_EMPTY=1: a snapshot without the title empties the target's two folders
# (kept, with their .work emptied too) instead of being refused; undo of a first sync.
# TITLE_MODE=exact|keep-folders: as above; empty picks the default, anything else refuses.
# TITLE_PRECHECK=<function>: called after every check, right before the first write;
# non-zero refuses with nothing changed (1, TITLE_WHY "precheck"). It may use $W freely.
restore_title() {
  restore_title_body "$@"
  rt_rc=$?
  rm -rf "$R$RUN/stage.$$" "$R$RUN/title.$$"
  SRC=
  return $rt_rc
}

restore_title_body() {
  TITLE_WHY=; TITLE_FILES=0; TITLE_REMOVED=0; TITLE_KEPT=0
  rt_semu=$1; rt_sid=$2; rt_demu=$3; rt_key=$4
  if ! valid_id "$rt_semu" || ! valid_id "$rt_sid" || ! valid_id "$rt_demu"; then
    TITLE_WHY="give two emulator ids and a snapshot id"; return 1
  fi
  rt_mode=$TITLE_MODE
  if [ -z "$rt_mode" ]; then
    if [ "$rt_semu" = "$rt_demu" ] || [ "$TITLE_ALLOW_EMPTY" = 1 ]; then rt_mode=exact; else rt_mode=keep-folders; fi
  fi
  case $rt_mode in exact|keep-folders) ;; *) TITLE_WHY="TITLE_MODE '$rt_mode' is not exact or keep-folders"; return 1 ;; esac
  title_key_ok "$rt_key" || { TITLE_WHY="'$rt_key' is not a title id"; return 1; }
  rt_rd=$R$DEST/$rt_semu; rt_meta=$rt_rd/$rt_sid.meta
  [ -f "$rt_meta" ] || { TITLE_WHY="no snapshot $rt_sid of $rt_semu"; return 1; }
  rt_fmt=$(meta_field "$rt_meta" format)
  case $rt_fmt in
    tgz) [ -f "$rt_rd/$rt_sid.tar.gz" ] ;;
    dir) [ -d "$rt_rd/$rt_sid" ] ;;
    *) false ;;
  esac || { TITLE_WHY="snapshot $rt_sid has no archive"; return 1; }

  title_root "$rt_demu" || return 1
  rt_dpkg=$TITLE_PKG; rt_droot=$TITLE_ROOT
  title_root "$rt_semu" || return 1
  rt_spkg=$TITLE_PKG; rt_sroot=$TITLE_ROOT
  [ -d "$R/$rt_droot" ] || { TITLE_WHY="/$rt_droot is missing: open $rt_demu once first"; return 1; }
  pc=0; PC_LOOSE=0; pc_skip_reset

  # The snapshot is checked whole against the source's save folder ($W/roots).
  stage_snapshot "$rt_rd" "$rt_sid" "$rt_fmt"
  case $? in
    0) ;;
    1) TITLE_WHY="unsafe snapshot ($WHY)"; return 1 ;;
    *) TITLE_WHY=$WHY; return 1 ;;
  esac
  check_manifest "$rt_meta" || { TITLE_WHY="snapshot damaged ($WHY)"; return 1; }

  meta_manifest "$rt_meta" | title_lines - "$rt_sroot" "$rt_key" > "$W/tmf"
  rt_empty=0
  if [ ! -s "$W/tmf" ]; then
    [ "$TITLE_ALLOW_EMPTY" = 1 ] || { TITLE_WHY="snapshot $rt_sid has no save of $rt_key"; return 1; }
    rt_empty=1
  fi

  # Only the title's files, moved to the target's paths in a second private folder.
  rt_xt=$R$RUN/title.$$
  rm -rf "$rt_xt"; mkdir -p "$rt_xt" || { TITLE_WHY="cannot write $RUN"; return 1; }
  awk '{ p = $0; for (i = 0; i < 6; i++) p = substr(p, index(p, "\t") + 1); print p }' "$W/tmf" |
    awk -v sp="$rt_spkg" -v dp="$rt_dpkg" -v uid= -v z= "$TR_RW_AWK"'{ print $0 "\t" rw($0) }' > "$W/trwmap"
  while IFS="$TAB" read -r a b; do
    case $b in "$rt_droot/$rt_key/"*|"$rt_droot/${rt_key}_device/"*) ;; *) TITLE_WHY="$b is outside $rt_key"; return 1 ;; esac
    mkdir -p "$rt_xt/${b%/*}" && mv "$SRC/$a" "$rt_xt/$b" || { TITLE_WHY="cannot write $RUN"; return 1; }
  done < "$W/trwmap"
  rm -rf "$SRC"
  SRC=$rt_xt

  : > "$W/roots"; : > "$W/temptied"
  for d in "$rt_key" "${rt_key}_device"; do
    if [ ! -d "$SRC/$rt_droot/$d" ] && { [ $rt_empty = 1 ] || [ "$rt_mode" = exact ]; }; then
      # Not in the snapshot: in an exact copy the target's folder becomes an empty one,
      # so the prune keeps the folder and the app finds no save rather than a stale one.
      [ -d "$R/$rt_droot/$d" ] || [ -L "$R/$rt_droot/$d" ] || continue
      mkdir -p "$SRC/$rt_droot/$d" || { TITLE_WHY="cannot write $RUN"; return 1; }
      printf '%s\n' "$rt_droot/$d" >> "$W/temptied"
    fi
    [ -d "$SRC/$rt_droot/$d" ] && printf '%s\n' "$rt_droot/$d" >> "$W/roots"
  done
  if [ $rt_empty = 1 ]; then
    : > "$W/inroot"
  else
    check_tree "$SRC" || { TITLE_WHY="unsafe snapshot ($WHY)"; return 1; }
  fi
  plan_restore || { TITLE_WHY="unsafe target: $WHY"; return 1; }
  if [ -n "$TITLE_PRECHECK" ]; then
    # The hook may run title_hash, which reuses these work files.
    cp "$W/roots" "$W/troots" && cp "$W/plan" "$W/tplan" || { TITLE_WHY="cannot write $RUN"; return 1; }
    "$TITLE_PRECHECK" || { TITLE_WHY=precheck; return 1; }
    cp "$W/troots" "$W/roots" && cp "$W/tplan" "$W/plan" || { TITLE_WHY="cannot write $RUN"; return 1; }
  fi

  apply_restore || { TITLE_FILES=$RESTORED; TITLE_WHY="${WHY:+unsafe target: $WHY, }copy stopped after $RESTORED files"; return 2; }
  TITLE_FILES=$RESTORED
  title_prune || { TITLE_WHY="${WHY:+unsafe target: $WHY, }could not remove $TITLE_GONE"; return 2; }
  fix_owners "$rt_demu"
  # The app's own snapshot has each file's mode; fix_owners gave new files the folder's.
  [ "$rt_semu" = "$rt_demu" ] && title_modes
  # An emptied folder copied nothing, so it has no plan line for refresh_work_copies.
  while IFS= read -r d; do printf 'd\t0\t%s\t%s\n' "$rt_droot" "$d" >> "$W/plan"; done < "$W/temptied"
  # refresh_work_copies finds each game folder from the save folder.
  printf '%s\n' "$rt_droot" > "$W/roots"
  refresh_work_copies || { TITLE_WHY="${WHY:+unsafe target: $WHY, }could not refresh a .work folder"; return 2; }
  return 0
}

# Removes from each title folder in $W/roots (relative) what the staged tree $SRC doesn't
# have there: files and links first (a link itself, never what it points to), then the
# folders left, deepest first. find never follows a link. With rt_mode keep-folders, a
# top-level folder $SRC doesn't have is kept whole (counted in TITLE_KEPT). ->
# TITLE_REMOVED, else TITLE_GONE names what couldn't go (WHY when a link was on the way).
title_prune() {
  WHY=; TITLE_GONE=
  while IFS= read -r r; do
    no_link_on_path "$r" || return 1
    ( cd "$R/$r" && find . ! -type d ) 2>/dev/null | sed 's|^\./||' > "$W/tpx" || return 1
    while IFS= read -r f; do
      [ -f "$SRC/$r/$f" ] && [ ! -L "$R/$r/$f" ] && continue
      title_kept "$r" "$f" && continue
      case $f in */*) tp_up=$r/${f%/*} ;; *) tp_up=$r ;; esac
      no_link_on_path "$tp_up" || return 1
      rm -f "$R/$r/$f" 2>/dev/null || { TITLE_GONE=/$r/$f; return 1; }
      TITLE_REMOVED=$((TITLE_REMOVED + 1))
    done < "$W/tpx"
    ( cd "$R/$r" && find . -depth -type d ) 2>/dev/null | sed 's|^\./||; /^\.$/d' > "$W/tpx"
    while IFS= read -r f; do
      [ -d "$SRC/$r/$f" ] && continue
      if title_kept "$r" "$f"; then
        case $f in */*) ;; *) TITLE_KEPT=$((TITLE_KEPT + 1)) ;; esac
        continue
      fi
      no_link_on_path "$r/$f" || return 1
      rmdir "$R/$r/$f" 2>/dev/null || { TITLE_GONE=/$r/$f; return 1; }
      TITLE_REMOVED=$((TITLE_REMOVED + 1))
    done < "$W/tpx"
  done < "$W/roots"
  return 0
}

# Gives each file of the title in $W/tmf (same app: no path rewrite) the mode the
# manifest has for it, plain rwx modes only. Best effort, like the modified time.
title_modes() {
  awk -F '\t' '{ p = $0; for (i = 0; i < 6; i++) p = substr(p, index(p, "\t") + 1); print $6 "\t" p }' "$W/tmf" |
    while IFS="$TAB" read -r tm_m tm_p; do
      case $tm_m in [0-7][0-7][0-7]) ;; *) continue ;; esac
      no_link_on_path "$tm_p" && [ -f "$R/$tm_p" ] && chmod "$tm_m" "$R/$tm_p" 2>/dev/null
    done
  return 0
}

# Path $2 below title folder $1 is inside a top-level folder that $SRC doesn't have, and
# rt_mode keeps those. A top-level file or link is never kept.
title_kept() {
  [ "$rt_mode" = keep-folders ] || return 1
  case $2 in */*) ;; *) [ -d "$R/$1/$2" ] && [ ! -L "$R/$1/$2" ] || return 1 ;; esac
  tk_top=${2%%/*}
  [ ! -e "$SRC/$1/$tk_top" ] && [ ! -L "$SRC/$1/$tk_top" ]
}

# title_hash <emu> <snapshot id|live> <key>
# A hash of the save of title <key> (saves/<key> and saves/<key>_device, not the .work
# copies) in a snapshot of <emu> or on the device now: the size, content hash (the
# modified time without a hash tool) and path below the save folder of each file, sorted.
# The same save gives the same hash in either Switch 2 port. Prints "-" when the title
# has no files. -> 1 (nothing printed) on bad arguments or a file that can't be read.
title_hash() {
  title_key_ok "$3" || return 1
  title_root "$1" || return 1
  case $2 in
    live)
      : > "$W/srcs"
      for d in "$3" "$3_device"; do
        [ -d "$R/$TITLE_ROOT/$d" ] && [ ! -L "$R/$TITLE_ROOT/$d" ] && printf '%s\n' "$TITLE_ROOT/$d" >> "$W/srcs"
      done
      [ -s "$W/srcs" ] || { echo -; return 0; }
      cp "$W/excl" "$W/excl.th" 2>/dev/null; : > "$W/excl"
      build_manifest "$W/thmf"; th_rc=$?
      mv -f "$W/excl.th" "$W/excl" 2>/dev/null
      [ $th_rc = 0 ] || return 1
      title_lines "$W/thmf" "$TITLE_ROOT" "$3" > "$W/thl" ;;
    *)
      valid_id "$2" && [ -f "$R$DEST/$1/$2.meta" ] || return 1
      meta_manifest "$R$DEST/$1/$2.meta" | title_lines - "$TITLE_ROOT" "$3" > "$W/thl" ;;
  esac
  [ -s "$W/thl" ] || { echo -; return 0; }
  awk -v r="$TITLE_ROOT/" '{ split($0, f, "\t"); p = $0; for (i = 0; i < 6; i++) p = substr(p, index(p, "\t") + 1)
      print f[1] "\t" (f[3] == "-" ? "t" f[2] : f[3]) "\t" substr(p, length(r) + 1) }' "$W/thl" |
    LC_ALL=C sort > "$W/thn"
  if [ -n "$HASH" ]; then th=$($HASH < "$W/thn" 2>/dev/null); else th=$(cksum < "$W/thn" 2>/dev/null); fi
  th=${th%% *}
  [ -n "$th" ] || return 1
  echo "$th"
}
