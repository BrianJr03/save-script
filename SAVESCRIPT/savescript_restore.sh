# savescript_restore.sh - restore and prune for SaveScript. savescript_ctl.sh sources
# this file; it uses the ctl's helpers and variables (R, RUN, DEST, W, TAB, log, say,
# emu_spec, resolve_emu, snap_emu, lock_snap, ...). POSIX sh (mksh, dash).
#
# Snapshots live on shared storage, where any app with storage access can change them,
# so a restore trusts nothing in the archive: every member must sit under one of the
# emulator's configured save (or state) folders, links and special files are refused,
# and owners, modes and labels are copied from the folders on the device, never taken
# from the archive.

# ---- prune ----

# A snapshot id that prune may delete: YYYY-MM-DD_HHMMSS with an optional -prerestore,
# -premove or -presync.
snap_id_ok() {
  case $1 in
    [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]_[0-9][0-9][0-9][0-9][0-9][0-9]) return 0 ;;
    [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]_[0-9][0-9][0-9][0-9][0-9][0-9]-prerestore) return 0 ;;
    [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]_[0-9][0-9][0-9][0-9][0-9][0-9]-premove) return 0 ;;
    [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]_[0-9][0-9][0-9][0-9][0-9][0-9]-presync) return 0 ;;
  esac
  return 1
}

# Value of field $2 in .meta file $1 (the part before the manifest).
meta_field() {
  sed -n "1,/^manifest:\$/s/^$2=//p" "$1" 2>/dev/null | head -n 1 | tr -d '\r'
}

# Applies KEEP, KEEP_DAILY and the pre-restore rule to emulator $1. -> PRUNED
# $2 = quiet: no log line when nothing was removed.
# Keeps: the newest snapshot always; the KEEP latest; the newest of each day for the
# last KEEP_DAILY days; every -prerestore and -premove snapshot younger than
# PRE_KEEP_DAYS days, every -presync one younger than SYNC_KEEP_DAYS days.
prune_emu() {
  PRUNED=0
  pd=$R$DEST/$1
  [ -d "$pd" ] || return 0
  ls "$pd" 2>/dev/null | grep '\.meta$' | LC_ALL=C sort > "$W/pmetas"
  : > "$W/pcand"
  while IFS= read -r m; do
    pid_=${m%.meta}
    snap_id_ok "$pid_" || continue
    t=$(meta_field "$pd/$m" time)
    case $t in ''|*[!0-9]*) t=0 ;; esac
    case $pid_ in *-prerestore|*-premove) pre=1 ;; *-presync) pre=2 ;; *) pre=0 ;; esac
    printf '%s\t%s\t%s\n' "$pid_" "$t" "$pre" >> "$W/pcand"
  done < "$W/pmetas"
  awk -F '\t' -v now="$(date +%s)" -v keep="$KEEP" -v daily="$KEEP_DAILY" -v pdays="$PRE_KEEP_DAYS" -v sdays="${SYNC_KEEP_DAYS:-7}" '
    BEGIN { n = 0 }
    { id[n] = $1; t[n] = $2; pre[n] = $3; n++ }
    END {
      if (n == 0) exit
      k[n - 1] = 1; top = 0
      for (i = 0; i < n; i++) if (t[i] >= t[top]) top = i
      k[top] = 1; c = 0
      for (i = n - 1; i >= 0; i--) {
        if (pre[i]) { if (now - t[i] < (pre[i] == 2 ? sdays : pdays) * 86400) k[i] = 1; continue }
        if (c < keep) k[i] = 1
        c++
        day = substr(id[i], 1, 10)
        if (now - t[i] < daily * 86400 && !(day in seen)) { seen[day] = 1; k[i] = 1 }
      }
      for (i = 0; i < n; i++) if (!k[i]) print id[i]
    }' "$W/pcand" > "$W/pdel"
  while IFS= read -r pid_; do
    snap_id_ok "$pid_" || continue
    rm -rf "$pd/$pid_.tar.gz" "$pd/$pid_" && rm -f "$pd/$pid_.meta" && PRUNED=$((PRUNED + 1))
  done < "$W/pdel"
  [ "$2" = quiet ] && [ $PRUNED = 0 ] && return 0
  log "prune $1 removed=$PRUNED"
}

cmd_prune() {
  case $1 in
    ''|all) ls "$R$DEST" 2>/dev/null | LC_ALL=C sort > "$W/pemus" ;;
    *)
      if ! valid_id "$1"; then say "prune failed: '$1' is not a valid emulator id"; return 2; fi
      echo "$1" > "$W/pemus" ;;
  esac
  if ! lock_snap; then say "prune: a snapshot or restore is in progress"; return 1; fi
  total=0
  while IFS= read -r e; do
    # _apps holds the app backups (APP_KEEP, savescript_apps.sh), _sync the sync ledgers.
    valid_id "$e" && [ "$e" != _apps ] && [ "$e" != _sync ] && [ -d "$R$DEST/$e" ] || continue
    prune_emu "$e"
    total=$((total + PRUNED))
  done < "$W/pemus"
  unlock_snap
  say "prune: removed $total snapshots"
}

# ---- restore: checks ----

# The folders a restore of emulator $1 may write to -> $W/roots (relative to the root).
# $2 = 1 adds the state folders. $3 is the snapshot's .meta, for PC emulators (pc_roots).
# -> 1 with WHY for an unsafe snapshot, 2 when there is nothing to restore to.
restore_roots() {
  WHY=; PC_LOOSE=0
  pc_skip_reset
  resolve_emu "$1" || return 2
  [ "$SAVES_SPEC" = @wine_saves ] && { pc_roots "$3"; return; }
  : > "$W/roots.all"
  while IFS="$TAB" read -r kind st p; do
    case $st in
      error) log "error $1 $p"; continue ;;
      exclude) continue ;;
    esac
    [ "$kind" = states ] && [ "$2" != 1 ] && continue
    # resolve_emu already refused other places; checked again here, as these are the
    # folders a restore writes to.
    if ! ap=$(real_path "$p") || ! path_allowed "$ap" "$PKG"; then
      log "error $1 path not allowed $p"; continue
    fi
    printf '%s\n' "${p#/}" >> "$W/roots.all"
  done < "$W/resolved"
  LC_ALL=C sort -u "$W/roots.all" > "$W/roots"
  [ -s "$W/roots" ] || return 2
}

# The save folders of the files in PC snapshot .meta $1 (@wine_saves: GameHub Lite and
# GameNative), each found from its path by the allow-list of the wine resolver
# (sbr_wine_unit_of). -> $W/pcu, lines "u\t<drive_c>\t<save folder>\t<key>" (device
# paths, one per save folder) and, for a snapshot made before #72, "r\t<folder>\t<key>"
# (relative) for folders no longer backed up (sbr_wine_retired_of, see pc_skips).
# 1 = unsafe (a file in no save folder, WHY names it), 2 = no files or no resolver.
pc_units() {
  meta_manifest "$1" | awk '{ p = $0; for (i = 0; i < 6; i++) p = substr(p, index(p, "\t") + 1)
      if (p != "") { sub(/\/[^\/]*$/, "", p); print p } }' | LC_ALL=C sort -u > "$W/pcdirs"
  [ -s "$W/pcdirs" ] || { WHY="the snapshot has no files, nothing changed"; return 2; }
  # One lookup per folder: every file in a folder belongs to the same save folder.
  ( . "$RESOLVER" > /dev/null 2>&1 || exit 1
    while IFS= read -r d; do
      if u=$(sbr_wine_unit_of "$PKG" "/$d/f"); then
        printf 'u\t%s\t%s\n' "$u" "$(sbr_wine_key "$PKG" "${u#*"$TAB"}")"
      elif u=$(sbr_wine_retired_of "$PKG" "/$d/f"); then
        printf 'r\t%s\t%s\n' "$d" "$(sbr_wine_key "$PKG" "$u")"
      else
        printf 'x\t/%s\n' "$d"
      fi
    done < "$W/pcdirs" ) > "$W/pcu" 2>/dev/null || { WHY="savescript_resolve.sh is missing, nothing changed"; return 2; }
  x=$(awk -F '\t' '$1 == "x" { print $2; exit }' "$W/pcu")
  [ -z "$x" ] || { WHY="files in no save folder: $x"; return 1; }
  awk -F '\t' '$1 != "u" || !s[$3]++' "$W/pcu" > "$W/pcu.1" && mv -f "$W/pcu.1" "$W/pcu"
}

# PC emulators: the save folders of the files in snapshot .meta $1 (pc_units), so a game
# goes back into its own container even when that has no save for it yet, and nowhere
# else. The manifest is only a hint: the unpacked tree must match it (check_manifest),
# and every member must sit in one of these folders. A container is never made: one
# that is gone fails the restore before anything changes. -> $W/roots, $W/pcunits
# ("<save folder>\t<key>"). 1 = unsafe, 2 = a container is gone or no files (WHY says which).
#
# A snapshot made before #72 can hold files in folders that are no longer backed up
# (sbr_wine_retired_of: Rockstar Games/Launcher, EasyAntiCheat, ...). Those are skipped,
# not refused, so older snapshots (pre-restore ones too) still restore: $W/pcskipf gets
# their files, $W/pcskipd the folders holding only such files, $W/pcskipk the folders'
# keys (stage_snapshot and check_manifest leave them out). Any other file in no save
# folder still refuses the snapshot.
pc_roots() {
  PC_LOOSE=1
  pc_units "$1" || return
  awk -F '\t' '$1 == "u" { print $3 "\t" $4 }' "$W/pcu" > "$W/pcunits"
  awk -F '\t' '$1 == "r" && !s[$3]++ { print $3 }' "$W/pcu" > "$W/pcskipk"
  : > "$W/roots.all"
  while IFS="$TAB" read -r t dc u k; do
    [ "$t" = u ] || continue
    if [ ! -d "$R$dc" ] || [ -L "$R$dc" ]; then
      WHY="the container of $k is gone (${k%%:*}), nothing changed"; return 2
    fi
    if ! ap=$(real_path "$u") || ! path_allowed "$ap" "$PKG"; then
      WHY="unsafe target: $u is not in the app's own folder, nothing changed"; return 2
    fi
    printf '%s\n' "${u#/}" >> "$W/roots.all"
  done < "$W/pcu"
  LC_ALL=C sort -u "$W/roots.all" > "$W/roots"
  [ -s "$W/roots" ] || { WHY="the snapshot has no files, nothing changed"; return 2; }
  pc_skips "$1"
}

# Empty skip lists (see pc_roots): every restore starts with none.
pc_skip_reset() { : > "$W/pcskipf"; : > "$W/pcskipd"; : > "$W/pcskipk"; }

# For pc_roots: the files of .meta $1 in the "r" folders of $W/pcu -> $W/pcskipf, and
# those folders that are not a save folder or above one -> $W/pcskipd (relative paths).
pc_skips() {
  awk -F '\t' '$1 == "r" { print $2 }' "$W/pcu" > "$W/pcr"
  [ -s "$W/pcr" ] || return 0
  meta_manifest "$1" | awk 'FILENAME == ARGV[1] { r[$0] = 1; next }
    { p = $0; for (i = 0; i < 6; i++) p = substr(p, index(p, "\t") + 1)
      d = p; sub(/\/[^\/]*$/, "", d); if (d in r) print p }' "$W/pcr" - > "$W/pcskipf"
  awk 'FILENAME == ARGV[1] { r[++n] = $0; next }
    { for (i = 1; i <= n; i++) if ($0 == r[i] || index(r[i], $0 "/") == 1 || index($0, r[i] "/") == 1) next; print }' \
    "$W/roots" "$W/pcr" > "$W/pcskipd"
}

# Drops what pc_skips found from the unpacked tree $1, then the folders left empty that
# are neither in a save folder nor above one (also for every PC snapshot, PC_LOOSE=1).
pc_unstage_skips() {
  [ -s "$W/pcskipf" ] || [ -s "$W/pcskipd" ] || [ "$PC_LOOSE" = 1 ] || return 0
  while IFS= read -r f; do rm -f "$1/$f"; done < "$W/pcskipf"
  while IFS= read -r d; do rm -rf "$1/$d"; done < "$W/pcskipd"
  ( cd "$1" && find . -depth -type d ) 2>/dev/null | sed 's|^\./||; /^\.$/d' |
    awk 'FILENAME == ARGV[1] { r[++n] = $0; next }
      { for (i = 1; i <= n; i++) if ($0 == r[i] || index($0, r[i] "/") == 1 || index(r[i], $0 "/") == 1) next; print }' \
      "$W/roots" - | while IFS= read -r d; do rmdir "$1/$d" 2>/dev/null; done
  return 0
}

# Member names in $1 (one per line): each must be relative, without '.' or '..'
# parts, and under a root. -> 0 all fine, else WHY names the first bad one.
# A PC snapshot's members that pc_skips leaves out pass too: its files, anything in its
# folders, and the folders above them (stage_snapshot drops them after unpacking). So
# does any folder member of a PC snapshot (PC_LOOSE=1): a backup also takes save folders
# that hold only empty folders (Documents/Rockstar Games/GTA IV/User Music), which no
# file in the manifest names as a save folder. pc_unstage_skips drops the empty ones that
# are outside the save folders; a folder there that still holds a file is refused by
# check_tree.
check_names() {
  [ -f "$W/pcskipf" ] && [ -f "$W/pcskipd" ] || pc_skip_reset
  WHY=$(awk -v loose="$PC_LOOSE" 'FILENAME == ARGV[1] { r[++n] = $0; up($0); next }
    FILENAME == ARGV[2] { sf[$0] = 1; up($0); next }
    FILENAME == ARGV[3] { sd[++m] = $0; up($0 "/x"); next }
    function up(p) { while (sub(/\/[^\/]*$/, "", p)) above[p] = 1 }
    {
      p = $0; sub(/\/+$/, "", p)
      if (p == "") next
      bad = (p ~ /^\//) || (p ~ /(^|\/)\.\.?(\/|$)/)
      if (!bad) {
        ok = (p in sf) || (p in above && $0 ~ /\/$/) || (loose && $0 ~ /\/$/)
        for (i = 1; i <= n && !ok; i++) if (p == r[i] || index(p, r[i] "/") == 1) ok = 1
        for (i = 1; i <= m && !ok; i++) if (p == sd[i] || index(p, sd[i] "/") == 1) ok = 1
        bad = !ok
      }
      if (bad) { print "member outside the save folders: " $0; exit }
    }' "$W/roots" "$W/pcskipf" "$W/pcskipd" "$1")
  [ -z "$WHY" ]
}

# tar -tv lines in $1: only plain files and folders.
check_types() {
  WHY=$(awk '{ c = substr($0, 1, 1)
    if ((c != "-" && c != "d") || index($0, " -> ") || index($0, " link to ")) { print "link or special file: " $0; exit } }' "$1")
  [ -z "$WHY" ]
}

# The tree in $1: only plain files with one link, and folders; everything under a root
# (folders above a root are allowed and skipped). -> $W/inroot, parents first.
check_tree() {
  odd=$(cd "$1" && find . ! -type f ! -type d | head -n 1)
  [ -z "$odd" ] || { WHY="link or special file: $odd"; return 1; }
  odd=$(cd "$1" && find . -type f -links +1 | head -n 1)
  [ -z "$odd" ] || { WHY="hard link: $odd"; return 1; }
  ( cd "$1" && find . ) | sed 's|^\./||; /^\.$/d' > "$W/tree"
  WHY=$(awk -v out="$W/inroot" 'NR == FNR { r[++n] = $0; next }
    {
      for (i = 1; i <= n; i++) if ($0 == r[i] || index($0, r[i] "/") == 1) { print > out; next }
      for (i = 1; i <= n; i++) if (index(r[i], $0 "/") == 1) next
      print "outside the save folders: " $0; exit
    }' "$W/roots" "$W/tree")
  [ -z "$WHY" ] && [ -s "$W/inroot" ] || { WHY=${WHY:-the snapshot is empty}; return 1; }
}

# Unpacks snapshot $2 (format $3) of folder $1 into a private folder in the run folder and
# checks it there, so nothing in shared storage can change it or swap in a link after the
# checks. -> SRC (the checked tree). 1 = unsafe (WHY says why), 2 = could not read it.
stage_snapshot() {
  if [ "$3" = dir ]; then
    # -P copies a link as a link and -R makes special files rather than reading them, so
    # nothing is read through a link; check_tree then refuses both.
    SRC=$R$RUN/stage.$$
    rm -rf "$SRC"
    cp -RPp "$1/$2" "$SRC" 2>/dev/null || { WHY="cannot read $2"; return 2; }
    if [ -L "$SRC" ] || [ ! -d "$SRC" ]; then WHY="link or special file: $2"; return 1; fi
    pc_unstage_skips "$SRC"
    check_tree "$SRC"
    return
  fi
  [ "$HAS_TAR" = 1 ] && [ "$HAS_GZIP" = 1 ] || { WHY="tar or gzip is missing"; return 2; }
  gzip -dc "$1/$2.tar.gz" > "$W/snap.tar" 2>/dev/null || { WHY="cannot unpack $2"; return 2; }
  tar -tf "$W/snap.tar" > "$W/names" 2>/dev/null || { WHY="cannot read $2"; return 2; }
  tar -tvf "$W/snap.tar" > "$W/vnames" 2>/dev/null || { WHY="cannot read $2"; return 2; }
  check_types "$W/vnames" || return 1
  check_names "$W/names" || return 1
  SRC=$R$RUN/stage.$$
  rm -rf "$SRC"; mkdir -p "$SRC" || { WHY="cannot write $RUN"; return 2; }
  tar $TAR_XOPTS -xf "$W/snap.tar" -C "$SRC" > /dev/null 2>&1 || { WHY="cannot unpack $2"; return 2; }
  rm -f "$W/snap.tar"
  pc_unstage_skips "$SRC"
  check_tree "$SRC"
}

# The staged tree $SRC against the manifest in .meta file $1: the same plain files, each
# with the same hash, or the same size where the manifest has no hash this device can
# compute. -> 0 fine, 1 damaged (WHY names the first difference). SIZES_ONLY=1 when at
# least one file could only be checked by its size.
check_manifest() {
  SIZES_ONLY=0
  [ -f "$W/pcskipf" ] || pc_skip_reset
  # Files pc_skips leaves out (and stage_snapshot dropped) aren't expected.
  meta_manifest "$1" | awk 'FILENAME == ARGV[1] { s[$0] = 1; next }
    { p = $0; for (i = 0; i < 6; i++) p = substr(p, index(p, "\t") + 1); if (!(p in s)) print }' \
    "$W/pcskipf" - > "$W/mf"
  ( cd "$SRC" && find . -type f ) 2>/dev/null | sed 's|^\./||' > "$W/sfiles"
  ( cd "$SRC" && find . -type f -print0 ) > "$W/f0" 2>/dev/null || { WHY="cannot list the unpacked files"; return 1; }
  : > "$W/ssize.r"
  case $STAT_KIND in
    c) each_file "$SRC" "$W/ssize.r" stat -c "%s$TAB%n" ;;
    f) each_file "$SRC" "$W/ssize.r" stat -f "%z$TAB%N" ;;
  esac || { WHY="cannot read every unpacked file"; return 1; }
  sed "s|$TAB\./|$TAB|" "$W/ssize.r" > "$W/ssize"
  : > "$W/shash"
  if [ -n "$HASH" ] && ! each_file "$SRC" "$W/shash" $HASH; then WHY="cannot read every unpacked file"; return 1; fi
  WHY=$(awk -v hl="$HASH_LEN" -v hs="$HASH_SKIP" -v so="$W/sizesonly" '
    FILENAME == ARGV[1] { n = substr($0, hs + 1); sub(/^\.\//, "", n); h[n] = substr($0, 1, hl); next }
    FILENAME == ARGV[2] { i = index($0, "\t"); sz[substr($0, i + 1)] = substr($0, 1, i - 1); next }
    FILENAME == ARGV[3] { st[$0] = 1; next }
    {
      p = $0; for (i = 0; i < 6; i++) p = substr(p, index(p, "\t") + 1)
      split($0, f, "\t")
      if (p == "") next
      m[p] = 1
      if (!(p in st)) { print "missing " p; bad = 1; exit }
      if (hl > 0 && length(f[3]) == hl && f[3] ~ /^[0-9a-f]+$/ && (p in h)) {
        if (h[p] != f[3]) { print "changed " p; bad = 1; exit }
        next
      }
      only = 1
      if (f[1] ~ /^[0-9]+$/ && (p in sz) && sz[p] != f[1]) { print "changed " p; bad = 1; exit }
    }
    END {
      if (bad) exit
      if (only) print "" > so
      for (p in st) if (!(p in m)) { print "extra " p; exit }
    }' "$W/shash" "$W/ssize" "$W/sfiles" "$W/mf")
  [ -f "$W/sizesonly" ] && SIZES_ONLY=1 && rm -f "$W/sizesonly"
  [ -z "$WHY" ]
}

# The nearest folder above $1 that exists now (relative to the root).
existing_parent() {
  q=$1
  while :; do
    case $q in */*) q=${q%/*} ;; *) echo .; return ;; esac
    [ -d "$R/$q" ] && { echo "$q"; return; }
  done
}

# What the copy will do -> $W/plan, lines "<f|d>\t<new 0|1>\t<ref folder>\t<path>".
# Refuses links on the way to any target, and a file where a folder is (or back).
plan_restore() {
  while IFS= read -r r; do
    q=$r
    while [ -n "$q" ]; do
      [ -L "$R/$q" ] && { WHY="/$q is a link"; return 1; }
      case $q in */*) q=${q%/*} ;; *) q= ;; esac
    done
  done < "$W/roots"
  : > "$W/plan"
  # PC games: a save can go into a container that has no save for it yet, so the folders
  # between the nearest one there and the save folder are made too, parents first
  # (pc_roots checked that the container is there, the loop above that none is a link).
  if [ "$pc" = 1 ]; then
    : > "$W/pcup"
    while IFS= read -r r; do
      q=$r; : > "$W/pcup1"
      while :; do
        case $q in */*) q=${q%/*} ;; *) break ;; esac
        if [ -e "$R/$q" ]; then
          [ -d "$R/$q" ] || { WHY="/$q is not a folder"; return 1; }
          break
        fi
        printf '%s\n' "$q" >> "$W/pcup1"
      done
      awk '{ l[NR] = $0 } END { for (i = NR; i > 0; i--) print l[i] }' "$W/pcup1" >> "$W/pcup"
    done < "$W/roots"
    awk '!s[$0]++' "$W/pcup" | while IFS= read -r a; do
      printf 'd\t1\t%s\t%s\n' "$(existing_parent "$a")" "$a"
    done >> "$W/plan"
  fi
  while IFS= read -r p; do
    t=$R/$p
    [ -L "$t" ] && { WHY="/$p is a link"; return 1; }
    if [ -d "$SRC/$p" ]; then
      if [ -e "$t" ]; then
        [ -d "$t" ] || { WHY="/$p is not a folder"; return 1; }
        continue
      fi
      printf 'd\t1\t%s\t%s\n' "$(existing_parent "$p")" "$p" >> "$W/plan"
    else
      new=1
      if [ -e "$t" ]; then
        [ -f "$t" ] || { WHY="/$p is not a file"; return 1; }
        new=0
      fi
      printf 'f\t%s\t%s\t%s\n' $new "$(existing_parent "$p")" "$p" >> "$W/plan"
    fi
  done < "$W/inroot"
}

# True when neither $1 (relative to the root) nor any folder on the way to it is a link.
no_link_on_path() {
  q=$1
  while [ -n "$q" ]; do
    [ -L "$R/$q" ] && { WHY="/$q is a link"; return 1; }
    case $q in */*) q=${q%/*} ;; *) q= ;; esac
  done
  return 0
}

# A folder on the way can turn into a link after plan_restore, so each target is checked
# again right before it is written, and once more before the rename. A file is copied to
# a temp file in its target folder with plain cp (cp -p would also copy the archive's
# owner and mode), gets the snapshot's modified time (best effort: where a file system
# refuses it, the hash check still finds nothing changed) and, when it replaces a file,
# that file's mode; then it is renamed over the target, so the target is replaced in one
# step. -> WHY when a link stopped it.
apply_restore() {
  RESTORED=0; WHY=; ar_n=$(grep -c "^f$TAB" "$W/plan"); prog copy 0 "$ar_n" files
  while IFS="$TAB" read -r ty new ref p; do
    no_link_on_path "$p" || return 1
    if [ "$ty" = d ]; then
      mkdir "$R/$p" 2>/dev/null || [ -d "$R/$p" ] || return 1
      continue
    fi
    tmp=$R/${p%/*}/.${p##*/}.restore.$$
    mode=
    if [ "$new" = 0 ]; then
      case $STAT_KIND in
        c) mode=$(stat -c %a "$R/$p" 2>/dev/null) ;;
        f) mode=$(stat -f %Lp "$R/$p" 2>/dev/null) ;;
      esac
    fi
    rm -f "$tmp"
    cp "$SRC/$p" "$tmp" 2>/dev/null || { rm -f "$tmp"; return 1; }
    touch -r "$SRC/$p" "$tmp" 2>/dev/null
    [ -n "$mode" ] && chmod "$mode" "$tmp" 2>/dev/null
    if ! no_link_on_path "$p" || ! mv -f "$tmp" "$R/$p" 2>/dev/null; then rm -f "$tmp"; return 1; fi
    RESTORED=$((RESTORED + 1)); prog copy "$RESTORED" "$ar_n" files
  done < "$W/plan"
}

# Peanuts, Banana Native and Asterwake (@nxnative_saves) write a game's save in <tid>.work
# and swap it into <tid> on a commit. So that a .work from before can't win over the
# restored <tid>, each restored <tid> (and <tid>_device) folder that has a .work gets a fresh one:
# a copy of the folder made beside it (with its label), then renamed into place. The
# old one is in the pre-restore snapshot. -> WORKS (how many), WHY when a link stopped it.
refresh_work_copies() {
  WORKS=0; WHY=
  awk -F '\t' 'FILENAME == ARGV[1] { r[++n] = $0; next }
    { for (i = 1; i <= n; i++) if (index($4, r[i] "/") == 1) {
        t = substr($4, length(r[i]) + 2); sub(/\/.*/, "", t); print r[i] "/" t; next } }' \
    "$W/roots" "$W/plan" | LC_ALL=C sort -u > "$W/works"
  while IFS= read -r d; do
    t=${d##*/}; t=${t%_device}
    case $t in ''|*[!0-9A-Fa-f]*) continue ;; esac
    [ ${#t} = 16 ] && [ -d "$R/$d" ] && [ -d "$R/$d.work" ] || continue
    no_link_on_path "$d.work" || return 1
    new=$R/$d.work.restore.$$; old=$R/$d.work.old.$$
    rm -rf "$new" "$old"
    cp -Rp "$R/$d" "$new" 2>/dev/null || { rm -rf "$new"; return 1; }
    l=$(label_of "$R/$d"); [ -n "$l" ] && chcon -R "$l" "$new" 2>/dev/null
    mv "$R/$d.work" "$old" 2>/dev/null || { rm -rf "$new"; return 1; }
    mv "$new" "$R/$d.work" 2>/dev/null || { mv "$old" "$R/$d.work"; rm -rf "$new"; return 1; }
    rm -rf "$old"
    WORKS=$((WORKS + 1))
  done < "$W/works"
}

# ---- restore: owners, modes, labels ----

# File system type of device path $1, from the longest matching mount point.
fs_type() {
  awk -v p="$1" '{ m = $2
      if (m == "/" || p == m || index(p, m "/") == 1) if (length(m) > best) { best = length(m); t = $3 } }
    END { print t }' "$R$PROC/mounts" 2>/dev/null
}

# Owner, modes and label of folder $1 (relative) -> REF_OWNER, REF_DMODE, REF_FMODE,
# REF_LABEL, REF_SKIP=1 on file systems without owners (exFAT, FAT, FUSE).
ref_attrs() {
  ref=$1
  REF_SKIP=0; REF_OWNER=; REF_DMODE=; REF_FMODE=; REF_LABEL=
  case $(fs_type "/$1") in
    vfat|exfat|sdfat|texfat|msdos|fuse|fuseblk|sdcardfs) REF_SKIP=1; return ;;
  esac
  case $STAT_KIND in
    c) set -- $(stat -c '%u %g %a' "$R/$1" 2>/dev/null) ;;
    f) set -- $(stat -f '%u %g %Lp' "$R/$1" 2>/dev/null) ;;
    *) set -- ;;
  esac
  [ $# = 3 ] || { REF_SKIP=1; return; }
  REF_OWNER=$1:$2; REF_DMODE=$3
  m=$3
  while [ ${#m} -lt 3 ]; do m=0$m; done
  m=${m#"${m%???}"}
  u=${m%??}; g=${m#?}; g=${g%?}; o=${m#??}
  REF_FMODE=$((u & 6))$((g & 6))$((o & 6))
  REF_LABEL=$(label_of "$R/$ref")
}

# New files and folders get the owner, mode and label of the folder they went into;
# replaced files get its owner and label. -> logs "owner <emu> fixed=<n> ...".
fix_owners() {
  fixed=0; skipped=0; lastref=; used=none
  if command -v chcon > /dev/null 2>&1; then tool=chcon
  elif command -v restorecon > /dev/null 2>&1; then tool=restorecon
  else tool=none; fi
  while IFS="$TAB" read -r ty new ref p; do
    [ "$ref" = "$lastref" ] || { ref_attrs "$ref"; lastref=$ref; }
    t=$R/$p
    if [ "$REF_SKIP" = 1 ] || ! chown "$REF_OWNER" "$t" 2>/dev/null; then
      skipped=$((skipped + 1)); continue
    fi
    if [ "$new" = 1 ]; then
      if [ "$ty" = d ]; then chmod "$REF_DMODE" "$t"; else chmod "$REF_FMODE" "$t"; fi
    fi
    case $tool in
      chcon) [ -n "$REF_LABEL" ] && chcon "$REF_LABEL" "$t" 2>/dev/null && used=chcon ;;
      restorecon) restorecon "$t" 2>/dev/null && used=restorecon ;;
    esac
    fixed=$((fixed + 1))
  done < "$W/plan"
  log "owner $1 fixed=$fixed skipped=$skipped label=$used"
}

# ---- restore ----

# Force-stops package $1 and waits up to STOP_WAIT seconds for it to end. With $2 (the
# app's uid), every process of that uid has to end too: Wine, box64 and the game itself
# run as the app's uid under other names (wineserver, start.exe, C:\...\game.exe), and
# pidof only finds the package's own process. Nothing is killed beyond the force-stop.
# -> WHY names what still runs.
stop_package() {
  WHY=
  am force-stop "$1" > /dev/null 2>&1
  n=0
  while :; do
    left=$(pidof "$1" 2>/dev/null); named=0
    if [ -z "$left" ] && [ -n "$2" ]; then
      named=1
      left=$(uid_procs "$2") || { WHY="cannot list the processes of $1"; return 1; }
      left=$(printf '%s\n' "$left" | awk 'NF { $1 = ""; sub(/^ +/, ""); n++; if (n <= 3) s = s (n > 1 ? ", " : "") $0 }
        END { if (n > 3) s = s ", ..."; print s }' | tr '\\' /)
    fi
    [ -z "$left" ] && return 0
    n=$((n + 1))
    if [ $n -gt "$STOP_WAIT" ]; then
      [ $named = 1 ] && WHY="still running: $left"
      return 1
    fi
    sleep 1
  done
}

# The processes of numeric uid $1, "<pid> <name>" per line. Fails when ps can't list
# them by uid (no UID column), so "none listed" is never taken for "none running".
uid_procs() {
  ps -A -o UID,PID,NAME > "$W/ps" 2>/dev/null
  head -n 1 "$W/ps" | grep -q UID || return 1
  awk -v u="$1" 'NR > 1 && $1 == u { $1 = ""; sub(/^ +/, ""); print }' "$W/ps"
}

# The uid that owns package $1's private folder, or nothing.
app_uid() {
  case $STAT_KIND in
    c) stat -c %u "$R/data/data/$1" 2>/dev/null ;;
    f) stat -f %u "$R/data/data/$1" 2>/dev/null ;;
  esac
}

rfail() {
  log "error $remu $1"
  say "restore failed: $1"
  return 1
}

# Order: check and unpack the snapshot privately, check it against its manifest,
# force-stop, wait, pre-restore snapshot, check the targets, copy, fix owners and labels.
restore_emu() {
  remu=$1; sid=$2
  rd=$R$DEST/$remu; meta=$rd/$sid.meta
  [ -f "$meta" ] || { rfail "no snapshot $sid"; return 1; }
  emu_spec "$remu" || { rfail "no usable EMU_$remu line"; return 1; }
  rpkg=$PKG
  fmt=$(meta_field "$meta" format)
  sstates=$(meta_field "$meta" states); [ "$sstates" = 1 ] || sstates=0
  sver=$(meta_field "$meta" version)
  case $fmt in
    tgz) [ -f "$rd/$sid.tar.gz" ] ;;
    dir) [ -d "$rd/$sid" ] ;;
    *) false ;;
  esac || { rfail "snapshot $sid has no archive"; return 1; }
  pc=0; ruid=
  if [ "$SAVES_SPEC" = @wine_saves ]; then
    pc=1
    # games_steam_cloud, for the Steam Cloud warning.
    [ "$GAMES_LOADED" = 1 ] || { need_lib savescript_games.sh restore && GAMES_LOADED=1; } || return 1
    ruid=$(app_uid "$rpkg")
    # An app's uid is 10000 or more (SB_APP_UID_MIN in the tests); with root's or a
    # system uid, "every process of it" would never end.
    case $ruid in ''|*[!0-9]*) ruid=0 ;; esac
    [ "$ruid" -ge "${SB_APP_UID_MIN:-10000}" ] || { rfail "cannot read the app's user from /data/data/$rpkg, nothing changed"; return 1; }
  fi
  restore_roots "$remu" "$sstates" "$meta"
  case $? in
    0) ;;
    1) log "error $remu unsafe snapshot ($WHY)"; say "restore failed: unsafe snapshot, nothing changed ($WHY)"; return 1 ;;
    *)
      # An imported PC snapshot of a container this device doesn't have goes in with
      # move; "needs-move" is a stable code for ThorSM (savescript_transfer.sh).
      case $pc:$(meta_field "$meta" reason):$WHY in
        "1:imported:the container of "*) rfail "needs-move: $WHY"; return 1 ;;
      esac
      rfail "${WHY:-no save folders configured}"; return 1 ;;
  esac

  prog unpack 0 0 -
  stage_snapshot "$rd" "$sid" "$fmt"
  case $? in
    0) ;;
    1) log "error $remu unsafe snapshot ($WHY)"; say "restore failed: unsafe snapshot, nothing changed ($WHY)"; return 1 ;;
    *) rfail "$WHY, nothing changed"; return 1 ;;
  esac
  prog check 0 0 -
  if ! check_manifest "$meta"; then
    log "error $remu snapshot damaged"; say "restore failed: snapshot damaged, nothing changed ($WHY)"; return 1
  fi
  [ "$SIZES_ONLY" = 1 ] && log "warn $remu snapshot $sid has no hashes to check, checked sizes"

  prog stop 0 0 -
  stop_package "$rpkg" "$ruid" || { rfail "$rpkg did not stop${WHY:+ ($WHY)}, nothing changed"; return 1; }

  SNAP_FORCE=1; SNAP_SUFFIX=-prerestore; SNAP_STATES=$sstates; PROG_SUB=prebackup
  snap_emu "$remu" prerestore
  case $RESULT in
    backup) pre=$SNAP_ID ;;
    missing) pre=none ;;
    *) rfail "pre-restore snapshot failed, nothing changed"; return 1 ;;
  esac

  plan_restore || { rfail "unsafe target: $WHY, nothing changed"; return 1; }
  apply_restore || { rfail "${WHY:+unsafe target: $WHY, }copy stopped after $RESTORED files; pre-restore snapshot $pre has the files from before"; return 1; }
  prog owners "$RESTORED" "$RESTORED" files
  fix_owners "$remu"
  if [ "$SAVES_SPEC" = @nxnative_saves ]; then
    refresh_work_copies || { rfail "${WHY:+unsafe target: $WHY, }could not refresh a .work folder; pre-restore snapshot $pre has the files from before"; return 1; }
    [ "$WORKS" = 0 ] || log "work $remu refreshed $WORKS .work folders from the restored saves"
  fi

  warn=none; cloud=
  [ "$sstates" = 1 ] && [ "$sver" != "$(installed_version "$rpkg")" ] && warn=version
  if [ $pc = 1 ]; then
    # Steam may sync its own copy over the restored save the next time the game starts.
    ncloud=0
    while IFS="$TAB" read -r u k; do
      games_steam_cloud "$k" "$u" || continue
      log "warn $remu $k in Steam Cloud, Steam may overwrite the restored save"
      ncloud=$((ncloud + 1))
    done < "$W/pcunits"
    [ $ncloud = 0 ] || { warn=steam_cloud; cloud="; Steam Cloud may overwrite $ncloud of these saves"; }
  fi
  skipped=
  if [ -s "$W/pcskipf" ]; then
    nskip=$(wc -l < "$W/pcskipf" | tr -d ' ')
    log "skip $remu $nskip files no longer backed up ($(awk 'NR > 1 { printf ", " } { printf "%s", $0 }' "$W/pcskipk"))"
    skipped="; $nskip files in folders no longer backed up were left out"
  fi
  log "restore $remu snap=$sid pre=$pre warn=$warn"
  say "restore: $remu $sid put back ($RESTORED files), pre-restore snapshot $pre$cloud$skipped"
}

cmd_restore() {
  if ! valid_id "$1" || ! valid_id "$2"; then
    say "restore failed: give an emulator id and a snapshot id"; return 2
  fi
  PROG_SUBJ=$1; PROG_ID=$2
  if ! lock_snap; then say "restore: a snapshot or restore is in progress"; return 1; fi
  MARKER=$R$RUN/restoring.$1
  echo $$ > "$MARKER"
  restore_emu "$1" "$2"
  rrc=$?
  rm -f "$MARKER"; MARKER=
  [ -n "$SRC" ] && [ "$SRC" = "$R$RUN/stage.$$" ] && rm -rf "$SRC"
  unlock_snap
  return $rrc
}
