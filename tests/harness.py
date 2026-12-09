"""Test harness for savescript_ctl.sh.

The tests run the shipped script unchanged against a fake device tree:
  - SB_ROOT points at a temporary folder; the script puts it in front of every absolute
    path (/data, /sdcard, /storage, /proc).
  - A folder of PATH shims stands in for Android tools (am, dumpsys, pidof, getprop,
    chown, chcon, restorecon, input). Each shim logs its call to shims.log.
  - The script folder (the one the launchers live in) is a copy of SAVESCRIPT/.

The shell comes from SAVESCRIPT_SHELL, else mksh, else dash, else sh.
"""
import os
import re
import shutil
import subprocess
import tarfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = os.path.join(ROOT, "SAVESCRIPT")
RUN = "/data/local/tmp/savescript"
REAL_TAR = shutil.which("tar")

SHIM_NAMES = ("am", "dumpsys", "pidof", "getprop", "chown", "chcon", "restorecon", "input")

# dumpsys prints "versionName=<v>" from $SB_ROOT/../dumpsys/<package>, if that file exists.
SHIM_BODY = {
    "dumpsys": 'if [ "$1" = package ] && [ -r "$SB_ROOT/../dumpsys/$2" ]; then\n'
               '  echo "    versionName=$(cat "$SB_ROOT/../dumpsys/$2")"\nfi\n',
    "getprop": 'echo "fake-$1"\n',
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

    def no_tar(self):
        self.shim("tar", "exit 127\n")

    # ---- running ----
    def env(self):
        # COPYFILE_DISABLE: macOS tar would add ._ AppleDouble files.
        return dict(os.environ, SB_ROOT=self.root, SB_SHIMLOG=self.shimlog, COPYFILE_DISABLE="1",
                    PATH=self.shims + os.pathsep + os.environ["PATH"])

    def run(self, *args):
        return subprocess.run([SHELL, os.path.join(self.here, "savescript_ctl.sh"), *args],
                              env=self.env(), capture_output=True, text=True, timeout=120)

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
