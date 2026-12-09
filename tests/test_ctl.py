import hashlib
import os
import re
import time

import pytest

from harness import RUN, SHELL, status_parse

LOG_TIME = r"\d{2}-\d{2} \d{2}:\d{2}:\d{2}"
BACKUP_RE = re.compile(LOG_TIME + r" backup (\S+) snap=(\S+) files=(\d+) changed=(\d+) bytes=(\d+) reason=(close|interval|manual)$")
SNAP_RE = re.compile(r"SNAP [A-Za-z0-9._-]+ \d{4}-\d{2}-\d{2}_\d{6}\S* \d+ \d+ \d+ \S+ [01]$")
ID_RE = re.compile(r"\d{4}-\d{2}-\d{2}_\d{6}$")


def test_shell_in_use():
    print("shell:", SHELL)


def test_now_writes_archive_and_meta(saves):
    r = saves.run("now")
    assert r.returncode == 0, r.stdout + r.stderr
    snaps = saves.snaps("fake")
    assert len(snaps) == 1 and ID_RE.match(snaps[0])
    fields, manifest = saves.meta("fake", snaps[0])
    assert fields["emu"] == "fake" and fields["package"] == "com.example.fake"
    assert fields["files"] == "2" and fields["states"] == "0" and fields["version"] == "1.2.3"
    assert fields["format"] == "tgz" and fields["reason"] == "manual"
    assert abs(int(fields["time"]) - time.time()) < 60
    size = os.path.getsize(saves.dev(f"/data/media/0/SaveBackups/fake/{snaps[0]}.tar.gz"))
    assert fields["bytes"] == str(size)
    # manifest: size, mtime, hash, uid, gid, mode, path (path last, spaces kept)
    paths = [row[-1] for row in manifest]
    assert paths == ["data/media/0/Fake/saves/game one.srm", "data/media/0/Fake/saves/sub/game2.srm"]
    assert all(len(row) == 7 for row in manifest)
    assert manifest[0][0] == "6" and manifest[0][2] == hashlib.md5(b"save-1").hexdigest()
    assert saves.archive_names("fake", snaps[0]) == paths
    line = saves.log_lines()[-1]
    m = BACKUP_RE.match(line)
    assert m and m.groups()[:4] == ("fake", snaps[0], "2", "2"), line
    assert any(c.startswith("dumpsys package com.example.fake") for c in saves.shim_calls())


def test_unchanged_is_skipped(saves):
    saves.run("now")
    r = saves.run("now")
    assert r.returncode == 0
    assert len(saves.snaps("fake")) == 1
    assert re.fullmatch(LOG_TIME + " skip fake unchanged", saves.log_lines()[-1])
    assert saves.status()["state"].startswith("now: 0 backed up, 1 unchanged")


def test_change_makes_new_snapshot(saves):
    saves.run("now")
    time.sleep(1.1)
    saves.put("/data/media/0/Fake/saves/game one.srm", "save-1 more")
    saves.put("/data/media/0/Fake/saves/new.srm", "n")
    saves.run("now")
    assert len(saves.snaps("fake")) == 2
    m = BACKUP_RE.match(saves.log_lines()[-1])
    assert m and m.group(3) == "3" and m.group(4) == "2"


def test_removed_file_counts_as_change(saves):
    saves.run("now")
    time.sleep(1.1)
    os.remove(saves.dev("/data/media/0/Fake/saves/sub/game2.srm"))
    saves.run("now")
    m = BACKUP_RE.match(saves.log_lines()[-1])
    assert m and m.group(3) == "1" and m.group(4) == "1"


def test_mtime_only_change_is_unchanged(saves):
    saves.run("now")
    for name in ("game one.srm", "sub/game2.srm"):
        os.utime(saves.dev(f"/data/media/0/Fake/saves/{name}"), (1700000000, 1700000000))
    saves.run("now")
    assert len(saves.snaps("fake")) == 1
    assert saves.log_lines()[-1].endswith("skip fake unchanged")


def test_same_size_and_mtime_edit_is_caught_by_hash(saves):
    saves.run("now")
    path = saves.dev("/data/media/0/Fake/saves/game one.srm")
    st = os.stat(path)
    saves.put("/data/media/0/Fake/saves/game one.srm", "save-9")
    os.utime(path, (st.st_atime, st.st_mtime))
    saves.run("now")
    m = BACKUP_RE.match(saves.log_lines()[-1])
    assert m and m.group(4) == "1", saves.log_lines()[-1]


def test_changed_count_leaves_out_mtime_only(saves):
    saves.run("now")
    time.sleep(1.1)
    os.utime(saves.dev("/data/media/0/Fake/saves/sub/game2.srm"), (1700000000, 1700000000))
    saves.put("/data/media/0/Fake/saves/game one.srm", "save-1 more")
    saves.run("now")
    m = BACKUP_RE.match(saves.log_lines()[-1])
    assert m and m.group(3) == "2" and m.group(4) == "1", saves.log_lines()[-1]


def test_unstable_keeps_previous(saves):
    saves.run("now")
    time.sleep(1.1)
    saves.put("/data/media/0/Fake/saves/game one.srm", "edited")
    saves.tar_mutating("/data/media/0/Fake/saves/game one.srm", times=99)
    r = saves.run("now")
    assert r.returncode == 1
    assert re.fullmatch(LOG_TIME + " unstable fake", saves.log_lines()[-1])
    assert len(saves.snaps("fake")) == 1
    left = os.listdir(saves.dev("/data/media/0/SaveBackups/fake"))
    assert not [n for n in left if "partial" in n], left
    assert "1 unstable" in saves.status()["state"]


def test_change_during_copy_retries_once(saves):
    saves.tar_mutating("/data/media/0/Fake/saves/game one.srm", times=1)
    r = saves.run("now")
    assert r.returncode == 0, saves.log()
    assert len(saves.snaps("fake")) == 1
    assert BACKUP_RE.match(saves.log_lines()[-1])
    assert "unstable" not in saves.log()


def test_missing_path_is_logged_not_fatal(device):
    device.conf("""SETTLE=0
EMU_gone="com.example.gone|/sdcard/Nope/saves|-"
EMU_fake="com.example.fake|/sdcard/Fake/saves|-"
GAMES_fake=_shared
""")
    device.put("/data/media/0/Fake/saves/a.srm", "a")
    r = device.run("now", "all")
    assert r.returncode == 0
    log = device.log()
    assert re.search(LOG_TIME + " missing gone /data/media/0/Nope/saves$", log, re.M)
    assert len(device.snaps("fake")) == 1
    assert "1 backed up" in device.status()["state"] and "1 missing" in device.status()["state"]


GONE_CONF = """SETTLE=0
EMU_gone="com.example.gone|/sdcard/Nope/saves|-"
EMU_fake="com.example.fake|/sdcard/Fake/saves|-"
GAMES_fake=_shared
"""


def test_missing_because_not_installed(device):
    device.conf(GONE_CONF)
    device.uninstalled("com.example.gone")
    device.put("/data/media/0/Fake/saves/a.srm", "a")
    assert device.run("now", "all").returncode == 0
    lines = device.log_lines()
    assert [line for line in lines if " missing " in line][0].endswith(" missing gone not installed")
    assert not [line for line in lines if "missing gone /" in line], lines
    assert "1 backed up" in device.status()["state"] and "1 missing" in device.status()["state"]
    pm = [c for c in device.shim_calls() if c.startswith("pm ")]
    assert pm == ["pm path com.example.gone"], "pm is asked only when nothing is there"


def test_not_installed_but_folder_there_is_backed_up(device):
    device.conf('SETTLE=0\nEMU_old="com.example.old|/sdcard/Old/saves|-"\nGAMES_old=_shared\n')
    device.uninstalled("com.example.old")
    device.put("/data/media/0/Old/saves/a.srm", "a")
    device.run("now")
    assert len(device.snaps("old")) == 1


def test_missing_path_logged_when_pm_cannot_run(device):
    device.conf(GONE_CONF)
    device.shim("pm", "exit 127\n")
    device.run("now", "all")
    assert re.search(LOG_TIME + " missing gone /data/media/0/Nope/saves$", device.log(), re.M)
    assert "not installed" not in device.log()


def test_resolver_that_finds_nothing_is_logged(device):
    os.remove(os.path.join(device.here, "savescript_resolve.sh"))
    device.conf('SETTLE=0\nEMU_fake="com.example.fake|@fake|-"\n')
    with open(os.path.join(device.here, "savescript_resolve.sh"), "w") as f:
        f.write("sb_res_fake() {\n  return 0\n}\n")
    device.run("now")
    assert device.log_lines()[-1].endswith(" missing fake no save folder found")
    assert "1 missing" in device.status()["state"]


SHARED_CONF = """SETTLE=0
ENABLED={enabled}
EMU_plus="com.example.plus|/sdcard/Shared/saves|-"
EMU_lime="com.example.lime|/storage/emulated/0/Shared/saves|-"
EMU_fake="com.example.fake|/sdcard/Fake/saves|-"
GAMES_plus=_shared
GAMES_lime=_shared
GAMES_fake=_shared
"""


def shared(device, enabled="plus,lime,fake", extra=""):
    device.conf(SHARED_CONF.format(enabled=enabled) + extra)
    device.put("/data/media/0/Shared/saves/game.sav", "s")
    device.put("/data/media/0/Fake/saves/a.srm", "a")


def test_shared_folder_backed_up_once(device):
    shared(device)
    assert device.run("now").returncode == 0, device.log()
    assert len(device.snaps("plus")) == 1 and device.snaps("lime") == [] and len(device.snaps("fake")) == 1
    assert re.search(LOG_TIME + " skip lime same folder as plus$", device.log(), re.M)
    assert device.status()["state"].startswith("now: 2 backed up, 1 unchanged, 0 missing")
    device.run("now")
    tail = [line.split(" ", 2)[2] for line in device.log_lines()[-3:]]
    assert tail == ["skip plus unchanged", "skip lime same folder as plus", "skip fake unchanged"]


def test_shared_folder_goes_to_the_first_enabled(device):
    shared(device, enabled="lime,plus")
    device.run("now")
    assert len(device.snaps("lime")) == 1 and device.snaps("plus") == []
    assert device.log_lines()[-1].endswith(" skip plus same folder as lime")


def test_shared_folder_list_and_restore_per_id(device):
    shared(device)
    device.run("now", "lime")
    lime_snap = device.snaps("lime")[0]
    time.sleep(1.1)
    device.put("/data/media/0/Shared/saves/game.sav", "s2")
    device.run("now")
    plus_snap = device.snaps("plus")[0]
    assert device.snaps("lime") == [lime_snap]
    device.run("list")
    ids = [tuple(line.split(" ")[1:3]) for line in device.list_lines()]
    assert ("lime", lime_snap) in ids and ("plus", plus_snap) in ids and len(ids) == 3, ids
    device.run("list", "lime")
    assert len(device.list_lines()) == 1
    assert device.run("restore", "lime", lime_snap).returncode == 0, device.log()
    assert open(device.dev("/data/media/0/Shared/saves/game.sav")).read() == "s"
    assert device.run("restore", "plus", plus_snap).returncode == 0, device.log()
    assert open(device.dev("/data/media/0/Shared/saves/game.sav")).read() == "s2"


def test_shared_folder_with_other_excludes_is_backed_up(device):
    shared(device, extra='EXCLUDE_lime="*.tmp"\n')
    device.run("now")
    assert len(device.snaps("plus")) == 1 and len(device.snaps("lime")) == 1
    assert "same folder" not in device.log()


def test_states_included_when_on(saves):
    saves.conf(open(os.path.join(saves.here, "savescript.conf")).read().replace("STATES=0", "STATES=1"))
    saves.run("now")
    snap = saves.snaps("fake")[0]
    fields, manifest = saves.meta("fake", snap)
    assert fields["states"] == "1" and fields["files"] == "3"
    assert "data/media/0/Fake/states/game one.state" in saves.archive_names("fake", snap)


def test_tarless_fallback_copies_folder(saves):
    saves.no_tar()
    r = saves.run("now")
    assert r.returncode == 0, saves.log()
    snap = saves.snaps("fake")[0]
    fields, _ = saves.meta("fake", snap)
    assert fields["format"] == "dir" and fields["bytes"] == "12"
    copy = saves.dev(f"/data/media/0/SaveBackups/fake/{snap}/data/media/0/Fake/saves/game one.srm")
    assert open(copy).read() == "save-1"
    saves.run("list")
    assert len(saves.list_lines()) == 1


NO_HASH = "tools: no md5sum or sha1sum, changes are found by size and modified time"


def test_without_hash_tools_size_and_mtime_find_changes(saves):
    saves.no_hash()
    srm = "/data/media/0/Fake/saves/game one.srm"
    os.utime(saves.dev(srm), (1765000000, 1765000000))
    r = saves.run("now")
    assert r.returncode == 0, saves.log()
    snap = saves.snaps("fake")[0]
    fields, manifest = saves.meta("fake", snap)
    assert fields["files"] == "2" and [row[2] for row in manifest] == ["-", "-"]
    assert sorted(saves.archive_names("fake", snap)) == [row[-1] for row in manifest]
    assert BACKUP_RE.match(saves.log_lines()[-1]).group(4) == "2"
    saves.run("now")
    assert saves.log_lines()[-1].endswith("skip fake unchanged")
    # Same content, new modified time: a change without a hash to tell otherwise.
    os.utime(saves.dev(srm), (1765000100, 1765000100))
    saves.run("now")
    m = BACKUP_RE.match(saves.log_lines()[-1])
    assert m and m.group(3) == "2" and m.group(4) == "1", saves.log_lines()[-1]
    # New content and size, the mtime set by hand: no sleep needed.
    saves.put(srm, "save-1 and more", mtime=1765000200)
    saves.run("now")
    m = BACKUP_RE.match(saves.log_lines()[-1])
    assert m and m.group(4) == "1", saves.log_lines()[-1]
    assert len(saves.snaps("fake")) == 3
    assert [line for line in saves.log_lines() if line.endswith(NO_HASH)] == [saves.log_lines()[0]]
    saves.run("report")
    assert " hash=none " in saves.report()


def test_hash_tool_present_logs_nothing_about_it(saves):
    saves.run("now")
    assert not [line for line in saves.log_lines() if NO_HASH in line]


def test_list_format(saves):
    saves.run("now")
    saves.put("/data/media/0/Other/s.sav", "o")
    saves.conf(open(os.path.join(saves.here, "savescript.conf")).read()
               .replace("ENABLED=fake", "ENABLED=") + 'EMU_other="com.example.other|/data/media/0/Other|-"\nGAMES_other=_shared\n')
    saves.run("now")
    assert "1 backed up, 1 unchanged" in saves.status()["state"]
    # junk that list must ignore
    os.makedirs(saves.dev("/data/media/0/SaveBackups/bad name"))
    saves.put("/data/media/0/SaveBackups/fake/orphan.meta", "time=1\n")
    r = saves.run("list")
    assert r.returncode == 0
    lines = saves.list_lines()
    assert len(lines) == 2, lines
    assert all(SNAP_RE.match(line) for line in lines), lines
    parts = lines[0].split(" ")
    assert parts[1] == "fake" and parts[5] == "2" and parts[6] == "1.2.3" and parts[7] == "0"
    assert lines[1].split(" ")[6] == "-"
    saves.run("list", "other")
    assert [line.split(" ")[1] for line in saves.list_lines()] == ["other"]
    assert saves.status()["state"].endswith("(snapshots: 1)")


def test_invalid_ids_rejected(saves):
    r = saves.run("now", "../etc")
    assert r.returncode == 2
    assert "not a valid emulator id" in saves.status()["state"]
    r = saves.run("list", "a/b")
    assert r.returncode == 2


def test_status_file_parses_with_thorsm_format(saves):
    saves.run("now")
    text = saves.read(os.path.join(saves.here, "savescript_status.txt"))
    assert text.splitlines()[0] == "SAVESCRIPT"
    st = status_parse(text)
    assert st is not None and st["autostart"] is False
    assert not st["state"].startswith("running")
    assert "backup fake" in st["tail"]


def test_autostart_state_reads_boot_file(saves):
    saves.put("/data/boot_start.sh",
              "sh /data/local/tmp/dropcache_body.sh plus > /dev/null 2>&1 &\n")
    saves.run("list")
    assert saves.status()["autostart"] is False
    saves.put("/data/boot_start.sh", "sh /data/local/tmp/dropcache_body.sh plus > /dev/null 2>&1 &\n"
              f"sh {RUN}/savescript_watch.sh >/dev/null 2>&1 & # savescript\n")
    saves.run("list")
    assert saves.status()["autostart"] is True


def test_report(saves):
    saves.run("now")
    r = saves.run("report")
    assert r.returncode == 0
    rep = saves.report()
    assert "== tools" in rep and "format=tgz" in rep
    assert "-- fake (enabled: yes) package=com.example.fake" in rep
    assert "saves ok /data/media/0/Fake/saves" in rep
    assert "states ok /data/media/0/Fake/states" in rep
    assert "backup fake" in rep
    assert "report written" in saves.status()["state"]


def test_config_parsing_and_never_rewritten(device):
    text = """# comment line
DEST=/sdcard/First  # trailing comment
DEST="/sdcard/My Backups"
SETTLE=abc
ENABLED=fake, other
EMU_fake='com.example.fake|/sdcard/Fake/saves|-'\r
GAMES_fake=_shared
#EMU_other="com.example.other|/sdcard/Other|-"
"""
    device.conf(text)
    device.put("/data/media/0/Fake/saves/a.srm", "a")
    before = hashlib.sha256(open(os.path.join(device.here, "savescript.conf"), "rb").read()).hexdigest()
    device.run("now")
    device.run("report")
    after = hashlib.sha256(open(os.path.join(device.here, "savescript.conf"), "rb").read()).hexdigest()
    assert before == after
    assert len(device.snaps("fake", dest="/data/media/0/My Backups")) == 1
    rep = device.report()
    assert "DEST=/sdcard/My Backups" in rep and "SETTLE=5" in rep
    assert "error other no usable EMU_other line" in device.log()


def test_example_used_without_conf(device):
    os.remove(os.path.join(device.here, "savescript.conf"))
    device.run("report")
    assert "savescript.conf.example" in device.report()
    assert "DEST=/sdcard/SaveBackups" in device.report()


def test_resolver_hook(device):
    os.remove(os.path.join(device.here, "savescript_resolve.sh"))
    device.conf('SETTLE=0\nEMU_fake="com.example.fake|@fake|-"\nGAMES_fake=_shared\n')
    # A stand-in resolver for this test only (the real one ships separately).
    with open(os.path.join(device.here, "savescript_resolve.sh"), "w") as f:
        f.write('sb_res_fake() {\n  [ "$1" = com.example.fake ] || return\n'
                '  echo /storage/emulated/0/Fake/saves\n  echo /data/media/0/Fake/gone\n}\n')
    device.put("/data/media/0/Fake/saves/a.srm", "a")
    r = device.run("now")
    assert r.returncode == 0, device.log()
    assert "missing fake /data/media/0/Fake/gone" in device.log()
    assert device.archive_names("fake", device.snaps("fake")[0]) == ["data/media/0/Fake/saves/a.srm"]


def test_resolver_absent_is_logged(device):
    device.conf('EMU_fake="com.example.fake|@fake|-"\n')
    os.remove(os.path.join(device.here, "savescript_resolve.sh"))
    device.run("now")
    assert "error fake no savescript_resolve.sh for @fake" in device.log()


def test_sd_card_paths_read_directly(device):
    device.conf('SETTLE=0\nEMU_sd="com.example.sd|/storage/3A0D-5000/Emu/saves|-"\nGAMES_sd=_shared\n')
    device.put("/storage/3A0D-5000/Emu/saves/x.sav", "x")
    device.run("now")
    snap = device.snaps("sd")[0]
    assert device.archive_names("sd", snap) == ["storage/3A0D-5000/Emu/saves/x.sav"]


def test_lock_respects_live_pid_via_sb_root(saves):
    lock = saves.dev(RUN + "/snap.lock")
    os.makedirs(lock)
    with open(lock + "/pid", "w") as f:
        f.write("4242\n")
    os.makedirs(saves.dev("/proc/4242"))
    r = saves.run("now")
    assert r.returncode == 3 and "another snapshot" in saves.status()["state"]
    os.rmdir(saves.dev("/proc/4242"))
    r = saves.run("now")
    assert r.returncode == 0 and len(saves.snaps("fake")) == 1
    assert not os.path.exists(lock)


def test_work_files_cleaned_up(saves):
    saves.run("now")
    left = os.listdir(saves.dev(RUN))
    assert left == ["savescript_log.txt"], left


EXCLUDE_CONF = """SETTLE=0
ENABLED=fake
EMU_fake="com.example.fake|/sdcard/Fake/saves|-"
GAMES_fake=_shared
EXCLUDE_fake="cache, */title/*/content ,*.tmp"
"""


def _excluded_tree(device):
    device.conf(EXCLUDE_CONF)
    device.put("/data/media/0/Fake/saves/keep.srm", "k")
    device.put("/data/media/0/Fake/saves/cache/big.bin", "c")
    device.put("/data/media/0/Fake/saves/x.tmp", "t")
    device.put("/data/media/0/Fake/saves/n3ds/title/0004/content/game.app", "g")
    device.put("/data/media/0/Fake/saves/n3ds/title/0004/data/save.bin", "s")


KEPT = ["data/media/0/Fake/saves/keep.srm", "data/media/0/Fake/saves/n3ds/title/0004/data/save.bin"]


def test_exclude_not_archived_and_not_a_change(device):
    _excluded_tree(device)
    assert device.run("now").returncode == 0, device.log()
    snap = device.snaps("fake")[0]
    assert device.archive_names("fake", snap) == KEPT
    fields, manifest = device.meta("fake", snap)
    assert fields["files"] == "2" and [row[-1] for row in manifest] == KEPT
    time.sleep(1.1)
    device.put("/data/media/0/Fake/saves/cache/big.bin", "changed")
    device.put("/data/media/0/Fake/saves/n3ds/title/0004/content/game.app", "changed")
    device.put("/data/media/0/Fake/saves/y.tmp", "new")
    device.run("now")
    assert len(device.snaps("fake")) == 1
    assert device.log_lines()[-1].endswith("skip fake unchanged")


def test_exclude_in_folder_fallback(device):
    _excluded_tree(device)
    device.no_tar()
    assert device.run("now").returncode == 0, device.log()
    snap = device.snaps("fake")[0]
    base = device.dev(f"/data/media/0/SaveBackups/fake/{snap}")
    found = sorted(os.path.relpath(os.path.join(d, f), base)
                   for d, _, files in os.walk(base) for f in files)
    assert found == KEPT


@pytest.mark.parametrize("fmt", ["tgz", "dir"])
def test_excluded_files_are_never_walked_or_read(device, fmt):
    _excluded_tree(device)
    if fmt == "dir":
        device.no_tar()
    device.passthrough("stat", "md5sum", "sha1sum", "cp")
    # A folder nobody may enter: reading it would fail the copy (or show in the log).
    locked = device.dev("/data/media/0/Fake/saves/cache/locked")
    device.put("/data/media/0/Fake/saves/cache/locked/secret.bin", "s")
    os.chmod(locked, 0)
    try:
        assert device.run("now").returncode == 0, device.log()
    finally:
        os.chmod(locked, 0o755)
    snap = device.snaps("fake")[0]
    assert [row[-1] for row in device.meta("fake", snap)[1]] == KEPT
    walked = [c for c in device.shim_calls() if c.split(" ")[0] in ("stat", "md5sum", "sha1sum", "cp")]
    assert any("keep.srm" in c for c in walked), walked
    for name in ("cache", "big.bin", "secret.bin", "x.tmp", "content/game.app"):
        assert not [c for c in walked if name in c], (name, walked)


def test_exclude_shown_in_report(device):
    _excluded_tree(device)
    device.run("report")
    assert "  exclude cache, */title/*/content ,*.tmp" in device.report()
