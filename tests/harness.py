"""Test harness for savescript_ctl.sh.

The tests run the shipped script unchanged against a fake device tree:
  - SB_ROOT points at a temporary folder; the script puts it in front of every absolute
    path (/data, /sdcard, /storage, /proc).
  - A folder of PATH shims stands in for Android tools (am, dumpsys, pidof, getprop, pm,
    chown, chcon, restorecon, input, cmd). Each shim logs its call to shims.log.
  - The script folder (the one the launchers live in) is a copy of SAVESCRIPT/.

The shell comes from SAVESCRIPT_SHELL, else mksh, else dash, else sh.
"""
import os
import re
import shutil
import subprocess
import tarfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = os.path.join(ROOT, "SAVESCRIPT")
RUN = "/data/local/tmp/savescript"
REAL_TAR = shutil.which("tar")
REAL_LS = shutil.which("ls")
REAL_CHMOD = shutil.which("chmod")

SHIM_NAMES = ("am", "dumpsys", "pidof", "getprop", "chown", "chmod", "chcon", "restorecon", "input", "pm", "ps", "cmd")

# dumpsys package <p> prints $SB_ROOT/../dumpsys/<p>.full as it is, else "versionName=<v>"
# from $SB_ROOT/../dumpsys/<p>, if that file exists. dumpsys diskstats prints
# $SB_ROOT/../dumpsys/diskstats.
SHIM_BODY = {
    # cmd fails the way Android's does when $SB_ROOT/../cmd_fail exists.
    "cmd": 'if [ -e "$SB_ROOT/../cmd_fail" ]; then echo "Error occurred. Check logcat for details." >&2; exit 255; fi\n',
    "dumpsys": 'if [ "$1" = diskstats ]; then cat "$SB_ROOT/../dumpsys/diskstats" 2>/dev/null; exit 0; fi\n'
               'if [ "$1" = package ] && [ -r "$SB_ROOT/../dumpsys/$2.full" ]; then cat "$SB_ROOT/../dumpsys/$2.full"; exit 0; fi\n'
               'if [ "$1" = package ] && [ -r "$SB_ROOT/../dumpsys/$2" ]; then\n'
               '  echo "    versionName=$(cat "$SB_ROOT/../dumpsys/$2")"\nfi\n',
    # getprop answers from $SB_ROOT/../props/<name>, else "fake-<name>".
    "getprop": 'if [ -r "$SB_ROOT/../props/$1" ]; then cat "$SB_ROOT/../props/$1"; else echo "fake-$1"; fi\n',
    # am fails (rc 255, a line on stderr) when $SB_ROOT/../am_fail exists.
    # am force-stop ends the fake process unless a "stubborn" file exists.
    # With a <name>.linger file the process is still there for one more pidof.
    # It also ends the package's other processes (uid_running) unless <name>.stay exists.
    "am": 'if [ -e "$SB_ROOT/../am_fail" ]; then echo "Error: broadcast failed" >&2; exit 255; fi\n'
          'if [ "$1" = force-stop ] && [ ! -e "$SB_ROOT/../stubborn" ] && [ ! -e "$SB_ROOT/../pids/$2.linger" ]; then\n'
          '  rm -f "$SB_ROOT/../pids/$2"\nfi\n'
          'if [ "$1" = force-stop ] && [ ! -e "$SB_ROOT/../uidps/$2.stay" ]; then rm -f "$SB_ROOT/../uidps/$2"; fi\n',
    # chmod is real (logged like the others): the run folder's mode is checked.
    "chmod": f'exec "{REAL_CHMOD}" "$@"\n',
    # pm path lists every package as installed unless $SB_ROOT/../uninstalled/<name> exists,
    # with the lines in $SB_ROOT/../pmpath/<name> if that file exists.
    # pm list packages prints $SB_ROOT/../pm_list (it fails without one).
    "pm": 'if [ "$1" = path ] && [ ! -e "$SB_ROOT/../uninstalled/$2" ]; then\n'
          '  if [ -r "$SB_ROOT/../pmpath/$2" ]; then cat "$SB_ROOT/../pmpath/$2"; else echo "package:/data/app/$2/base.apk"; fi\nfi\n'
          'if [ "$1" = list ]; then cat "$SB_ROOT/../pm_list" 2>/dev/null || exit 1; fi\n',
    # pidof prints the pids in $SB_ROOT/../pids/<name> and logs what it answered.
    # With a <name>.seq file it answers from that instead, one line per call: "<pid> <adj>"
    # (it also writes that oom_score_adj) or "none"; past the last line, no process.
    "pidof": 'p="$SB_ROOT/../pids/$1"\n'
             'if [ -e "$p.seq" ]; then\n'
             '  line=$(head -n 1 "$p.seq"); tail -n +2 "$p.seq" > "$p.seq.tmp"; mv -f "$p.seq.tmp" "$p.seq"; out=\n'
             '  case $line in *" "*) out=${line%% *}; mkdir -p "$SB_ROOT/proc/$out"\n'
             '    echo "${line#* }" > "$SB_ROOT/proc/$out/oom_score_adj" ;; esac\n'
             'else\n'
             '  out=$(cat "$p" 2>/dev/null)\n'
             '  if [ -e "$p.linger" ]; then rm -f "$p.linger"; [ -e "$SB_ROOT/../stubborn" ] || rm -f "$p"; fi\n'
             'fi\n'
             'echo "pidof-> ${out:-none}" >> "$SB_SHIMLOG"\n[ -n "$out" ] && echo "$out"\n',
    # ps (-A -o PID,NAME) lists "<pid> <name>" for each pid in each $SB_ROOT/../pids/<name>
    # file. A <name>.seq file of a name with a ":" (a package's other process; pidof steps
    # the package's own) answers like pidof's, one line per call.
    # With UID in the columns (-o UID,PID,NAME) it lists "<uid> <pid> <name>" from each
    # $SB_ROOT/../uidps/<package> file instead (uid_running).
    "ps": 'case "$*" in *UID*) echo "  UID   PID NAME"\n'
          '  for f in "$SB_ROOT/../uidps"/*; do case $f in *.stay) ;; *) [ -f "$f" ] && cat "$f" ;; esac; done; exit 0 ;; esac\n'
          'echo "  PID NAME"\n'
          'for f in "$SB_ROOT/../pids"/*; do\n'
          '  [ -f "$f" ] || continue; n=${f##*/}\n'
          '  case $n in\n'
          '    *:*.seq) n=${n%.seq}; line=$(head -n 1 "$f"); tail -n +2 "$f" > "$f.tmp"; mv -f "$f.tmp" "$f"\n'
          '      case $line in *" "*) out=${line%% *}; mkdir -p "$SB_ROOT/proc/$out"\n'
          '        echo "${line#* }" > "$SB_ROOT/proc/$out/oom_score_adj"; echo "$out $n" ;; esac ;;\n'
          '    *.seq|*.linger|*.tmp) ;;\n'
          '    *) while read -r pid; do [ -n "$pid" ] && echo "$pid $n"; done < "$f" ;;\n'
          '  esac\n'
          'done\n',
}


def pick_shell():
    for name in (os.environ.get("SAVESCRIPT_SHELL"), "mksh", "dash", "sh"):
        if name and shutil.which(name):
            return shutil.which(name)
    raise SystemExit("no shell found")


SHELL = pick_shell()


def status_parse(text):
    """Python port of ThorSM's StatusFile.parse (data/script/StatusFile.kt)."""
    lines = [line.rstrip("\r") for line in text.split("\n")]
    if len(lines) < 2:
        return None
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\s+(.*)", lines[1])
    if not m:
        return None
    autostart = None
    if len(lines) > 2 and lines[2].startswith("autostart:"):
        autostart = lines[2][len("autostart:"):].strip() == "on"
    marker = next((i for i, line in enumerate(lines) if line.strip() == "Last lines of the log:"), -1)
    tail = "\n".join(lines[marker + 1:]).strip() if marker >= 0 else ""
    return {"time": m.group(1), "state": m.group(2).strip(), "autostart": autostart, "tail": tail}


class Device:
    def __init__(self, tmp):
        self.tmp = str(tmp)
        self.root = os.path.join(self.tmp, "root")
        self.here = os.path.join(self.tmp, "here")
        self.shims = os.path.join(self.tmp, "shims")
        self.shimlog = os.path.join(self.tmp, "shims.log")
        for d in (self.root, self.shims, os.path.join(self.tmp, "dumpsys"),
                  self.dev("/data/media/0"), self.dev("/proc")):
            os.makedirs(d, exist_ok=True)
        # /sdcard is the FUSE view of /data/media/0 on the device.
        os.symlink(self.dev("/data/media/0"), self.dev("/sdcard"))
        shutil.copytree(PACKAGE, self.here)
        for name in SHIM_NAMES:
            self.shim(name, SHIM_BODY.get(name, ""))
        self.extra_env = {}
        self.prop("sys.boot_completed", "1")
        # Internal storage is mounted once Android/ shows up in it.
        os.makedirs(self.dev("/data/media/0/Android"), exist_ok=True)

    # ---- files ----
    def dev(self, path):
        """The host path of a device path."""
        return self.root + path

    def put(self, path, content="x", mtime=None):
        host = self.dev(path)
        os.makedirs(os.path.dirname(host), exist_ok=True)
        with open(host, "w") as f:
            f.write(content)
        if mtime is not None:
            os.utime(host, (mtime, mtime))
        return host

    def conf(self, text, name="savescript.conf"):
        with open(os.path.join(self.here, name), "w") as f:
            f.write(text)

    def version(self, package, name):
        with open(os.path.join(self.tmp, "dumpsys", package), "w") as f:
            f.write(name)

    def user_apps(self, lines):
        """What pm list packages prints: lines like "package:<p> uid:<uid>"."""
        with open(os.path.join(self.tmp, "pm_list"), "w") as f:
            f.writelines(line + "\n" for line in lines)

    def app_dump(self, package, text):
        """dumpsys package <package> prints text as it is."""
        with open(os.path.join(self.tmp, "dumpsys", package + ".full"), "w") as f:
            f.write(text)

    def apk_paths(self, package, paths):
        """What pm path <package> prints: one package:<path> line per APK."""
        os.makedirs(os.path.join(self.tmp, "pmpath"), exist_ok=True)
        with open(os.path.join(self.tmp, "pmpath", package), "w") as f:
            f.writelines(f"package:{p}\n" for p in paths)

    def free_kb(self, kb):
        """df -k reports kb free on every folder."""
        self.shim("df", f'echo "Filesystem 1K-blocks Used Available Use% Mounted on"\n'
                        f'echo "/dev/fake 99999999 1 {kb} 1% /"\n')

    def diskstats(self, text):
        with open(os.path.join(self.tmp, "dumpsys", "diskstats"), "w") as f:
            f.write(text)

    def shim(self, name, body):
        path = os.path.join(self.shims, name)
        with open(path, "w") as f:
            f.write(f'#!/bin/sh\necho "{name} $*" >> "$SB_SHIMLOG"\n{body}')
        os.chmod(path, 0o755)

    def tar_mutating(self, path, times):
        """A tar that changes the device file 'path' on its first 'times' archive runs."""
        count = os.path.join(self.tmp, "tar_count")
        self.shim("tar", f'''case "$*" in *{RUN}/probe.*) exec "{REAL_TAR}" "$@" ;; esac
n=$(cat "{count}" 2>/dev/null || echo 0); n=$((n + 1)); echo $n > "{count}"
[ $n -le {times} ] && echo "changed $n" >> "{self.dev(path)}"
exec "{REAL_TAR}" "$@"
''')

    def passthrough(self, *names):
        """Shims that log each call with its arguments, then run the real tool (if any)."""
        for name in names:
            real = shutil.which(name)
            if real:
                self.shim(name, f'exec "{real}" "$@"\n')

    def no_tar(self):
        self.shim("tar", "exit 127\n")

    def no_hash(self):
        """md5sum and sha1sum missing: their shims fail the way a missing tool does."""
        for name in ("md5sum", "sha1sum"):
            self.shim(name, "exit 127\n")

    def tar_logged(self):
        """The real tar; the shim line logs every call."""
        self.shim("tar", f'exec "{REAL_TAR}" "$@"\n')

    def tar_create_fails(self):
        self.shim("tar", f'case "$*" in *{RUN}/probe.*) exec "{REAL_TAR}" "$@" ;; *" -cf "*|-cf*) exit 2 ;; esac\n'
                         f'exec "{REAL_TAR}" "$@"\n')

    def running(self, package, pid="4321", stubborn=False, linger=False):
        os.makedirs(os.path.join(self.tmp, "pids"), exist_ok=True)
        with open(os.path.join(self.tmp, "pids", package), "w") as f:
            f.write(pid + "\n")
        if linger:
            open(os.path.join(self.tmp, "pids", package + ".linger"), "w").close()
        if stubborn:
            open(os.path.join(self.tmp, "stubborn"), "w").close()

    def uid_running(self, package, uid, procs, stay=False):
        """Processes of package's uid that pidof doesn't see (Wine, box64): procs is a list of
        (pid, name). am force-stop ends them unless stay."""
        d = os.path.join(self.tmp, "uidps")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, package), "w") as f:
            f.writelines(f"{uid} {pid} {name}\n" for pid, name in procs)
        if stay:
            open(os.path.join(d, package + ".stay"), "w").close()

    def cmd_calls(self):
        """Each cmd call's arguments, joined by spaces as shims.log has them."""
        return [line[4:] for line in self.shim_calls() if line.startswith("cmd ")]

    def am_calls(self):
        """Each am call's arguments, joined by spaces as shims.log has them."""
        return [line[3:] for line in self.shim_calls() if line.startswith("am ")]

    def am_fails(self):
        """am fails from now on."""
        open(os.path.join(self.tmp, "am_fail"), "w").close()

    def cmd_fails(self):
        """cmd fails from now on."""
        open(os.path.join(self.tmp, "cmd_fail"), "w").close()

    def uninstalled(self, package):
        """pm no longer lists package."""
        os.makedirs(os.path.join(self.tmp, "uninstalled"), exist_ok=True)
        open(os.path.join(self.tmp, "uninstalled", package), "w").close()

    def adj_steps(self, package, pid, steps):
        """pidof answers once per call from steps: an oom_score_adj for pid, or None (gone)."""
        os.makedirs(os.path.join(self.tmp, "pids"), exist_ok=True)
        with open(os.path.join(self.tmp, "pids", package + ".seq"), "w") as f:
            f.writelines("none\n" if a is None else f"{pid} {a}\n" for a in steps)

    def labels(self, labels):
        """SELinux labels by device path, answered by an 'ls -Zd' shim (other ls calls are real)."""
        path = os.path.join(self.tmp, "labels")
        with open(path, "w") as f:
            for dev, label in labels.items():
                f.write(f"{self.dev(dev)}\t{label}\n")
        self.shim("ls", f'if [ "$1" = -Zd ]; then\n'
                        f'  awk -F "\\t" -v p="$2" \'$1 == p {{ print $2 " " p; found = 1 }} END {{ exit !found }}\' "{path}"; exit\n'
                        f'fi\nexec "{REAL_LS}" "$@"\n')

    def prop(self, name, value):
        os.makedirs(os.path.join(self.tmp, "props"), exist_ok=True)
        with open(os.path.join(self.tmp, "props", name), "w") as f:
            f.write(value + "\n")

    def adj(self, pid, value):
        """oom_score_adj of fake process pid."""
        self.put(f"/proc/{pid}/oom_score_adj", f"{value}\n")

    def gone(self, package):
        try:
            os.remove(os.path.join(self.tmp, "pids", package))
        except FileNotFoundError:
            pass

    def boot_file(self):
        return self.read(self.dev("/data/boot_start.sh"))

    def watch_pid(self):
        pid = self.read(self.dev(RUN + "/watch.lock/pid")).strip()
        return int(pid) if pid.isdigit() else None

    def wait_log(self, pattern, timeout=15, count=1):
        """Waits until 'count' log lines match regex 'pattern'; returns them."""
        rx = re.compile(pattern)
        end = time.time() + timeout
        while True:
            hits = [line for line in self.log_lines() if rx.search(line)]
            if len(hits) >= count or time.time() > end:
                return hits
            time.sleep(0.05)

    def mounts(self, text):
        with open(self.dev("/proc/mounts"), "w") as f:
            f.write(text)

    # ---- running ----
    def env(self):
        # COPYFILE_DISABLE: macOS tar would add ._ AppleDouble files.
        # The watcher knobs: fast checks, a cap so no test leaves one running, and a
        # fake /proc/<pid>/cmdline so "savescript_watch" matching works without /proc.
        # SB_RUN_UID: the run folder belongs to the test user, not root. SB_APP_UID_MIN: an
        # app's private folder is the test user's too (an app uid is 10000 or more).
        env = dict(os.environ, SB_ROOT=self.root, SB_SHIMLOG=self.shimlog, COPYFILE_DISABLE="1", SB_STOP_WAIT="1",
                   SB_RUN_UID=str(os.getuid()), SB_APP_UID_MIN="1",
                   SB_SH=SHELL, SB_FAKE_PROC="1", SB_WATCH_POLL="0.1", SB_WATCH_MAX="600", SB_BOOT_WAIT="20",
                   SB_INTERVAL_UNIT="1", SB_APP_POLL="0.1", PATH=self.shims + os.pathsep + os.environ["PATH"])
        env.update(self.extra_env)
        return env

    def run(self, *args, folder=None):
        """Runs savescript_ctl.sh from this device's script folder, or from 'folder'."""
        return subprocess.run([SHELL, os.path.join(folder or self.here, "savescript_ctl.sh"), *args],
                              env=self.env(), capture_output=True, text=True, timeout=120)

    def other_folder(self, name="other"):
        """A second copy of SAVESCRIPT/ (another version or install location)."""
        path = os.path.join(self.tmp, name)
        shutil.copytree(PACKAGE, path)
        return path

    def read(self, path):
        try:
            with open(path) as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def log(self):
        return self.read(self.dev(RUN + "/savescript_log.txt"))

    def log_lines(self):
        return [line for line in self.log().splitlines() if line]

    def status(self):
        return status_parse(self.read(os.path.join(self.here, "savescript_status.txt")))

    def status_in(self, folder):
        return status_parse(self.read(os.path.join(folder, "savescript_status.txt")))

    def list_lines(self):
        return self.read(os.path.join(self.here, "savescript_list.txt")).splitlines()

    def report(self):
        return self.read(os.path.join(self.here, "savescript_report.txt"))

    def shim_calls(self):
        return self.read(self.shimlog).splitlines()

    # ---- snapshots ----
    def snaps(self, emu, dest="/data/media/0/SaveBackups"):
        d = self.dev(f"{dest}/{emu}")
        if not os.path.isdir(d):
            return []
        return sorted(n[:-5] for n in os.listdir(d) if n.endswith(".meta"))

    def meta(self, emu, snap, dest="/data/media/0/SaveBackups"):
        text = self.read(self.dev(f"{dest}/{emu}/{snap}.meta"))
        head, _, manifest = text.partition("manifest:\n")
        fields = dict(line.split("=", 1) for line in head.splitlines() if "=" in line)
        return fields, [line.split("\t") for line in manifest.splitlines()]

    def archive_names(self, emu, snap, dest="/data/media/0/SaveBackups"):
        with tarfile.open(self.dev(f"{dest}/{emu}/{snap}.tar.gz")) as t:
            return sorted(m.name.rstrip("/") for m in t.getmembers() if m.isfile())
