"""Progress of the long commands (#97): savescript_progress.txt, docs/progress.md."""
import os
import shutil
import signal
import subprocess
import time

from harness import RUN, SHELL
from test_games import VERSION
from test_pc_move import GN_GTA, GTA_KEY, move, snap, thor  # noqa: F401 (fixture)
from test_transfer import carry, export, fake_a, fake_b  # noqa: F401 (fixtures)

FIELDS = ("tag", "time", "version", "pid", "cmd", "subject", "id", "phase", "done", "total", "unit", "part", "rc")


def progress_file(device):
    return os.path.join(device.here, "savescript_progress.txt")


def last(device):
    """The line in savescript_progress.txt as a dict (message under "msg")."""
    text = device.read(progress_file(device))
    assert text.endswith("\n") and text.count("\n") == 1, text
    return parse(text.rstrip("\n"))


def parse(line):
    f = line.split("\t")
    assert len(f) in (13, 14), f
    d = dict(zip(FIELDS, f))
    d["msg"] = f[13] if len(f) == 14 else ""
    return d


def record(device):
    """Keeps every line written (the mv of the temp file) in history()."""
    seen = os.path.join(device.tmp, "progress_seen")
    real = shutil.which("mv")
    device.shim("mv", f'case "$*" in *savescript_progress.txt.tmp*) cat "$2" >> "{seen}" ;; esac\nexec "{real}" "$@"\n')


def history(device):
    path = os.path.join(device.tmp, "progress_seen")
    return [parse(line) for line in device.read(path).splitlines()]


def phases(lines):
    """The phases in order, a repeat of the one before left out."""
    out = []
    for p in (d["phase"] for d in lines):
        if not out or out[-1] != p:
            out.append(p)
    return out


def check_line(d, cmd):
    assert d["tag"] == "PROGRESS" and d["version"] == VERSION and d["cmd"] == cmd
    assert d["time"].isdigit() and d["pid"].isdigit() and d["done"].isdigit() and d["total"].isdigit()
    assert d["unit"] in ("bytes", "files", "-")


# ---- now ----

def test_now_reports_each_phase_and_ends_with_done(saves):
    record(saves)
    r = saves.run("now")
    assert r.returncode == 0, saves.log()
    [sid] = saves.snaps("fake")
    lines = history(saves)
    for d in lines:
        check_line(d, "now")
        assert d["subject"] == "fake" and d["part"] == "1/1"
    assert len({d["pid"] for d in lines}) == 1
    assert phases(lines) == ["scan", "pack", "compress", "check", "write", "prune", "done"]
    running, end = lines[:-1], lines[-1]
    assert all(d["rc"] == "-" for d in running)
    pack = [d for d in lines if d["phase"] == "pack"][0]
    assert pack["unit"] == "bytes" and pack["total"] == str(len("save-1") + len("save-2"))
    assert end["rc"] == "0" and end["id"] == sid and end["msg"] == saves.status()["state"]
    assert end["done"] == end["total"]
    assert last(saves) == end


def test_now_counts_the_emulators(saves):
    saves.put("/data/media/0/Other/saves/o.srm", "o")
    saves.conf(open(os.path.join(saves.here, "savescript.conf")).read().replace("ENABLED=fake", "ENABLED=fake,other")
               + 'EMU_other="com.example.other|/sdcard/Other/saves|-"\nGAMES_other="_shared"\n')
    record(saves)
    assert saves.run("now").returncode == 0, saves.log()
    lines = history(saves)
    assert [(d["subject"], d["part"]) for d in lines if d["phase"] == "scan"] == [("fake", "1/2"), ("other", "2/2")]
    assert lines[-1]["phase"] == "done" and lines[-1]["part"] == "2/2"
    # Unchanged the second time: a scan each, then done.
    record(saves)
    os.remove(os.path.join(saves.tmp, "progress_seen"))
    assert saves.run("now").returncode == 0
    assert phases(history(saves)) == ["scan", "done"]


def test_a_failed_now_ends_with_failed_and_its_code(saves):
    saves.tar_create_fails()
    r = saves.run("now")
    assert r.returncode == 1
    end = last(saves)
    assert end["phase"] == "failed" and end["rc"] == "1" and end["msg"] == saves.status()["state"]
    assert end["msg"].startswith("now: 0 backed up")


def test_bad_arguments_end_with_failed_too(saves):
    assert saves.run("now", "all", "bogus").returncode == 2
    end = last(saves)
    assert (end["cmd"], end["subject"], end["phase"], end["rc"]) == ("now", "-", "failed", "2")
    assert end["msg"] == "now failed: 'bogus' is not a reason"


def test_a_run_refused_as_busy_leaves_the_running_ones_line(saves):
    lock = saves.dev(RUN + "/snap.lock")
    os.makedirs(lock)
    with open(os.path.join(lock, "pid"), "w") as f:
        f.write("4242\n")
    os.makedirs(saves.dev("/proc/4242"), exist_ok=True)
    before = "PROGRESS\t1\t0.1.7\t4242\trestore\tfake\tx\tcopy\t1\t2\tfiles\t1/1\t-\n"
    with open(progress_file(saves), "w") as f:
        f.write(before)
    assert saves.run("now").returncode == 3
    assert saves.run("restore", "fake", "2020-01-01_000000").returncode == 1
    assert saves.read(progress_file(saves)) == before


def test_the_watchers_snapshots_write_no_progress(saves):
    saves.extra_env["SAVESCRIPT_WATCHER"] = "999999"
    assert saves.run("now", "fake", "interval").returncode == 0, saves.log()
    assert len(saves.snaps("fake")) == 1
    assert not os.path.exists(progress_file(saves))


def test_a_missing_progress_lib_never_stops_a_command(saves):
    os.remove(os.path.join(saves.here, "savescript_progress.sh"))
    assert saves.run("now").returncode == 0, saves.log()
    assert len(saves.snaps("fake")) == 1
    assert not os.path.exists(progress_file(saves))


def test_other_commands_write_no_progress(saves):
    for args in (("list",), ("report",), ("prune",)):
        saves.run(*args)
    assert not os.path.exists(progress_file(saves))


def test_big_parts_are_polled_and_keep_the_exit_code(saves):
    saves.extra_env.update(SB_PROG_BIG="0", SB_PROG_POLL="0.1", SB_PROG_EVERY="0")
    real = shutil.which("gzip")
    saves.shim("gzip", f'sleep 1\nexec "{real}" "$@"\n')
    record(saves)
    assert saves.run("now").returncode == 0, saves.log()
    lines = history(saves)
    assert len([d for d in lines if d["phase"] == "compress"]) >= 3
    assert lines[-1]["phase"] == "done"
    # A command run that way still fails the run.
    saves.put("/data/media/0/Fake/saves/game one.srm", "changed")
    saves.tar_create_fails()
    assert saves.run("now").returncode == 1
    assert last(saves)["phase"] == "failed"


def test_a_stopped_run_says_so(saves):
    real = shutil.which("gzip")
    saves.shim("gzip", f'sleep 3\nexec "{real}" "$@"\n')
    p = subprocess.Popen([SHELL, os.path.join(saves.here, "savescript_ctl.sh"), "now"], env=saves.env(),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.time() + 10
    while time.time() < end and "\tcompress\t" not in saves.read(progress_file(saves)):
        time.sleep(0.05)
    p.send_signal(signal.SIGTERM)
    p.wait(timeout=10)
    d = last(saves)
    assert (d["phase"], d["rc"], d["msg"]) == ("failed", "1", "stopped")


# ---- restore ----

def test_restore_reports_files_and_the_snapshot_taken_first(saves):
    for i in range(5):
        saves.put(f"/data/media/0/Fake/saves/extra/{i}.srm", f"e{i}")
    assert saves.run("now").returncode == 0, saves.log()
    [sid] = saves.snaps("fake")
    saves.put("/data/media/0/Fake/saves/game one.srm", "newer")
    saves.extra_env["SB_PROG_EVERY"] = "0"
    record(saves)
    assert saves.run("restore", "fake", sid).returncode == 0, saves.log()
    lines = history(saves)
    for d in lines:
        check_line(d, "restore")
        assert (d["subject"], d["id"]) == ("fake", sid)
    assert phases(lines) == ["unpack", "check", "stop", "prebackup", "copy", "owners", "done"]
    pre = [d["msg"] for d in lines if d["phase"] == "prebackup"]
    assert pre[0] == "scan" and "pack" in pre and "write" in pre
    copy = [(d["done"], d["total"], d["unit"]) for d in lines if d["phase"] == "copy"]
    assert copy == [(str(i), "7", "files") for i in range(8)]
    assert lines[-1]["rc"] == "0" and lines[-1]["done"] == lines[-1]["total"] == "7"


def test_updates_of_one_phase_are_throttled(saves):
    for i in range(30):
        saves.put(f"/data/media/0/Fake/saves/many/{i}.srm", f"m{i}")
    assert saves.run("now").returncode == 0, saves.log()
    [sid] = saves.snaps("fake")
    saves.extra_env["SB_PROG_EVERY"] = "100"
    record(saves)
    assert saves.run("restore", "fake", sid).returncode == 0, saves.log()
    lines = history(saves)
    assert [(d["done"], d["total"]) for d in lines if d["phase"] == "copy"] == [("0", "32")]
    assert lines[-1]["phase"] == "done" and lines[-1]["done"] == "32"


def test_a_failed_restore_ends_with_failed(saves):
    assert saves.run("restore", "fake", "2020-01-01_000000").returncode == 1
    end = last(saves)
    assert (end["cmd"], end["subject"], end["id"], end["phase"], end["rc"]) == (
        "restore", "fake", "2020-01-01_000000", "failed", "1")
    assert end["msg"] == "restore failed: no snapshot 2020-01-01_000000"


# ---- move ----

def test_move_reports_progress_and_a_plan_writes_none(thor):
    s = snap(thor, "gamehub_lite")
    os.remove(progress_file(thor))
    assert move(thor, "gamehub_lite", s, GTA_KEY, "gamenative", GN_GTA, "plan").returncode == 0
    assert not os.path.exists(progress_file(thor))
    thor.extra_env["SB_PROG_EVERY"] = "0"
    record(thor)
    assert move(thor, "gamehub_lite", s, GTA_KEY, "gamenative", GN_GTA).returncode == 0, thor.log()
    lines = history(thor)
    for d in lines:
        check_line(d, "move")
        assert (d["subject"], d["id"]) == ("gamehub_lite", s)
    assert phases(lines) == ["unpack", "check", "stop", "prebackup", "copy", "owners", "done"]
    assert lines[-1]["total"] == "5" and lines[-1]["unit"] == "files"


# ---- export and import ----

def test_export_and_import_report_progress(fake_a, fake_b):
    record(fake_a)
    sid, path = export(fake_a, "fake")
    lines = history(fake_a)
    for d in lines:
        check_line(d, "export")
        assert (d["subject"], d["id"]) == ("fake", sid)
    assert phases(lines) == ["read", "write", "done"]
    assert lines[0]["unit"] == "bytes" and int(lines[0]["total"]) > 0
    f = carry(path, fake_b)
    assert fake_b.run("import", f, "plan").returncode == 0
    assert not os.path.exists(progress_file(fake_b))
    record(fake_b)
    assert fake_b.run("import", f).returncode == 0, fake_b.log()
    lines = history(fake_b)
    for d in lines:
        check_line(d, "import")
    assert phases(lines) == ["read", "unpack", "check", "write", "done"]
    assert [d["subject"] for d in lines] == ["-", "-"] + ["fake"] * (len(lines) - 2)
    assert lines[-1]["id"] == sid and lines[-1]["msg"] == fake_b.status()["state"]
    # The same file again is refused.
    assert fake_b.run("import", f).returncode == 1
    assert last(fake_b)["phase"] == "failed" and last(fake_b)["msg"].startswith("import failed: already imported")
