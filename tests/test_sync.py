"""Save sync between the Switch 2 ports (#112): savescript_sync.sh, the "sync" command and
the watcher's hooks. Banana Native and Asterwake keep one folder per title id (plus
<tid>_device and the .work copies) in Android/data/<package>/files/saves."""
import hashlib
import os
import re
import shutil
import time

import pytest

from harness import REAL_TAR, RUN

BN_PKG = "dev.bananative.android"
AW_PKG = "dev.asterwake.android"
PN_PKG = "dev.nxnative.android.peanuts"
TID = "0100ABCD12345000"
OTHER = "0100FFFF00000000"
DEST = "/data/media/0/SaveBackups"
BN_PID = "6101"
AW_PID = "6102"
GROUP = f'SYNC_g1="bananative={TID}|asterwake={TID}"'

def saves(pkg):
    return f"/data/media/0/Android/data/{pkg}/files/saves"


def conf(device, groups=(GROUP,), enabled="peanuts,bananative,asterwake", games=None, extra=""):
    games = {"peanuts": TID, "bananative": TID, "asterwake": TID} if games is None else games
    lines = ["DEST=/sdcard/SaveBackups", "SETTLE=0", "INTERVAL=0", "OPEN_CHECKS=1", f"ENABLED={enabled}",
             f'EMU_peanuts="{PN_PKG}|@nxnative_saves|-"',
             f'EMU_bananative="{BN_PKG}|@nxnative_saves|-"',
             f'EMU_asterwake="{AW_PKG}|@nxnative_saves|-"']
    lines += [f'GAMES_{e}="{k}"' for e, k in games.items()]
    lines += list(groups)
    device.conf("\n".join(lines) + "\n" + extra)


def nx_save(device, pkg, text, tid=TID):
    """One game's save as the apps keep it: <tid>/, <tid>_device/, their .work copies and a .lock."""
    for folder in (tid, tid + ".work"):
        device.put(f"{saves(pkg)}/{folder}/0/progress.sav", f"{text} progress")
        device.put(f"{saves(pkg)}/{folder}/config.sav", f"{text} config")
    for folder in (tid + "_device", tid + "_device.work"):
        device.put(f"{saves(pkg)}/{folder}/rp.dat", f"{text} device")
    device.put(f"{saves(pkg)}/{tid}.lock", "")


def play(device, pkg, text, tid=TID):
    """The game writes a new save (the app commits <tid>.work into <tid>)."""
    for folder in (tid, tid + ".work"):
        device.put(f"{saves(pkg)}/{folder}/0/progress.sav", f"{text} progress")


def tree_md5(device, pkg):
    h = hashlib.md5()
    root = device.dev(saves(pkg))
    for d, _, files in sorted(os.walk(root)):
        for f in sorted(files):
            p = os.path.join(d, f)
            h.update(os.path.relpath(p, root).encode())
            h.update(open(p, "rb").read())
    return h.hexdigest()


def progress(device, pkg, folder=TID):
    return device.read(device.dev(f"{saves(pkg)}/{folder}/0/progress.sav"))


def ledger(device, gid="g1"):
    out = {}
    for line in device.read(device.dev(f"{DEST}/_sync/{gid}.state")).splitlines():
        f = line.split("\t")
        if f[0] == "MEMBER":
            out[f[1]] = f[3]
        else:
            out[f[0]] = f[1:]
    return out


def sync_txt(device):
    return [line.split("\t") for line in device.read(os.path.join(device.here, "savescript_sync.txt")).splitlines()]


def request(device, src, gid="g1", plan=False, force=False):
    with open(os.path.join(device.here, "savescript_sync_request.txt"), "w") as f:
        f.write(f"GROUP\t{gid}\n" + ("UNDO\t1\n" if src == "undo" else f"SRC\t{src}\n") + ("FORCE\t1\n" if force else ""))
    return device.run("sync", "request", *(["plan"] if plan else []))


def sync_lines(device):
    return [line for line in device.log_lines() if re.search(r" (sync|skip sync|warn sync|error sync) ", line)]


def is_open(device, pkg, pid):
    device.running(pkg, pid)
    device.adj(pid, 0)


@pytest.fixture
def nx(device):
    conf(device)
    for pkg in (BN_PKG, AW_PKG, PN_PKG):
        os.makedirs(device.dev(saves(pkg)), exist_ok=True)
    nx_save(device, BN_PKG, "bn1")
    nx_save(device, BN_PKG, "bn-other", tid=OTHER)
    nx_save(device, AW_PKG, "aw-other", tid=OTHER)
    return device


@pytest.fixture
def linked(nx):
    """g1 linked from Banana Native: both apps hold bn1."""
    r = request(nx, "bananative")
    assert r.returncode == 0, (r.stdout, nx.log(), sync_txt(nx))
    assert progress(nx, AW_PKG) == "bn1 progress"
    return nx


# ---- first link ----

def test_first_link_only_through_request(nx):
    aw = tree_md5(nx, AW_PKG)
    assert nx.run("now", "bananative", "close").returncode == 0
    assert nx.run("sync", "g1", "close").returncode == 0
    assert tree_md5(nx, AW_PKG) == aw
    assert not os.path.exists(nx.dev(f"{DEST}/_sync"))
    assert sync_lines(nx) == []
    assert nx.snaps("asterwake") == []


def test_request_plan_changes_nothing(nx):
    aw = tree_md5(nx, AW_PKG)
    r = request(nx, "bananative", plan=True)
    assert r.returncode == 0, nx.log()
    assert sync_txt(nx)[0][3] == "plan"
    assert ["GROUP", "g1", "error", "never_synced"] in sync_txt(nx)
    assert tree_md5(nx, AW_PKG) == aw and nx.snaps("asterwake") == []
    assert not os.path.exists(nx.dev(f"{DEST}/_sync"))


def test_request_links_the_group(linked):
    nx = linked
    pre = [s for s in nx.snaps("asterwake") if s.endswith("-presync")]
    assert len(pre) == 1
    # Only the game was copied: the other game in Asterwake is as it was.
    assert progress(nx, AW_PKG, OTHER) == "aw-other progress"
    led = ledger(nx)
    assert led["STATE"] == ["ok", "-"]
    assert led["bananative"] == led["asterwake"] != "-"
    assert led["LAST"][1:] == ["bananative", "asterwake", pre[0]]
    assert re.search(rf" sync g1 {TID} bananative -> asterwake pre={pre[0]} files=\d+ kept=\d+$", nx.log(), re.M)
    out = sync_txt(nx)
    assert out[0][0] == "SYNC" and out[0][3] == "done"
    assert ["GROUP", "g1", "ok", "-"] in out
    members = [line for line in out if line[0] == "MEMBER"]
    assert [m[2] for m in members] == ["bananative", "asterwake"]
    assert all(m[4] == "1" and m[7] == "0" and m[6] != "-" for m in members), members


def test_request_refuses_an_open_app(nx):
    is_open(nx, AW_PKG, AW_PID)
    aw = tree_md5(nx, AW_PKG)
    assert request(nx, "bananative").returncode == 1
    assert ["GROUP", "g1", "error", "open"] in sync_txt(nx)
    assert sync_txt(nx)[0][3] == "failed"
    assert tree_md5(nx, AW_PKG) == aw and nx.snaps("asterwake") == []
    assert re.search(r" skip sync g1 asterwake open$", nx.log(), re.M)
    assert "am force-stop" not in "\n".join(nx.shim_calls())


# ---- close ----

def test_push_on_close(linked):
    nx = linked
    # Asterwake has run the game once since: its .work copy is there now, and stale.
    nx.put(f"{saves(AW_PKG)}/{TID}.work/0/progress.sav", "stale progress")
    nx.run("now", "asterwake", "close")
    nx.run("sync", "g1", "close")
    play(nx, BN_PKG, "bn2")
    assert nx.run("now", "bananative", "close").returncode == 0
    assert nx.run("sync", "g1", "close").returncode == 0, nx.log()
    assert progress(nx, AW_PKG) == "bn2 progress"
    assert progress(nx, AW_PKG, TID + ".work") == "bn2 progress"
    assert len(re.findall(rf" sync g1 {TID} bananative -> asterwake pre=\S+-presync files=\d+ kept=\d+$", nx.log(), re.M)) == 2
    assert ledger(nx)["STATE"] == ["ok", "-"]
    # The other way round too.
    play(nx, AW_PKG, "aw3")
    assert nx.run("now", "asterwake", "close").returncode == 0
    assert nx.run("sync", "g1", "close").returncode == 0, nx.log()
    assert progress(nx, BN_PKG) == "aw3 progress"
    assert progress(nx, BN_PKG, OTHER) == "bn-other progress"
    assert re.search(rf" sync g1 {TID} asterwake -> bananative pre=\S+-presync files=\d+ kept=\d+$", nx.log(), re.M)


def test_no_ping_pong(linked):
    nx = linked
    n = len(sync_lines(nx))
    bn, aw = tree_md5(nx, BN_PKG), tree_md5(nx, AW_PKG)
    snaps = nx.snaps("bananative")
    for emu in ("asterwake", "bananative", "asterwake"):
        assert nx.run("now", emu, "close").returncode == 0
        assert nx.run("sync", "g1", "close").returncode == 0
    assert len(sync_lines(nx)) == n
    assert (tree_md5(nx, BN_PKG), tree_md5(nx, AW_PKG)) == (bn, aw)
    assert [s for s in nx.snaps("bananative") if s.endswith("-presync")] == [s for s in snaps if s.endswith("-presync")]


def test_target_open_then_retry(linked):
    nx = linked
    play(nx, BN_PKG, "bn2")
    is_open(nx, AW_PKG, AW_PID)
    aw = tree_md5(nx, AW_PKG)
    presyncs = nx.snaps("asterwake")
    assert nx.run("now", "bananative", "close").returncode == 0
    assert nx.run("sync", "g1", "close").returncode == 0
    assert tree_md5(nx, AW_PKG) == aw and nx.snaps("asterwake") == presyncs
    assert ledger(nx)["STATE"] == ["pending", "open", "asterwake"]
    assert len(re.findall(r" skip sync g1 asterwake open$", nx.log(), re.M)) == 1
    # Still open: a retry logs nothing, another close snapshot logs a line again (A19).
    assert nx.run("sync", "g1", "close", "retry").returncode == 0
    assert len(re.findall(r" skip sync g1 asterwake open$", nx.log(), re.M)) == 1
    assert nx.run("sync", "g1", "close").returncode == 0
    assert len(re.findall(r" skip sync g1 asterwake open$", nx.log(), re.M)) == 2
    assert "am force-stop" not in "\n".join(nx.shim_calls())
    nx.gone(AW_PKG)
    assert nx.run("sync", "g1", "close").returncode == 0, nx.log()
    assert progress(nx, AW_PKG) == "bn2 progress"
    assert ledger(nx)["STATE"] == ["ok", "-"]


def test_restoring_target_is_pending(linked):
    nx = linked
    play(nx, BN_PKG, "bn2")
    nx.put(f"{RUN}/restoring.asterwake", "")
    aw = tree_md5(nx, AW_PKG)
    assert nx.run("sync", "g1", "close").returncode == 0
    assert tree_md5(nx, AW_PKG) == aw
    assert ledger(nx)["STATE"] == ["pending", "open", "asterwake"]


def test_conflict_holds(linked):
    nx = linked
    play(nx, BN_PKG, "bn2")
    play(nx, AW_PKG, "aw2")
    bn, aw = tree_md5(nx, BN_PKG), tree_md5(nx, AW_PKG)
    snaps = nx.snaps("asterwake") + nx.snaps("bananative")
    assert nx.run("now", "bananative", "close").returncode == 0
    snaps = nx.snaps("asterwake") + nx.snaps("bananative")
    for _ in range(2):
        assert nx.run("sync", "g1", "close").returncode == 0
    assert (tree_md5(nx, BN_PKG), tree_md5(nx, AW_PKG)) == (bn, aw)
    assert nx.snaps("asterwake") + nx.snaps("bananative") == snaps
    assert ledger(nx)["STATE"] == ["conflict", "-"]
    assert len(re.findall(rf" warn sync g1 {TID} conflict$", nx.log(), re.M)) == 1
    # The user picks Asterwake in ThorSM.
    assert request(nx, "asterwake").returncode == 0, nx.log()
    assert progress(nx, BN_PKG) == "aw2 progress"
    assert ledger(nx)["STATE"] == ["ok", "-"]


def test_busy_lock_is_pending_then_retried(linked):
    nx = linked
    play(nx, BN_PKG, "bn2")
    other = str(os.getpid())
    nx.put(f"/proc/{other}/stat", "x")
    nx.put(f"{RUN}/snap.lock/pid", other + "\n")
    aw = tree_md5(nx, AW_PKG)
    assert nx.run("sync", "g1", "close").returncode == 3
    assert tree_md5(nx, AW_PKG) == aw
    assert ledger(nx)["STATE"] == ["pending", "busy"]
    os.remove(nx.dev(f"{RUN}/snap.lock/pid"))
    os.rmdir(nx.dev(f"{RUN}/snap.lock"))
    assert nx.run("sync", "g1", "close").returncode == 0, nx.log()
    assert progress(nx, AW_PKG) == "bn2 progress"
    assert ledger(nx)["STATE"] == ["ok", "-"]


def test_ledger_of_other_members_is_not_a_link(linked):
    nx = linked
    play(nx, BN_PKG, "bn2")
    conf(nx, groups=(f'SYNC_g1="bananative={OTHER}|asterwake={OTHER}"',),
         games={"bananative": f"{TID}|{OTHER}", "asterwake": f"{TID}|{OTHER}"})
    aw = tree_md5(nx, AW_PKG)
    assert nx.run("sync", "g1", "close").returncode == 0
    assert tree_md5(nx, AW_PKG) == aw


# ---- groups ----

@pytest.mark.parametrize("groups,enabled,games,why", [
    ([f'SYNC_g1="peanuts={TID}|bananative={TID}"'], None, None, "not-switch2:peanuts"),
    ([GROUP], "peanuts,bananative", None, "not-enabled:asterwake"),
    ([GROUP], None, {"bananative": TID, "asterwake": OTHER}, "not-in-games:asterwake"),
    ([GROUP], None, {"bananative": TID}, "not-in-games:asterwake"),
    ([f'SYNC_g1="bananative={TID}"'], None, None, "bad-members"),
    ([f'SYNC_g1="bananative={TID}|asterwake={TID}|peanuts={TID}"'], None, None, "bad-members"),
    ([f'SYNC_g1="bananative={TID}|bananative={TID}"'], None, None, "same-app"),
    ([f'SYNC_g1="bananative={TID}|asterwake={OTHER}"'], None, None, "key-mismatch"),
    ([f'SYNC_g1="bananative=../x|asterwake=../x"'], None, None, "bad-key:bananative"),
    ([f'SYNC_g12345678901234567="bananative={TID}|asterwake={TID}"'], None, None, "bad-id"),
])
def test_invalid_groups(nx, groups, enabled, games, why):
    conf(nx, groups=groups, enabled=enabled or "peanuts,bananative,asterwake", games=games)
    gid = re.match(r"SYNC_(\w+)=", groups[0]).group(1)
    assert nx.run("sync", "status").returncode == 0
    assert ["GROUP", gid, "invalid", why] in sync_txt(nx), sync_txt(nx)
    aw = tree_md5(nx, AW_PKG)
    assert request(nx, "bananative", gid=gid).returncode != 0
    assert tree_md5(nx, AW_PKG) == aw and nx.snaps("asterwake") == []
    if why != "bad-id":
        assert re.search(rf" error sync {gid} {re.escape(why)}$", nx.log(), re.M)


def test_a_member_in_two_groups(nx):
    conf(nx, groups=(GROUP, f'SYNC_g2="asterwake={TID}|bananative={TID}"'))
    assert nx.run("sync", "status").returncode == 0
    out = sync_txt(nx)
    assert ["GROUP", "g1", "error", "never_synced"] in out
    assert ["GROUP", "g2", "invalid", "overlap:g1"] in out


def test_settings_are_not_groups(nx):
    conf(nx, extra="SYNC_KEEP_DAYS=3\nSYNC_NOTIFY=0\n")
    assert nx.run("sync", "status").returncode == 0
    assert [line[1] for line in sync_txt(nx) if line[0] == "GROUP"] == ["g1"]


def test_sync_off(linked):
    nx = linked
    conf(nx, extra="SYNC=0\n")
    play(nx, BN_PKG, "bn2")
    aw = tree_md5(nx, AW_PKG)
    assert nx.run("sync", "g1", "close").returncode == 0
    assert request(nx, "bananative").returncode == 1
    assert tree_md5(nx, AW_PKG) == aw
    assert ["GROUP", "g1", "error", "off"] in sync_txt(nx)


def test_status_changes_nothing(linked):
    nx = linked
    play(nx, AW_PKG, "aw2")
    before = (tree_md5(nx, BN_PKG), tree_md5(nx, AW_PKG), nx.read(nx.dev(f"{DEST}/_sync/g1.state")))
    n = len(nx.log_lines())
    assert nx.run("sync", "status").returncode == 0
    assert (tree_md5(nx, BN_PKG), tree_md5(nx, AW_PKG), nx.read(nx.dev(f"{DEST}/_sync/g1.state"))) == before
    out = sync_txt(nx)
    assert out[0][3] == "status"
    changed = {m[2]: m[7] for m in out if m[0] == "MEMBER"}
    assert changed == {"bananative": "0", "asterwake": "1"}
    assert not [line for line in nx.log_lines()[n:] if "sync" in line and "status" not in line]


# ---- -presync snapshots ----

def fake_snap(device, emu, sid, age_days):
    t = int(time.time() - age_days * 86400)
    device.put(f"{DEST}/{emu}/{sid}.meta", f"id={sid}\nemu={emu}\ntime={t}\nformat=dir\nmanifest:\n")
    os.makedirs(device.dev(f"{DEST}/{emu}/{sid}"), exist_ok=True)


def test_presync_is_pruned_after_sync_keep_days(nx):
    conf(nx, extra="SYNC_KEEP_DAYS=3\nKEEP=1\nKEEP_DAILY=0\n")
    fake_snap(nx, "asterwake", "2026-01-01_000000-presync", 5)
    fake_snap(nx, "asterwake", "2026-01-02_000000-presync", 1)
    fake_snap(nx, "asterwake", "2026-01-03_000000-premove", 5)
    fake_snap(nx, "asterwake", "2026-01-04_000000", 0)
    assert nx.run("prune", "asterwake").returncode == 0, nx.log()
    assert nx.snaps("asterwake") == ["2026-01-02_000000-presync", "2026-01-03_000000-premove", "2026-01-04_000000"]


def test_prune_and_list_skip_the_ledgers(linked):
    nx = linked
    assert nx.run("prune").returncode == 0
    assert os.path.exists(nx.dev(f"{DEST}/_sync/g1.state"))
    assert nx.run("list").returncode == 0
    assert not [line for line in nx.list_lines() if " _sync " in line]


# ---- the watcher ----

def start(device):
    r = device.run("start")
    assert r.returncode == 0, r.stdout + device.log()
    assert device.wait_log(r"watch: watching ")


def test_watcher_pushes_on_close_and_retries_an_open_target(linked):
    nx = linked
    is_open(nx, AW_PKG, AW_PID)
    is_open(nx, BN_PKG, BN_PID)
    start(nx)
    assert nx.wait_log(r" open bananative$") and nx.wait_log(r" open asterwake$"), nx.log()
    play(nx, BN_PKG, "bn2")
    nx.gone(BN_PKG)
    assert nx.wait_log(r" skip sync g1 asterwake open$"), nx.log()
    assert progress(nx, AW_PKG) == "bn1 progress"
    nx.gone(AW_PKG)
    assert nx.wait_log(rf" sync g1 {TID} bananative -> asterwake pre=", count=2), nx.log()
    assert progress(nx, AW_PKG) == "bn2 progress"
    assert nx.run("stop").returncode == 0
    assert ledger(nx)["STATE"] == ["ok", "-"]
    assert "am force-stop" not in "\n".join(nx.shim_calls())


def test_watcher_retries_a_pending_group_after_a_restart(linked):
    nx = linked
    play(nx, BN_PKG, "bn2")
    nx.run("now", "bananative", "close")
    is_open(nx, AW_PKG, AW_PID)
    nx.run("sync", "g1", "close")
    assert ledger(nx)["STATE"] == ["pending", "open", "asterwake"]
    nx.gone(AW_PKG)
    start(nx)
    assert nx.wait_log(rf" sync g1 {TID} bananative -> asterwake pre=", count=2), nx.log()
    assert progress(nx, AW_PKG) == "bn2 progress"
    nx.run("stop")


def test_watcher_logs_an_invalid_group_once(nx):
    conf(nx, enabled="peanuts,bananative")
    start(nx)
    time.sleep(1)
    nx.run("stop")
    assert len(re.findall(r" error sync g1 not-enabled:asterwake$", nx.log(), re.M)) == 1


def test_upgrade_without_groups_adds_nothing(nx):
    conf(nx, groups=())
    is_open(nx, BN_PKG, BN_PID)
    start(nx)
    assert nx.wait_log(r" open bananative$")
    play(nx, BN_PKG, "bn2")
    nx.gone(BN_PKG)
    assert nx.wait_log(r" backup bananative .*reason=close$"), nx.log()
    time.sleep(0.5)
    nx.run("stop")
    assert not [line for line in nx.log_lines() if "sync" in line]
    assert not os.path.exists(nx.dev(f"{DEST}/_sync"))
    assert not os.path.exists(os.path.join(nx.here, "savescript_sync.txt"))
    assert nx.snaps("asterwake") == []


def test_a_paused_group_is_skipped(linked):
    nx = linked
    conf(nx, groups=(f"#paused {GROUP}",))
    play(nx, BN_PKG, "bn2")
    aw = tree_md5(nx, AW_PKG)
    assert nx.run("now", "bananative", "close").returncode == 0
    assert nx.run("sync", "g1", "close").returncode == 0
    assert nx.run("sync", "status").returncode == 0
    assert tree_md5(nx, AW_PKG) == aw
    assert [line for line in sync_txt(nx) if line[0] == "GROUP"] == []
    assert not re.search(r" error sync ", nx.log())
    # The watcher skips it too, without an error line.
    start(nx)
    time.sleep(0.5)
    nx.run("stop")
    assert not re.search(r" error sync ", nx.log())
    assert tree_md5(nx, AW_PKG) == aw


# ---- undo (A7) ----

def test_undo_puts_back_only_the_title(linked):
    nx = linked
    nx.put(f"{saves(AW_PKG)}/{TID}/0/progress.sav", "aw1 progress")
    nx.run("now", "asterwake", "close")
    nx.run("sync", "g1", "close")
    play(nx, BN_PKG, "bn2")
    nx.run("now", "bananative", "close")
    assert nx.run("sync", "g1", "close").returncode == 0, nx.log()
    assert progress(nx, AW_PKG) == "bn2 progress"
    pre = ledger(nx)["LAST"][3]
    led = nx.read(nx.dev(f"{DEST}/_sync/g1.state"))
    # Asterwake's other game changed after the sync: undo leaves it alone.
    nx.put(f"{saves(AW_PKG)}/{OTHER}/0/progress.sav", "aw-other newer")
    snaps = nx.snaps("asterwake")
    r = request(nx, "undo")
    assert r.returncode == 0, (nx.log(), sync_txt(nx))
    assert progress(nx, AW_PKG) == "aw1 progress"
    assert progress(nx, AW_PKG, OTHER) == "aw-other newer"
    assert progress(nx, BN_PKG) == "bn2 progress"
    assert nx.snaps("asterwake") == snaps
    # A10: the hashes stay, the group holds as "conflict undo".
    assert nx.read(nx.dev(f"{DEST}/_sync/g1.state")).replace("STATE\tconflict\tundo", "STATE\tok\t-") == led
    assert ledger(nx)["STATE"] == ["conflict", "undo"]
    assert re.search(rf" sync g1 {TID} undo asterwake pre={pre} files=\d+$", nx.log(), re.M)
    assert sync_txt(nx)[0][3] == "done"
    assert ["GROUP", "g1", "conflict", "undo"] in sync_txt(nx)
    # Closing either app copies nothing back, newer progress or not.
    play(nx, BN_PKG, "bn3")
    for emu in ("asterwake", "bananative"):
        nx.run("now", emu, "close")
        assert nx.run("sync", "g1", "close").returncode == 0
    assert progress(nx, AW_PKG) == "aw1 progress" and progress(nx, BN_PKG) == "bn3 progress"
    assert ledger(nx)["STATE"] == ["conflict", "undo"]
    # The user picks a side in ThorSM.
    assert request(nx, "bananative").returncode == 0, nx.log()
    assert progress(nx, AW_PKG) == "bn3 progress"
    assert ledger(nx)["STATE"] == ["ok", "-"]


def test_undo_refuses_an_open_target(linked):
    nx = linked
    is_open(nx, AW_PKG, AW_PID)
    aw = tree_md5(nx, AW_PKG)
    assert request(nx, "undo").returncode == 1
    assert sync_txt(nx)[0][3] == "failed"
    assert ["GROUP", "g1", "error", "open"] in sync_txt(nx)
    assert tree_md5(nx, AW_PKG) == aw
    assert "am force-stop" not in "\n".join(nx.shim_calls())


def test_undo_without_a_sync_fails(nx):
    assert request(nx, "undo").returncode == 1
    assert ["GROUP", "g1", "error", "never_synced"] in sync_txt(nx)


def test_never_synced_group_in_status(nx):
    assert nx.run("sync", "status").returncode == 0
    out = sync_txt(nx)
    assert ["GROUP", "g1", "error", "never_synced"] in out
    assert ["LAST", "g1", "-", "-", "-", "-"] in out


# ---- notifications (#113) ----

def posts(device):
    """The toasts sent to the release ThorSM (#123)."""
    return [c for c in device.am_calls() if c.startswith("broadcast ") and " -p jr.brian.thorsm " in c]


def test_notifies_start_and_done(linked):
    nx = linked
    n = len(posts(nx))
    play(nx, BN_PKG, "bn2")
    nx.run("now", "bananative", "close")
    assert nx.run("sync", "g1", "close").returncode == 0
    new = posts(nx)[n:]
    assert len(new) == 2, new
    assert "Wait before opening Asterwake" in new[0] and "is ready in Asterwake" in new[1]


def test_notifies_pending_and_conflict(linked):
    nx = linked
    n = len(posts(nx))
    play(nx, BN_PKG, "bn2")
    is_open(nx, AW_PKG, AW_PID)
    nx.run("sync", "g1", "close")
    nx.run("sync", "g1", "close")
    new = posts(nx)[n:]
    assert len(new) == 1 and "Close Asterwake to get your latest save" in new[0], new
    nx.gone(AW_PKG)
    play(nx, AW_PKG, "aw2")
    nx.run("sync", "g1", "close")
    assert "different progress in both apps" in posts(nx)[-1]


def test_notifies_error_after_pending(linked):
    nx = linked
    play(nx, BN_PKG, "bn2")
    is_open(nx, AW_PKG, AW_PID)
    nx.run("sync", "g1", "close")
    nx.gone(AW_PKG)
    # The snapshot can't be unpacked: the copy is refused, nothing changes.
    nx.shim("tar", f'case "$*" in *{RUN}/probe.*) exec "{REAL_TAR}" "$@" ;; *-x*) exit 2 ;; esac\nexec "{REAL_TAR}" "$@"\n')
    aw = tree_md5(nx, AW_PKG)
    assert nx.run("sync", "g1", "close").returncode == 1, nx.log()
    assert tree_md5(nx, AW_PKG) == aw
    assert ledger(nx)["STATE"][0] == "error"
    assert "didn't sync" in posts(nx)[-1]


def test_no_post_when_sync_notify_is_off(linked):
    nx = linked
    conf(nx, extra="SYNC_NOTIFY=0\n")
    n = len(nx.am_calls())
    play(nx, BN_PKG, "bn2")
    nx.run("now", "bananative", "close")
    assert nx.run("sync", "g1", "close").returncode == 0
    assert progress(nx, AW_PKG) == "bn2 progress"
    assert [c for c in nx.am_calls()[n:] if c.startswith("broadcast")] == []
    assert nx.cmd_calls() == []



def test_undo_then_close_of_the_target_copies_nothing(linked):
    nx = linked
    play(nx, BN_PKG, "bn2")
    nx.run("now", "bananative", "close")
    nx.run("sync", "g1", "close")
    assert request(nx, "undo").returncode == 0, nx.log()
    bn, aw = tree_md5(nx, BN_PKG), tree_md5(nx, AW_PKG)
    nx.run("now", "asterwake", "close")
    assert nx.run("sync", "g1", "close").returncode == 0
    assert (tree_md5(nx, BN_PKG), tree_md5(nx, AW_PKG)) == (bn, aw)
    assert ledger(nx)["STATE"] == ["conflict", "undo"]


def test_undo_works_with_sync_off(linked):
    nx = linked
    play(nx, BN_PKG, "bn2")
    nx.run("now", "bananative", "close")
    nx.run("sync", "g1", "close")
    conf(nx, extra="SYNC=0\n")
    assert request(nx, "undo").returncode == 0, (nx.log(), sync_txt(nx))
    assert progress(nx, AW_PKG) == "bn1 progress"


# ---- A11 to A15 ----

def hold_lock(device):
    other = str(os.getpid())
    device.put(f"/proc/{other}/stat", "x")
    device.put(f"{RUN}/snap.lock/pid", other + "\n")


def test_busy_changes_only_the_state_line(linked):
    nx = linked
    led = nx.dev(f"{DEST}/_sync/g1.state")
    # A request that held the lock wrote new hashes after this close's snapshot.
    text = nx.read(led).replace(ledger(nx)["asterwake"], "abc123")
    with open(led, "w") as f:
        f.write(text)
    hold_lock(nx)
    assert nx.run("sync", "g1", "close").returncode == 3
    lines = nx.read(led).splitlines()
    assert [line for line in lines if not line.startswith("STATE")] == [line for line in text.splitlines() if not line.startswith("STATE")]
    assert ledger(nx)["STATE"] == ["pending", "busy"]


def test_busy_keeps_a_conflict(linked):
    nx = linked
    play(nx, BN_PKG, "bn2")
    play(nx, AW_PKG, "aw2")
    nx.run("sync", "g1", "close")
    assert ledger(nx)["STATE"] == ["conflict", "-"]
    hold_lock(nx)
    assert nx.run("sync", "g1", "close").returncode == 3
    assert ledger(nx)["STATE"] == ["conflict", "-"]


def test_a_bad_stored_hash_is_a_conflict_not_an_overwrite(linked):
    nx = linked
    led = nx.dev(f"{DEST}/_sync/g1.state")
    text = nx.read(led).replace(ledger(nx)["asterwake"], "?")
    with open(led, "w") as f:
        f.write(text)
    play(nx, BN_PKG, "bn2")
    aw = tree_md5(nx, AW_PKG)
    assert nx.run("sync", "g1", "close").returncode == 0
    assert tree_md5(nx, AW_PKG) == aw
    assert ledger(nx)["STATE"] == ["conflict", "-"]
    assert "?" not in nx.read(led)


def test_excluded_files_in_the_game_fail_once(linked):
    nx = linked
    conf(nx, extra=f'EXCLUDE_asterwake="{TID}/cache"\n')
    play(nx, BN_PKG, "bn2")
    aw = tree_md5(nx, AW_PKG)
    for _ in range(2):
        assert nx.run("sync", "g1", "close").returncode == 1
    assert tree_md5(nx, AW_PKG) == aw
    assert ledger(nx)["STATE"] == ["error", "excluded files"]
    assert len(re.findall(r" error sync g1 excluded files$", nx.log(), re.M)) == 1


def test_watcher_syncs_after_a_close_that_skipped(linked):
    nx = linked
    is_open(nx, BN_PKG, BN_PID)
    start(nx)
    assert nx.wait_log(r" open bananative$"), nx.log()
    play(nx, BN_PKG, "bn2")
    # An interval snapshot already holds the final save: the close snapshot skips.
    assert nx.run("now", "bananative", "interval").returncode == 0
    nx.gone(BN_PKG)
    assert nx.wait_log(r" skip bananative unchanged$"), nx.log()
    assert nx.wait_log(rf" sync g1 {TID} bananative -> asterwake pre=", count=2), nx.log()
    nx.run("stop")
    assert progress(nx, AW_PKG) == "bn2 progress"


HAS_PRECHECK = "TITLE_PRECHECK" in open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                     "SAVESCRIPT", "savescript_title.sh")).read()


def tar_on_unpack(device, script):
    """A tar that runs script (sh) whenever it unpacks, then the real tar."""
    device.shim("tar", f'case "$*" in *{RUN}/probe.*) ;; *-x*) {script} ;; esac\nexec "{REAL_TAR}" "$@"\n')


@pytest.mark.skipif(not HAS_PRECHECK, reason="restore_title has no TITLE_PRECHECK yet (#111, A14)")
def test_target_written_during_the_copy_is_a_conflict(linked):
    nx = linked
    play(nx, BN_PKG, "bn2")
    nx.run("now", "bananative", "close")
    tar_on_unpack(nx, f'echo late >> "{nx.dev(saves(AW_PKG))}/{TID}/0/progress.sav"')
    assert nx.run("sync", "g1", "close").returncode == 0, nx.log()
    assert progress(nx, AW_PKG) == "bn1 progresslate\n"
    assert ledger(nx)["STATE"] == ["conflict", "-"]


@pytest.mark.skipif(not HAS_PRECHECK, reason="restore_title has no TITLE_PRECHECK yet (#111, A14)")
def test_target_opened_during_the_copy_is_pending(linked):
    nx = linked
    play(nx, BN_PKG, "bn2")
    nx.run("now", "bananative", "close")
    pids = os.path.join(nx.tmp, "pids")
    tar_on_unpack(nx, f'mkdir -p "{pids}" "{nx.dev("/proc/" + AW_PID)}"; echo {AW_PID} > "{pids}/{AW_PKG}"; echo 0 > "{nx.dev("/proc/" + AW_PID)}/oom_score_adj"')
    aw = tree_md5(nx, AW_PKG)
    assert nx.run("sync", "g1", "close").returncode == 0, nx.log()
    assert tree_md5(nx, AW_PKG) == aw
    assert ledger(nx)["STATE"] == ["pending", "open", "asterwake"]


def test_undo_of_the_first_link_empties_the_game(linked):
    nx = linked
    # Asterwake had no save of the game before the link.
    assert request(nx, "undo").returncode == 0, (nx.log(), sync_txt(nx))
    folder = nx.dev(f"{saves(AW_PKG)}/{TID}")
    assert not os.path.exists(folder) or not any(files for _, _, files in os.walk(folder))
    assert progress(nx, AW_PKG, OTHER) == "aw-other progress"
    assert progress(nx, BN_PKG) == "bn1 progress"
    assert re.search(rf" sync g1 {TID} undo asterwake pre=\S+ files=0$", nx.log(), re.M)
    assert ledger(nx)["STATE"] == ["conflict", "undo"]


# ---- shrink hold (#117, A17) ----

KB = 1024


def mkw_save(device, pkg, text, play_kb=1400, reenactors_kb=None):
    """Mario Kart World's layout: Play/ always, Reenactors/ only after races were saved."""
    device.put(f"{saves(pkg)}/{TID}/Play/account.sav", f"{text} account".ljust(play_kb * KB, "."))
    if reenactors_kb is not None:
        device.put(f"{saves(pkg)}/{TID}/Reenactors/record_list.sav", f"{text} records".ljust(reenactors_kb * KB, "."))


def mkw_linked(nx):
    """Banana Native has played Mario Kart World (Play 0.86 MB, Reenactors 9.4 MB), linked
    into an Asterwake that had no save of it."""
    for folder in (TID, TID + ".work", TID + "_device", TID + "_device.work"):
        shutil.rmtree(nx.dev(f"{saves(BN_PKG)}/{folder}"))
    mkw_save(nx, BN_PKG, "bn1", play_kb=860, reenactors_kb=9400)
    assert request(nx, "bananative").returncode == 0, (nx.log(), sync_txt(nx))
    shutil.rmtree(nx.dev(f"{saves(AW_PKG)}/{TID}"))
    return nx


def account(device, pkg):
    return device.read(device.dev(f"{saves(pkg)}/{TID}/Play/account.sav")).rstrip(".")


def assert_held(device, bn):
    assert tree_md5(device, BN_PKG) == bn
    assert ledger(device)["STATE"] == ["conflict", "shrink"]
    assert re.search(rf" warn sync g1 {TID} shrink$", device.log(), re.M)
    assert "Asterwake looks smaller than in Banana Native, so nothing was copied" in posts(device)[-1]


def test_fresh_save_keeps_the_other_folder_and_copies(nx):
    # The Thor report: Asterwake starts the game fresh (Play only, 1.4 MB). With the
    # target's Reenactors kept (#118) it ends at 10.8 MB of 10.2, so the sync copies.
    mkw_linked(nx)
    mkw_save(nx, AW_PKG, "aw fresh")
    assert nx.run("now", "asterwake", "close").returncode == 0
    assert nx.run("sync", "g1", "close").returncode == 0, nx.log()
    assert account(nx, BN_PKG) == "aw fresh account"
    assert os.path.getsize(nx.dev(f"{saves(BN_PKG)}/{TID}/Reenactors/record_list.sav")) == 9400 * KB
    assert ledger(nx)["STATE"] == ["ok", "-"]
    assert re.search(rf" sync g1 {TID} asterwake -> bananative pre=\S+-presync files=\d+ kept=1$", nx.log(), re.M)
    assert not re.search(r" warn sync .* shrink$", nx.log(), re.M)


def test_fresh_save_replacing_the_big_folder_is_held(nx):
    # Asterwake's fresh save has its own small Reenactors: the copy would leave 1.4 MB of 10.2.
    mkw_linked(nx)
    mkw_save(nx, AW_PKG, "aw fresh", reenactors_kb=4)
    bn = tree_md5(nx, BN_PKG)
    n = len(posts(nx))
    assert nx.run("now", "asterwake", "close").returncode == 0
    snaps = nx.snaps("bananative")
    for _ in range(2):
        assert nx.run("sync", "g1", "close").returncode == 0, nx.log()
    assert_held(nx, bn)
    assert nx.snaps("bananative") == snaps
    assert len(re.findall(rf" warn sync g1 {TID} shrink$", nx.log(), re.M)) == 1
    assert len(posts(nx)) == n + 1
    # A request without FORCE holds too.
    assert request(nx, "asterwake").returncode == 1
    assert ["GROUP", "g1", "error", "shrink"] in sync_txt(nx)
    assert tree_md5(nx, BN_PKG) == bn and nx.snaps("bananative") == snaps


def test_size_only_shrink_is_held(linked):
    nx = linked
    nx.put(f"{saves(BN_PKG)}/{TID}/0/progress.sav", "bn2 big".ljust(100 * KB, "."))
    nx.run("now", "bananative", "close")
    assert nx.run("sync", "g1", "close").returncode == 0, nx.log()
    assert ledger(nx)["STATE"] == ["ok", "-"]
    # Same folders, but Asterwake's save is now under half the size.
    nx.put(f"{saves(AW_PKG)}/{TID}/0/progress.sav", "aw2 small".ljust(10 * KB, "."))
    bn = tree_md5(nx, BN_PKG)
    nx.run("now", "asterwake", "close")
    assert nx.run("sync", "g1", "close").returncode == 0, nx.log()
    assert_held(nx, bn)


def test_force_copies_a_shrink(linked):
    nx = linked
    nx.put(f"{saves(BN_PKG)}/{TID}/0/progress.sav", "bn2 big".ljust(100 * KB, "."))
    nx.put(f"{saves(BN_PKG)}/{TID}/Extra/more.sav", "bn2 extra")
    nx.run("now", "bananative", "close")
    nx.run("sync", "g1", "close")
    shutil.rmtree(nx.dev(f"{saves(AW_PKG)}/{TID}/Extra"))
    nx.put(f"{saves(AW_PKG)}/{TID}/0/progress.sav", "aw2 small")
    nx.run("now", "asterwake", "close")
    nx.run("sync", "g1", "close")
    assert ledger(nx)["STATE"] == ["conflict", "shrink"]
    # The user confirms the warning in ThorSM.
    assert request(nx, "asterwake", force=True).returncode == 0, (nx.log(), sync_txt(nx))
    assert progress(nx, BN_PKG) == "aw2 small"
    assert ledger(nx)["STATE"] == ["ok", "-"]
    assert ["GROUP", "g1", "ok", "-"] in sync_txt(nx)


def test_first_link_into_an_empty_target_is_not_a_shrink(nx):
    # Asterwake has no save of the game; Banana Native's is a big one.
    mkw_save(nx, BN_PKG, "bn1", reenactors_kb=9400)
    assert request(nx, "bananative").returncode == 0, (nx.log(), sync_txt(nx))
    assert ledger(nx)["STATE"] == ["ok", "-"]
    assert os.path.exists(nx.dev(f"{saves(AW_PKG)}/{TID}/Reenactors/record_list.sav"))
    assert not re.search(r" warn sync .* shrink$", nx.log(), re.M)


def test_first_link_onto_a_bigger_save_is_held_without_a_ledger(nx):
    mkw_save(nx, BN_PKG, "bn1", play_kb=860, reenactors_kb=9400)
    mkw_save(nx, AW_PKG, "aw1", reenactors_kb=4)
    bn = tree_md5(nx, BN_PKG)
    assert request(nx, "asterwake").returncode == 1
    assert ["GROUP", "g1", "error", "shrink"] in sync_txt(nx)
    assert tree_md5(nx, BN_PKG) == bn and nx.snaps("bananative") == []
    assert not os.path.exists(nx.dev(f"{DEST}/_sync/g1.state"))
    assert re.search(rf" warn sync g1 {TID} shrink$", nx.log(), re.M)


def test_work_copies_are_not_compared(linked):
    nx = linked
    # A big .work folder (and a folder only in it) in Banana Native is not its save.
    nx.put(f"{saves(BN_PKG)}/{TID}.work/Big/big.sav", "x" * (100 * KB))
    play(nx, AW_PKG, "aw2")
    nx.run("now", "asterwake", "close")
    assert nx.run("sync", "g1", "close").returncode == 0, nx.log()
    assert progress(nx, BN_PKG) == "aw2 progress"
    assert ledger(nx)["STATE"] == ["ok", "-"]


def test_undo_is_not_checked_for_a_shrink(linked):
    nx = linked
    nx.put(f"{saves(BN_PKG)}/{TID}/0/progress.sav", "bn2 big".ljust(100 * KB, "."))
    nx.put(f"{saves(BN_PKG)}/{TID}/Extra/more.sav", "bn2 extra")
    nx.run("now", "bananative", "close")
    assert nx.run("sync", "g1", "close").returncode == 0, nx.log()
    assert progress(nx, AW_PKG).startswith("bn2 big")
    # Undo puts back the smaller save from before, without the Extra folder.
    assert request(nx, "undo").returncode == 0, (nx.log(), sync_txt(nx))
    assert progress(nx, AW_PKG) == "bn1 progress"
    assert not os.path.exists(nx.dev(f"{saves(AW_PKG)}/{TID}/Extra/more.sav"))
    assert ledger(nx)["STATE"] == ["conflict", "undo"]
    assert not re.search(r" warn sync .* shrink$", nx.log(), re.M)


def test_a_normal_sync_still_copies(linked):
    nx = linked
    nx.put(f"{saves(AW_PKG)}/{TID}/0/progress.sav", "aw2 a little smaller")
    nx.put(f"{saves(AW_PKG)}/{TID}/New/added.sav", "aw2 new folder")
    nx.run("now", "asterwake", "close")
    assert nx.run("sync", "g1", "close").returncode == 0, nx.log()
    assert progress(nx, BN_PKG) == "aw2 a little smaller"
    assert os.path.exists(nx.dev(f"{saves(BN_PKG)}/{TID}/New/added.sav"))
    assert ledger(nx)["STATE"] == ["ok", "-"]
    assert not re.search(r" warn sync .* shrink$", nx.log(), re.M)
