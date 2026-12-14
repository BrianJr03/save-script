# savescript_progress.sh - progress of the long commands (#97): now, restore, move,
# export, import, appbackup and apprestore. savescript_ctl.sh sources it for those
# commands when it is there (not for the watcher's snapshots) and calls prog_begin; the
# commands call prog and prog_run; cleanup calls prog_end. POSIX sh (dash, mksh, toybox).
#
# savescript_progress.txt (next to savescript_ctl.sh, a temp file then a rename) holds
# one tab separated line, rewritten as the run goes (format in docs/progress.md):
#   PROGRESS <unix time> <savescript version> <pid> <command> <subject> <id or ->
#            <phase> <done> <total> <unit> <part> <exit code or -> [<message>]
# Only the run that holds the snapshot lock writes it, or any run while none does, so a
# run refused as busy never overwrites the one at work. The last line of every run has
# phase done (exit code 0) or failed (any other code), with the status line as message.

PROGF=$HERE/savescript_progress.txt
PROG_EVERY=${SB_PROG_EVERY:-1}
PROG_POLL=${SB_PROG_POLL:-1}
PROG_BIG=${SB_PROG_BIG:-16777216}
PROG_NL='
'

# Starts the progress of command $1. Nothing is written yet.
prog_begin() {
  PROG_ON=1; PROG_CMD=$1; PROG_SUBJ=-; PROG_ID=-; PROG_PART=1/1; PROG_SUB=
  PROG_KEY=; PROG_LAST=0; PROG_D=0; PROG_T=0; PROG_U=-
}

# A dry run (plan) writes no progress.
prog_off() { PROG_ON=0; }

# True when this run may write: it holds the snapshot lock, or no live run does.
prog_mine() {
  pm_o=
  { read -r pm_o < "$LOCKD/pid"; } 2>/dev/null
  case $pm_o in ''|*[!0-9]*|"$$") return 0 ;; esac
  [ ! -d "$R$PROC/$pm_o" ]
}

# Writes the line: time $1, phase $2, done $3, total $4, unit $5, exit code $6, message $7.
prog_line() {
  pl_m=$7
  case $pl_m in *"$TAB"*|*"$PROG_NL"*) pl_m=$(printf '%s' "$pl_m" | tr '\t\n' '  ') ;; esac
  { printf 'PROGRESS\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s' "$1" "$VERSION" "$$" "$PROG_CMD" \
      "$PROG_SUBJ" "$PROG_ID" "$2" "$3" "$4" "$5" "$PROG_PART" "$6"
    [ -z "$pl_m" ] || printf '\t%s' "$pl_m"
    echo
  } > "$PROGF.tmp" 2>/dev/null && mv -f "$PROGF.tmp" "$PROGF" 2>/dev/null
  return 0
}

# Phase $1, done $2 of total $3 (0: not known), unit $4 (bytes, files or -), message $5.
# A new phase, subject or part is written at once; the same one at most every PROG_EVERY
# seconds. With PROG_SUB set (a snapshot or app backup taken first), the phase is
# PROG_SUB and $1 goes in front of the message.
prog() {
  [ "$PROG_ON" = 1 ] || return 0
  PROG_D=${2:-0}; PROG_T=${3:-0}; PROG_U=${4:--}
  pg_k="$PROG_SUBJ $PROG_PART $PROG_SUB $1"
  pg_t=$(date +%s)
  [ "$pg_k" = "$PROG_KEY" ] && [ $((pg_t - PROG_LAST)) -lt "$PROG_EVERY" ] && return 0
  prog_mine || return 0
  PROG_KEY=$pg_k; PROG_LAST=$pg_t
  [ -n "$PROG_SUB" ] && set -- "$PROG_SUB" "$2" "$3" "$4" "$1${5:+: $5}"
  prog_line "$pg_t" "$1" "$PROG_D" "$PROG_T" "$PROG_U" - "$5"
}

# Runs "$@" (output dropped) as phase $1 of $2 bytes. When that is PROG_BIG or more, it
# runs in the background and the bytes it has read so far (/proc/<pid>/io) are written
# every PROG_POLL seconds. -> its exit code.
prog_run() {
  pr_ph=$1; pr_t=$2; shift 2
  prog "$pr_ph" 0 "$pr_t" bytes
  if [ "$PROG_ON" != 1 ] || awk -v t="$pr_t" -v m="$PROG_BIG" 'BEGIN { exit !(t + 0 < m + 0) }'; then
    "$@" > /dev/null 2>&1
    return
  fi
  rm -f "$W/prog.pid" "$W/prog.rc"
  ( "$@" > /dev/null 2>&1 & echo $! > "$W/prog.pid"; wait $!; echo $? > "$W/prog.rc" ) &
  pr_sub=$!
  while [ ! -s "$W/prog.rc" ]; do
    sleep "$PROG_POLL"
    [ -s "$W/prog.rc" ] && break
    pr_r=$(awk '$1 == "rchar:" { print $2 }' "$R$PROC/$(cat "$W/prog.pid" 2>/dev/null)/io" 2>/dev/null)
    prog "$pr_ph" "$(awk -v r="${pr_r:-0}" -v t="$pr_t" \
      'BEGIN { if (r !~ /^[0-9]+$/) r = 0; if (r + 0 > t + 0) r = t; printf "%.0f\n", r }')" "$pr_t" bytes
  done
  wait "$pr_sub"
  pr_rc=$(cat "$W/prog.rc" 2>/dev/null)
  return "${pr_rc:-1}"
}

# Size of host file $1 in bytes, or 0.
prog_size() {
  case $STAT_KIND in
    c) ps_b=$(stat -c %s "$1" 2>/dev/null) ;;
    f) ps_b=$(stat -f %z "$1" 2>/dev/null) ;;
    *) ps_b=$(wc -c < "$1" 2>/dev/null | tr -d ' ') ;;
  esac
  case $ps_b in ''|*[!0-9]*) ps_b=0 ;; esac
  echo "$ps_b"
}

# The last line of the run, exit code $1: phase done (0) or failed, with done and total
# from the last line (done = total after a run that worked) and the status line.
prog_end() {
  [ "$PROG_ON" = 1 ] || return 0
  PROG_ON=0
  prog_mine || return 0
  if [ "$1" = 0 ]; then pe_ph=done; PROG_D=$PROG_T; else pe_ph=failed; fi
  pe_m=$SAY_LAST
  [ "$PROG_SIG" = 1 ] && pe_m=stopped
  PROG_SUB=
  prog_line "$(date +%s)" "$pe_ph" "$PROG_D" "$PROG_T" "$PROG_U" "$1" "$pe_m"
}
