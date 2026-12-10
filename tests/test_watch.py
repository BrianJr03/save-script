"""The watcher (savescript_watch.sh) and start, stop, autostart, uninstall."""
import os
import re
import signal
import subprocess
import sys
import time

import pytest

from harness import REAL_TAR, RUN, SHELL

PKG = "com.example.fake"
PID = "5001"
GAME_PID = "5002"
CACHED = 905
BOOT = "/data/boot_start.sh"
OUR_LINE = f"sh {RUN}/savescript_watch.sh >/dev/null 2>&1 & # savescript"
AYN_LINE = "sh /data/local/tmp/dropcache_body.sh plus > /dev/null 2>&1 &"
LINUX_PROC = sys.platform.startswith("linux") and os.path.isdir("/proc/self")


def conf(device, settle=0, interval=0, extra=""):
    device.conf(f"""DEST=/sdcard/SaveBackups
SETTLE={settle}
INTERVAL={interval}
ENABLED=fake
EMU_fake="{PKG}|/sdcard/Fake/saves|-"
GAMES_fake=_shared
{extra}""")


def backups(device, reason=None):
    rx = r" backup fake snap=\S+ .* reason=" + (reason or r"\w+") + "$"
    return [line for line in device.log_lines() if re.search(rx, line)]


def start(device):
    r = device.run("start")
    assert r.returncode == 0, r.stdout + r.stderr + device.log()
    pid = device.watch_pid()
    assert pid and device.status()["state"] == f"running (pid {pid})"
    return pid


def watching(device):
    assert device.wait_log(r"watch: watching fake"), device.log()


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def open_app(device, adj=0):
    device.running(PKG, PID)
    device.adj(PID, adj)


# ---- open and close ----

def test_process_gone_counts_as_closed(saves):
    conf(saves)
    open_app(saves)
    start(saves)
    assert saves.wait_log(r" open fake$")
    saves.gone(PKG)
    assert saves.wait_log(r"reason=close$"), saves.log()
    time.sleep(0.5)
    assert len(backups(saves)) == 1


def test_open_at_start_is_not_a_close(saves):
    conf(saves)
    start(saves)
    watching(saves)
    time.sleep(0.5)
    assert not backups(saves) and not saves.wait_log(r" (open|closed) fake$", timeout=0)


def test_interval_snapshots_while_open(saves):
    conf(saves, interval=1)
    open_app(saves)
    start(saves)
    assert saves.wait_log(r" open fake$")
    assert saves.wait_log(r"reason=interval$"), saves.log()
    time.sleep(1.1)
    saves.put("/data/media/0/Fake/saves/game one.srm", "more")
    assert saves.wait_log(r"reason=interval$", count=2), saves.log()
    assert not backups(saves, "close")


def test_no_snapshot_while_restoring(saves):
    conf(saves)
    saves.put(f"{RUN}/restoring.fake", "777\n")
    os.makedirs(saves.dev("/proc/777"))
    open_app(saves)
    start(saves)
    watching(saves)
    time.sleep(0.5)
    saves.gone(PKG)
    time.sleep(0.8)
    assert not saves.wait_log(r" (open|closed) fake$", timeout=0)
    assert not backups(saves) and saves.snaps("fake") == []
    # The restore ends with the emulator closed: no close snapshot afterwards either.
    os.remove(saves.dev(f"{RUN}/restoring.fake"))
    time.sleep(0.8)
    assert not backups(saves)


def test_stale_restore_marker_is_ignored(saves):
    conf(saves)
    saves.put(f"{RUN}/restoring.fake", "778\n")
    open_app(saves)
    start(saves)
    assert saves.wait_log(r" open fake$")


def test_close_waits_for_a_busy_lock(saves):
    conf(saves)
    open_app(saves)
    start(saves)
    assert saves.wait_log(r" open fake$")
    lock = saves.dev(RUN + "/snap.lock")
    os.makedirs(lock)
    with open(lock + "/pid", "w") as f:
        f.write("4242\n")
    os.makedirs(saves.dev("/proc/4242"))
    saves.gone(PKG)
    assert saves.wait_log(r" closed fake$")
    time.sleep(0.6)
    assert not backups(saves)
    os.rmdir(saves.dev("/proc/4242"))
    assert saves.wait_log(r"reason=close$"), saves.log()


# ---- what counts as open: one pidof answer per check, the watcher run for that many ----

def checks(device, steps, extra="", game=False):
    """Runs the installed watcher in the foreground for exactly len(steps) checks. Each step
    is the emulator's oom_score_adj at that check, or None for no process. With game, the
    steps are those of its <package>:game process, and the package's own process sits
    cached throughout (Peanuts Native, #66). Returns the open, closed and backup log lines,
    without their times."""
    conf(device, extra=extra)
    assert device.run("autostart", "on").returncode == 0, device.log()  # installs the copy
    if game:
        open_app(device, CACHED)
        device.adj_steps(f"{PKG}:game", GAME_PID, steps)
    else:
        device.adj_steps(PKG, PID, steps)
    device.extra_env.update(SB_WATCH_MAX=str(len(steps)), SB_WATCH_POLL="0")
    r = subprocess.run([SHELL, device.dev(f"{RUN}/savescript_watch.sh")], env=device.env(),
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert len([c for c in device.shim_calls() if c.startswith("pidof-> ")]) == len(steps)
    assert len([c for c in device.shim_calls() if c.startswith("ps -A -o PID,NAME")]) == len(steps)
    events = [line.split(" ", 2)[2] for line in device.log_lines()]
    return [e for e in events if re.fullmatch(r"(open|closed) fake|backup fake .*", e)]


def closes(events):
    return [e for e in events if e.startswith("backup fake ") and e.endswith(" reason=close")]


@pytest.mark.parametrize("steps", [
    [0, 700, None, None],          # the file picker woke it: caller's adj for one check
    [0, None, 0, None, 0, 700],    # woken again and again, never twice in a row
    [700, 500, 900, None],         # started at a cached or service adj
    [150, 150, 150, 150, None],    # visible or perceptible, never in the foreground
])
def test_background_wakeup_is_not_an_open(saves, steps):
    assert checks(saves, steps) == []
    assert saves.snaps("fake") == []


def test_foreground_session_is_backed_up_on_close(saves):
    events = checks(saves, [0, 0, 0, None])
    assert events[:2] == ["open fake", "closed fake"] and len(closes(events)) == 1, events


@pytest.mark.parametrize("steps,events", [([0], []), ([0, 0], ["open fake"])])
def test_open_counts_from_the_second_foreground_check(saves, steps, events):
    assert checks(saves, steps) == events


def test_second_screen_counts_and_stays_open_below_close_adj(saves):
    events = checks(saves, [100, 100, 150, 199, 199, 200])
    assert events[:2] == ["open fake", "closed fake"] and len(closes(events)) == 1, events


@pytest.mark.parametrize("extra,steps", [
    ("OPEN_CHECKS=1\n", [0, None]),
    ("OPEN_ADJ=150\n", [150, 150, None]),
])
def test_open_settings(saves, extra, steps):
    events = checks(saves, steps, extra=extra)
    assert events[:2] == ["open fake", "closed fake"] and len(closes(events)) == 1, events


# ---- a game in its own process (#66): Peanuts Native runs it in <package>:game ----

def test_game_process_session_is_backed_up_on_close(saves):
    events = checks(saves, [0, 0, 0, None], game=True)
    assert events[:2] == ["open fake", "closed fake"] and len(closes(events)) == 1, events


@pytest.mark.parametrize("steps", [
    [0, 700, None, None],          # woken in the background for one check
    [CACHED, CACHED, None],        # cached like the package's own process
])
def test_game_process_in_the_background_is_not_an_open(saves, steps):
    assert checks(saves, steps, game=True) == []


def test_game_process_on_the_second_screen_stays_open_below_close_adj(saves):
    events = checks(saves, [0, 0, 150, 199, 200], game=True)
    assert events[:2] == ["open fake", "closed fake"] and len(closes(events)) == 1, events


def test_another_packages_process_is_not_counted(saves):
    """com.example.fake2:game and com.example.fake.helper only share the name's start."""
    for name, pid in ((f"{PKG}2:game", "5003"), (f"{PKG}.helper", "5004")):
        saves.running(name, pid)
        saves.adj(pid, 0)
    assert checks(saves, [None, None, None]) == []


def test_watcher_backs_up_when_the_game_process_ends(saves):
    """The running watcher: open while <package>:game is in the foreground, a close snapshot
    once it is gone, with the package's own process still cached."""
    conf(saves)
    open_app(saves, CACHED)
    saves.running(f"{PKG}:game", GAME_PID)
    saves.adj(GAME_PID, 0)
    start(saves)
    assert saves.wait_log(r" open fake$"), saves.log()
    saves.gone(f"{PKG}:game")
    assert saves.wait_log(r"reason=close$"), saves.log()
    time.sleep(0.5)
    assert len(backups(saves)) == 1


def test_close_with_no_games_chosen_takes_no_snapshot(saves):
    """Still watched (open and closed are logged), but the close snapshot is a no-op."""
    events = checks(saves, [0, 0, 0, None], extra="GAMES_fake=\n")
    assert events == ["open fake", "closed fake"], events
    assert [x for x in saves.log_lines() if x.endswith(" skip fake no games chosen")]
    assert saves.snaps("fake") == []


def same_size_edit(device):
    """Enables fake in place of none, in the file as it is now (start may have added
    emulators to it): same size, and the old mtime put back."""
    path = os.path.join(device.here, "savescript.conf")
    st = os.stat(path)
    with open(path) as f:
        text = f.read()
    assert "\nENABLED=none" in text
    with open(path, "w") as f:
        f.write(text.replace("\nENABLED=none", "\nENABLED=fake"))
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert os.path.getsize(path) == st.st_size


@pytest.mark.parametrize("tool", ["md5sum", "cksum"])
def test_config_edit_with_same_size_and_mtime_is_reread(saves, tool):
    if tool == "cksum":
        saves.shim("md5sum", "exit 127\n")  # no md5sum: the checksum comes from cksum
    conf(saves, extra="ENABLED=none\n")
    open_app(saves)
    start(saves)
    assert saves.wait_log(r"watch: watching none")
    time.sleep(0.5)
    same_size_edit(saves)
    assert saves.wait_log(r"watch config ", count=2), saves.log()
    assert saves.wait_log(r" open fake$"), saves.log()


# ---- boot ----

def test_waits_for_boot_completed(saves):
    conf(saves)
    saves.prop("sys.boot_completed", "0")
    start(saves)
    assert saves.wait_log(r"watch: started")
    time.sleep(1.5)
    assert not saves.wait_log(r"watch: watching", timeout=0)
    saves.prop("sys.boot_completed", "1")
    watching(saves)


def test_waits_for_internal_storage(saves):
    conf(saves)
    os.rmdir(saves.dev("/data/media/0/Android"))
    start(saves)
    time.sleep(1.5)
    assert not saves.wait_log(r"watch: watching", timeout=0)
    os.makedirs(saves.dev("/data/media/0/Android"))
    watching(saves)


def test_boot_wait_times_out(saves):
    conf(saves)
    saves.prop("sys.boot_completed", "0")
    saves.extra_env["SB_BOOT_WAIT"] = "1"
    start(saves)
    assert saves.wait_log(r"watch: boot not ready after 1s, watching anyway")
    watching(saves)


# ---- single instance, stop, status ----

def test_single_instance(saves):
    conf(saves)
    pid = start(saves)
    r = subprocess.run([SHELL, saves.dev(f"{RUN}/savescript_watch.sh")], env=saves.env(),
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0
    assert saves.wait_log(rf"watch: already running \(pid {pid}\)")
    assert saves.watch_pid() == pid and alive(pid)


def stale_lock(device, pid, cmdline):
    lock = device.dev(RUN + "/watch.lock")
    os.makedirs(lock)
    with open(lock + "/pid", "w") as f:
        f.write(f"{pid}\n")
    device.put(f"/proc/{pid}/cmdline", cmdline)


def test_stale_lock_with_dead_pid(saves):
    conf(saves)
    stale_lock(saves, 999999, f"sh {RUN}/savescript_watch.sh")
    pid = start(saves)
    assert pid != 999999
    assert saves.wait_log(r"watch: ended unexpectedly \(pid 999999\)$")


def test_boot_line_takes_over_a_stale_lock(saves):
    """With no ctl run first (autostart after a restart), the watcher clears the lock itself."""
    conf(saves)
    assert saves.run("autostart", "on").returncode == 0
    stale_lock(saves, 999999, f"sh {RUN}/savescript_watch.sh")
    p = subprocess.Popen([SHELL, saves.dev(f"{RUN}/savescript_watch.sh")], env=saves.env(),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        assert saves.wait_log(r"watch: stale lock \(pid 999999\) removed")
        watching(saves)
        assert saves.watch_pid() == p.pid
    finally:
        p.terminate()
        p.wait(timeout=10)


def test_watch_match_never_matches_a_now_run(saves):
    """A live pid whose command line is a one-shot ctl run is not the watcher."""
    conf(saves)
    me = os.getpid()
    stale_lock(saves, me, f"sh\0{saves.here}/savescript_ctl.sh\0now\0fake\0close\0")
    pid = start(saves)
    assert pid != me
    assert saves.wait_log(rf"watch: ended unexpectedly \(pid {me}\)$")


@pytest.mark.skipif(not LINUX_PROC, reason="needs a real /proc")
def test_real_cmdlines(saves):
    """On Linux: the watcher's real command line matches, a snapshot it runs does not."""
    conf(saves)
    out = os.path.join(saves.tmp, "cmdlines")
    real_tar = subprocess.run(["sh", "-c", "command -v tar"], capture_output=True, text=True).stdout.strip()
    saves.shim("tar", f'tr "\\000" " " < /proc/$PPID/cmdline >> "{out}"; echo >> "{out}"\nexec "{real_tar}" "$@"\n')
    open_app(saves)
    pid = start(saves)
    assert "savescript_watch" in open(f"/proc/{pid}/cmdline").read()
    assert saves.wait_log(r" open fake$")
    saves.gone(PKG)
    assert saves.wait_log(r"reason=close$"), saves.log()
    lines = [line for line in saves.read(out).splitlines() if "now fake close" in line]
    assert lines and all("savescript_watch" not in line for line in lines), lines


def test_stop_cleans_up(saves):
    conf(saves)
    pid = start(saves)
    watching(saves)
    r = saves.run("stop")
    assert r.returncode == 0
    assert not alive(pid) or not os.path.exists(saves.dev(f"/proc/{pid}"))
    for name in ("watch.lock", "watch.pid", "watch.state"):
        assert not os.path.exists(saves.dev(f"{RUN}/{name}")), name
    assert saves.status()["state"] == "stopped"
    assert saves.wait_log(r" stopped$") and saves.wait_log(rf"stop: watcher pid {pid} ended")


def test_stop_when_not_running(saves):
    r = saves.run("stop")
    assert r.returncode == 0
    assert saves.status()["state"] == "stopped"
    assert saves.log_lines()[-1].endswith("stop: not running")


def test_status_while_running(saves):
    conf(saves)
    open_app(saves)
    pid = start(saves)
    st = saves.status()
    assert st["state"] == f"running (pid {pid})" and st["autostart"] is False
    assert saves.wait_log(r" open fake$")
    saves.gone(PKG)
    assert saves.wait_log(r"reason=close$")
    time.sleep(0.3)
    st = saves.status()
    assert st["state"] == f"running (pid {pid})" and "reason=close" in st["tail"]
    saves.run("stop")
    assert saves.status()["state"] == "stopped"


# ---- a watcher killed without its trap (the firmware's root service restarting) ----

def kill_watcher(pid):
    os.kill(pid, signal.SIGKILL)
    end = time.time() + 10
    while alive(pid) and time.time() < end:
        time.sleep(0.05)
    assert not alive(pid)


def unexpected(device, pid=None):
    return device.wait_log(rf"watch: ended unexpectedly \(pid {pid or '[0-9]+'}\)$", timeout=0)


def test_killed_watcher_noticed_by_its_lock(saves):
    """The status line was rewritten after the start, so only the lock is left to tell."""
    conf(saves)
    pid = start(saves)
    watching(saves)
    assert saves.run("list").returncode == 0
    kill_watcher(pid)
    assert saves.run("now").returncode == 0
    assert saves.status()["state"].startswith("watcher ended unexpectedly; now: ")
    assert len(unexpected(saves, pid)) == 1
    assert saves.watch_pid() is None


def test_start_after_the_watcher_was_killed(saves):
    conf(saves)
    old = start(saves)
    watching(saves)
    kill_watcher(old)
    new = start(saves)
    assert new != old and alive(new)
    lines = saves.log_lines()
    noted = [i for i, x in enumerate(lines) if x.endswith(f"watch: ended unexpectedly (pid {old})")]
    started = next(i for i, x in enumerate(lines) if f"watch: started (pid {new})" in x)
    assert len(noted) == 1 and noted[0] < started, lines
    assert not saves.wait_log(r"stale lock", timeout=0)
    assert not os.path.exists(saves.dev(f"{RUN}/watch.work.{old}"))
    assert len(saves.wait_log(r"watch: watching fake", count=2)) == 2
    assert saves.status()["state"] == f"running (pid {new})"


def test_a_normal_stop_is_never_unexpected(saves):
    conf(saves)
    start(saves)
    watching(saves)
    start(saves)
    assert len(saves.wait_log(r"watch: watching fake", count=2)) == 2
    for cmd in ("stop", "report", "list", "stop", "start", "stop"):
        assert saves.run(cmd).returncode == 0, cmd
        assert "unexpectedly" not in saves.status()["state"], cmd
    assert saves.status()["state"] == "stopped"
    assert not saves.wait_log(r"unexpectedly", timeout=0)


def test_start_without_watch_file_fails(saves):
    os.remove(os.path.join(saves.here, "savescript_watch.sh"))
    r = saves.run("start")
    assert r.returncode == 1
    assert saves.status()["state"].startswith("start failed: savescript_watch.sh is missing")
    assert saves.watch_pid() is None


def test_now_rejects_bad_reason(saves):
    r = saves.run("now", "fake", "bogus")
    assert r.returncode == 2 and saves.snaps("fake") == []


# ---- autostart ----

AYN_FILE = f"#!/system/bin/sh\n\n{AYN_LINE}\n\n# keep me\necho other\n"


def test_autostart_on_off_keeps_other_lines(saves):
    saves.put(BOOT, AYN_FILE)
    assert saves.run("autostart", "on").returncode == 0
    assert saves.boot_file() == AYN_FILE + OUR_LINE + "\n"
    assert saves.status()["autostart"] is True and saves.status()["state"] == "autostart on"
    assert saves.run("autostart", "on").returncode == 0
    assert saves.boot_file().count(OUR_LINE) == 1
    assert saves.run("autostart", "off").returncode == 0
    assert saves.boot_file() == AYN_FILE
    assert saves.status()["autostart"] is False
    assert "error" not in saves.log()


def test_autostart_on_without_trailing_newline(saves):
    saves.put(BOOT, AYN_LINE)
    saves.run("autostart", "on")
    assert saves.boot_file() == f"{AYN_LINE}\n{OUR_LINE}\n"


def test_autostart_in_missing_file(saves):
    assert saves.run("autostart", "off").returncode == 0
    assert not os.path.exists(saves.dev(BOOT))
    assert saves.run("autostart", "on").returncode == 0
    assert saves.boot_file() == OUR_LINE + "\n"
    calls = saves.shim_calls()
    assert any(c.startswith("chmod 600 ") for c in calls) and any(c.startswith("chown 0:0 ") for c in calls)
    assert saves.run("autostart", "off").returncode == 0
    assert os.path.exists(saves.dev(BOOT)) and saves.boot_file() == ""


def test_autostart_keeps_mode_owner_and_label(saves):
    host = saves.put(BOOT, AYN_LINE + "\n")
    os.chmod(host, 0o600)
    label = "u:object_r:system_data_root_file:s0"
    saves.labels({BOOT: label})
    saves.run("autostart", "on")
    calls = saves.shim_calls()
    tmp = [c for c in calls if c.startswith("chcon ")]
    assert tmp and tmp[0].startswith(f"chcon {label} ") and ".boot_start.sh.savescript." in tmp[0]
    assert any(c.startswith("chmod 600 ") for c in calls)
    assert any(re.match(rf"chown {os.getuid()}:\d+ ", c) for c in calls)
    assert not [n for n in os.listdir(saves.dev("/data")) if n.startswith(".boot_start")]


def test_our_line_survives_aynramscript_remove(saves):
    saves.put(BOOT, AYN_LINE + "\n")
    saves.run("autostart", "on")
    host = saves.dev(BOOT)
    # AynRamScript's remove_boot_line and add_boot_line, as it runs them.
    script = (f'grep -v dropcache_body "{host}" > "{host}.tmp"; cat "{host}.tmp" > "{host}"; rm -f "{host}.tmp"\n'
              f'echo "{AYN_LINE}" >> "{host}"\n')
    subprocess.run([SHELL, "-c", script], check=True)
    assert saves.boot_file() == f"{OUR_LINE}\n{AYN_LINE}\n"
    assert "dropcache_body" not in OUR_LINE
    saves.run("autostart", "off")
    assert saves.boot_file() == AYN_LINE + "\n"


def test_start_heals_a_missing_line(saves):
    conf(saves)
    saves.put(BOOT, AYN_LINE + "\n")
    saves.run("autostart", "on")
    saves.put(BOOT, AYN_LINE + "\n")
    start(saves)
    assert saves.boot_file() == f"{AYN_LINE}\n{OUR_LINE}\n"
    assert saves.wait_log(r"autostart line was missing from /data/boot_start.sh, added again")
    assert saves.status()["autostart"] is True


def test_start_heals_with_autostart_on_in_conf(saves):
    conf(saves, extra="AUTOSTART=on\n")
    start(saves)
    assert saves.boot_file() == OUR_LINE + "\n"


def test_start_does_not_heal_when_conf_says_off(saves):
    conf(saves, extra="AUTOSTART=off\n")
    saves.put(BOOT, AYN_LINE + "\n")
    saves.run("autostart", "on")
    saves.put(BOOT, AYN_LINE + "\n")
    start(saves)
    assert saves.boot_file() == AYN_LINE + "\n"


def test_start_without_autostart_leaves_boot_file(saves):
    conf(saves)
    start(saves)
    assert not os.path.exists(saves.dev(BOOT))


# ---- uninstall ----

def test_uninstall_keeps_backups(saves):
    conf(saves)
    saves.run("now")
    snaps = saves.snaps("fake")
    assert len(snaps) == 1
    saves.put(BOOT, AYN_LINE + "\n")
    saves.run("autostart", "on")
    pid = start(saves)
    r = saves.run("uninstall")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not os.path.exists(saves.dev(RUN))
    assert saves.boot_file() == AYN_LINE + "\n"
    assert saves.snaps("fake") == snaps
    assert os.path.exists(saves.dev(f"/data/media/0/SaveBackups/fake/{snaps[0]}.tar.gz"))
    assert saves.status()["state"].startswith("uninstalled:")
    time.sleep(0.3)
    assert not alive(pid) or not os.path.exists(saves.dev(f"/proc/{pid}"))


def test_uninstall_refuses_during_a_snapshot(saves):
    lock = saves.dev(RUN + "/snap.lock")
    os.makedirs(lock)
    with open(lock + "/pid", "w") as f:
        f.write("4242\n")
    os.makedirs(saves.dev("/proc/4242"))
    r = saves.run("uninstall")
    assert r.returncode == 3 and "in progress" in saves.status()["state"]
    assert os.path.isdir(saves.dev(RUN))


# ---- the watcher runs only its own copies ----

CODE_FILES = ("savescript_ctl.sh", "savescript_resolve.sh", "savescript_games.sh", "savescript_restore.sh",
              "savescript_service.sh")


def with_fake_resolver(device):
    """An @ spec, so a snapshot sources savescript_resolve.sh."""
    with open(os.path.join(device.here, "savescript_resolve.sh"), "a") as f:
        f.write("\nsb_res_fake_saves() { echo /data/media/0/Fake/saves; }\n")
    conf(device, extra=f'EMU_fake="{PKG}|@fake_saves|-"\n')


def plant(device):
    """Makes the copies in the script folder (shared storage) leave a marker when they run."""
    for name in CODE_FILES:
        path = os.path.join(device.here, name)
        first, rest = open(path).read().split("\n", 1)
        with open(path, "w") as f:
            f.write(f'{first}\n: > "{device.tmp}/ran.{name}"\n{rest}')


def ran(device):
    return sorted(n for n in os.listdir(device.tmp) if n.startswith("ran."))


def test_watcher_never_runs_code_from_the_script_folder(saves):
    with_fake_resolver(saves)
    open_app(saves)
    start(saves)
    plant(saves)
    assert saves.wait_log(r" open fake$")
    saves.gone(PKG)
    assert saves.wait_log(r"backup fake .*reason=close$"), saves.log()
    assert ran(saves) == []
    assert len(saves.snaps("fake")) == 1
    # The snapshot still writes the status file in the script folder (after its log line).
    end = time.time() + 15
    while time.time() < end:
        st = saves.status()
        if st and " backup fake " in st["tail"]:
            break
        time.sleep(0.05)
    assert st and st["state"].startswith("running (pid ") and " backup fake " in st["tail"], st


def test_run_copy_of_ctl_sources_only_its_own_libs(saves):
    with_fake_resolver(saves)
    assert saves.run("autostart", "on").returncode == 0, saves.log()  # copies the code, no watcher
    plant(saves)
    env = dict(saves.env(), SAVESCRIPT_HERE=saves.here)
    r = subprocess.run([SHELL, saves.dev(f"{RUN}/savescript_ctl.sh"), "now", "fake", "close"], env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr + saves.log()
    assert ran(saves) == []
    assert re.search(r" backup fake snap=\S+ .*reason=close$", saves.log_lines()[-1]), saves.log()
    assert saves.status()["state"].startswith("now: 1 backed up")


def test_start_installs_new_code_and_logs_it_once(saves):
    conf(saves)
    start(saves)
    updated = r"watch: code updated$"
    assert len(saves.wait_log(updated, timeout=0)) == 1  # the first install
    start(saves)
    assert len(saves.wait_log(updated, timeout=0)) == 1  # same code: nothing to say
    here_resolver = os.path.join(saves.here, "savescript_resolve.sh")
    with open(here_resolver, "a") as f:
        f.write("\n# a newer version\n")
    run_resolver = saves.dev(f"{RUN}/savescript_resolve.sh")
    assert open(run_resolver).read() != open(here_resolver).read()  # only start copies it
    start(saves)
    assert len(saves.wait_log(updated, timeout=0)) == 2
    assert open(run_resolver).read() == open(here_resolver).read()


# ---- the run folder's owner and mode ----

def run_mode(device):
    return os.stat(device.dev(RUN)).st_mode & 0o777


def run_watcher_once(device, **env):
    """The watcher started straight from the run folder, for one check."""
    return subprocess.run([SHELL, device.dev(f"{RUN}/savescript_watch.sh")],
                          env=dict(device.env(), SB_WATCH_MAX="1", **env), capture_output=True, text=True, timeout=60)


def test_run_folder_is_made_700(saves):
    assert saves.run("report").returncode == 0
    assert run_mode(saves) == 0o700
    assert not [line for line in saves.log_lines() if "fixed" in line]


def test_wrong_run_folder_mode_is_fixed_and_logged(saves):
    os.makedirs(saves.dev(RUN))
    os.chmod(saves.dev(RUN), 0o755)
    assert saves.run("now").returncode == 0, saves.log()
    assert run_mode(saves) == 0o700
    assert saves.log_lines()[0].endswith(f"fixed {RUN} (was owner {os.getuid()}, mode 755)")
    assert len(saves.snaps("fake")) == 1


def test_watcher_start_fixes_the_run_folder(saves):
    conf(saves)
    assert saves.run("autostart", "on").returncode == 0, saves.log()  # installs the code
    os.chmod(saves.dev(RUN), 0o777)
    r = run_watcher_once(saves)
    assert r.returncode == 0, r.stdout + r.stderr + saves.log()
    assert run_mode(saves) == 0o700
    assert saves.wait_log(rf"watch: fixed {RUN} \(was owner {os.getuid()}, mode 777\)$", timeout=0)
    assert saves.wait_log(r"watch: started", timeout=0)


@pytest.mark.skipif(os.getuid() == 0, reason="root can give the folder to root")
def test_run_folder_that_cannot_be_fixed_is_refused(saves):
    conf(saves)
    assert saves.run("autostart", "on").returncode == 0, saves.log()
    saves.extra_env["SB_RUN_UID"] = "0"  # it must be root's, and the test user can't chown it
    r = saves.run("now")
    assert r.returncode == 1
    why = f"{RUN} has owner {os.getuid()} and mode 700, which cannot be fixed"
    assert saves.log_lines()[-1].endswith(f"error {why}")
    assert saves.status()["state"] == f"now refused: {why}"
    assert saves.snaps("fake") == []
    assert saves.run("start").returncode == 1 and saves.watch_pid() is None
    r = run_watcher_once(saves)
    assert r.returncode == 1
    assert saves.log_lines()[-1].endswith(f"error watch: {RUN} has owner {os.getuid()}, mode 700, which cannot be fixed; not starting")
    assert not saves.wait_log(r"watch: started", timeout=0)


def test_run_folder_link_is_refused(saves):
    elsewhere = saves.dev("/data/local/elsewhere")
    os.makedirs(elsewhere)
    os.makedirs(os.path.dirname(saves.dev(RUN)), exist_ok=True)
    os.symlink(elsewhere, saves.dev(RUN))
    r = saves.run("now")
    assert r.returncode == 1
    assert saves.status()["state"] == f"now refused: {RUN} is a link"
    assert os.listdir(elsewhere) == []  # no work files, no log written through the link
    assert saves.snaps("fake") == []


# ---- start replaces a running watcher ----

def test_start_from_another_folder_replaces_the_watcher(saves):
    conf(saves)
    old = start(saves)
    watching(saves)
    other = saves.other_folder()
    with open(os.path.join(other, "savescript.conf"), "w") as f:
        f.write(f'SETTLE=0\nINTERVAL=0\nENABLED=fake2\nEMU_fake2="{PKG}|/sdcard/Fake/saves|-"\nGAMES_fake2=_shared\n')
    r = saves.run("start", folder=other)
    assert r.returncode == 0, r.stdout + r.stderr + saves.log()
    new = saves.watch_pid()
    assert new and new != old and not alive(old)
    assert saves.wait_log(rf"start: replacing watcher pid {old}")
    assert saves.wait_log(rf"watch config {re.escape(other)}/savescript.conf")
    assert saves.wait_log(r"watch: watching fake2")
    assert saves.read(saves.dev(f"{RUN}/home")).strip() == other
    st = saves.status_in(other)
    assert st["state"] == f"running (pid {new})"
    assert saves.status()["state"] == "stopped"
    # The new watcher snapshots by the other folder's config.
    open_app(saves)
    assert saves.wait_log(r" open fake2$")
    saves.gone(PKG)
    assert saves.wait_log(r"backup fake2 .*reason=close$"), saves.log()


def test_start_from_the_same_folder_restarts(saves):
    conf(saves)
    old = start(saves)
    watching(saves)
    new = start(saves)
    assert new != old and not alive(old)
    assert saves.wait_log(rf"start: replacing watcher pid {old}")
    assert saves.wait_log(rf"watch: started \(pid {new}\)")
    assert len(saves.wait_log(r"watch: watching fake", count=2)) == 2
    assert saves.status()["state"] == f"running (pid {new})"
    assert not saves.wait_log(r"stale lock", timeout=0)
    assert sorted(n for n in os.listdir(saves.dev(RUN)) if n.startswith("watch.work.")) == [f"watch.work.{new}"]
    # Still exactly one watcher, and it still works.
    open_app(saves)
    assert saves.wait_log(r" open fake$")
    saves.gone(PKG)
    assert saves.wait_log(r"reason=close$"), saves.log()


def test_start_waits_for_a_snapshot_in_progress(saves):
    conf(saves)
    started = os.path.join(saves.tmp, "tar_started")
    saves.shim("tar", f'''case "$*" in *{RUN}/probe.*) exec "{REAL_TAR}" "$@" ;; esac
: > "{started}"; sleep 2
exec "{REAL_TAR}" "$@"
''')
    open_app(saves)
    old = start(saves)
    assert saves.wait_log(r" open fake$")
    saves.gone(PKG)
    end = time.time() + 15
    while not os.path.exists(started) and time.time() < end:
        time.sleep(0.05)
    assert os.path.exists(started), saves.log()
    r = saves.run("start")
    assert r.returncode == 0, r.stdout + r.stderr + saves.log()
    new = saves.watch_pid()
    assert new != old and not alive(old)
    lines = saves.log_lines()
    wait = next(i for i, x in enumerate(lines) if "start: waiting for a snapshot or restore to finish" in x)
    done = next(i for i, x in enumerate(lines) if x.endswith("reason=close"))
    replace = next(i for i, x in enumerate(lines) if f"start: replacing watcher pid {old}" in x)
    assert wait < done < replace, lines
    snap = saves.snaps("fake")[0]
    assert saves.archive_names("fake", snap) == ["data/media/0/Fake/saves/game one.srm",
                                                 "data/media/0/Fake/saves/sub/game2.srm"]
    assert not [n for n in os.listdir(saves.dev("/data/media/0/SaveBackups/fake")) if ".partial" in n]
    assert saves.status()["state"] == f"running (pid {new})"


def test_start_refuses_during_a_restore(saves):
    conf(saves)
    old = start(saves)
    watching(saves)
    lock = saves.dev(RUN + "/snap.lock")
    os.makedirs(lock)
    with open(lock + "/pid", "w") as f:
        f.write("4242\n")
    os.makedirs(saves.dev("/proc/4242"))
    saves.put(f"{RUN}/restoring.fake", "4242\n")
    saves.extra_env["SB_LOCK_WAIT"] = "1"
    r = saves.run("start")
    assert r.returncode == 3
    assert saves.status()["state"] == "start: a snapshot or restore is in progress, try again"
    assert saves.wait_log(rf"start: a snapshot or restore is still in progress, watcher pid {old} left running")
    assert saves.watch_pid() == old and alive(old)
    assert open(lock + "/pid").read() == "4242\n"
    assert os.path.exists(saves.dev(f"{RUN}/restoring.fake"))
    # Once the restore is over, start replaces it.
    os.remove(saves.dev(f"{RUN}/restoring.fake"))
    os.rmdir(saves.dev("/proc/4242"))
    new = start(saves)
    assert new != old and not alive(old)
