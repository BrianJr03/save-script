"""One game's save put back into either Switch 2 port (#111): restore_title and title_hash
in savescript_title.sh, the primitives save sync calls. They are library functions, so the
tests source savescript_ctl.sh with SAVESCRIPT_LIB=1 and call them, as the watcher does."""
import os
import re
import subprocess

import pytest

from harness import SHELL
from test_transfer_nx2 import AW_LABEL, AW_PKG, AW_UID, BN_PKG, DK, DK_FILES, PN_PKG, asterwake_owner, conf, saves
from test_transfer import device_at

OTHER = "0100ABCD12345000"


def call(device, line):
    """Runs one shell line with the libraries loaded; -> (rc, stdout, TITLE_WHY, TITLE_FILES)."""
    script = ('SAVESCRIPT_LIB=1 . ./savescript_ctl.sh; set_code "$(pwd)"; set_here "$(pwd)"; '
              'mkdir -p "$R$RUN"; W=$R$RUN/work.$$; mkdir -p "$W"; : > "$W/excl"; load_conf; detect_tools; '
              '. ./savescript_restore.sh && . ./savescript_title.sh || exit 9; '
              f'{line}; rc=$?; echo "why=$TITLE_WHY"; echo "files=$TITLE_FILES"; rm -rf "$W"; exit $rc')
    r = subprocess.run([SHELL, "-c", script], cwd=device.here, env=device.env(), capture_output=True, text=True,
                       timeout=60)
    out = r.stdout.splitlines()
    why = next((x[4:] for x in out if x.startswith("why=")), "")
    files = next((x[6:] for x in out if x.startswith("files=")), "")
    rest = [x for x in out if not x.startswith(("why=", "files="))]
    return r.returncode, rest, why, files


def put_game(device, pkg, tid, text, extra=()):
    for rel in DK_FILES:
        for folder in (tid, tid + ".work"):
            device.put(f"{saves(pkg)}/{folder}/{rel}", f"{text} {rel}")
    device.put(f"{saves(pkg)}/{tid}_device/dev.sav", f"{text} device")
    device.put(f"{saves(pkg)}/{tid}.lock", "")
    for rel in extra:
        device.put(f"{saves(pkg)}/{tid}/{rel}", f"{text} {rel}")


def tree(root):
    out = {}
    for d, _, fs in os.walk(root):
        for name in fs:
            p = os.path.join(d, name)
            out[os.path.relpath(p, root)] = open(p).read()
    return out


def stamp(root):
    return {p: os.stat(os.path.join(root, p)).st_mtime_ns for p in tree(root)}


@pytest.fixture
def d(tmp_path):
    dev = device_at(tmp_path, "d", conf(f"{DK}|{OTHER}"))
    for pkg in (PN_PKG, BN_PKG, AW_PKG):
        os.makedirs(dev.dev(saves(pkg)), exist_ok=True)
    return dev


def snap(device, emu):
    assert device.run("now", emu).returncode == 0, device.log()
    return device.snaps(emu)[-1]


@pytest.mark.parametrize("src,spkg,dst,dpkg", [("bananative", BN_PKG, "asterwake", AW_PKG),
                                               ("asterwake", AW_PKG, "bananative", BN_PKG)])
def test_only_the_one_title_changes_both_ways(d, src, spkg, dst, dpkg):
    put_game(d, spkg, DK, f"from {src}")
    put_game(d, spkg, OTHER, f"{src} other game")
    sid = snap(d, src)
    put_game(d, dpkg, DK, f"{dst}'s own", extra=("0/only_here.sav", "slot9/deep/extra.sav"))
    d.put(f"{saves(dpkg)}/{DK}_device/old_device.sav", "old")
    os.makedirs(d.dev(f"{saves(dpkg)}/{DK}/empty/inner"))
    d.put(f"{saves(dpkg)}/{DK}.work/0/stale.tmp", "stale")
    put_game(d, dpkg, OTHER, f"{dst} other game")
    other_before = tree(d.dev(f"{saves(dpkg)}/{OTHER}"))
    other_times = stamp(d.dev(saves(dpkg)) + f"/{OTHER}")
    src_before = tree(d.dev(saves(spkg)))
    dst_snaps = d.snaps(dst)

    rc, _, why, files = call(d, f"restore_title {src} {sid} {dst} {DK}")
    assert rc == 0, (why, d.log())
    assert files == str(len(DK_FILES) + 1)
    game = d.dev(f"{saves(dpkg)}/{DK}")
    want = {rel: f"from {src} {rel}" for rel in DK_FILES}
    # Inside the folders the source has, an exact copy (0/only_here.sav is gone); top-level
    # folders only the target has are kept whole (#118); a top-level file only it has goes.
    assert tree(game) == {**want, "slot9/deep/extra.sav": f"{dst}'s own slot9/deep/extra.sav"}
    assert os.path.isdir(f"{game}/empty/inner")
    assert tree(game + "_device") == {"dev.sav": f"from {src} device"}
    # .work is rebuilt from the restored folder; the stale file is gone.
    assert tree(game + ".work") == tree(game)
    # The other game, the source app and the lock are untouched; no snapshot was taken.
    assert tree(d.dev(f"{saves(dpkg)}/{OTHER}")) == other_before
    assert stamp(d.dev(saves(dpkg)) + f"/{OTHER}") == other_times
    assert tree(d.dev(saves(spkg))) == src_before
    assert os.path.exists(d.dev(f"{saves(dpkg)}/{DK}.lock"))
    assert d.snaps(dst) == dst_snaps
    assert not [n for n in os.listdir(d.dev(saves(dpkg))) if ".work." in n or ".restore." in n]
    assert not [n for n in os.listdir(d.dev("/data/local/tmp/savescript")) if n.startswith(("stage.", "title."))]
    assert not [c for c in d.shim_calls() if c.startswith("am ")]


@pytest.mark.parametrize("emu,pkg", [("bananative", BN_PKG), ("asterwake", AW_PKG)])
def test_same_app_puts_back_one_title(d, emu, pkg):
    """Per-title undo: one game back from the app's own snapshot, others left as they are now."""
    put_game(d, pkg, DK, "before")
    put_game(d, pkg, OTHER, "other before")
    sid = snap(d, emu)
    put_game(d, pkg, DK, "after", extra=("0/new_since.sav",))
    put_game(d, pkg, OTHER, "other after")
    rc, _, why, files = call(d, f"restore_title {emu} {sid} {emu} {DK}")
    assert rc == 0, (why, d.log())
    assert files == str(len(DK_FILES) + 1)
    game = d.dev(f"{saves(pkg)}/{DK}")
    assert tree(game) == {rel: f"before {rel}" for rel in DK_FILES}
    assert tree(game + "_device") == {"dev.sav": "before device"}
    assert tree(game + ".work") == tree(game)
    assert tree(d.dev(f"{saves(pkg)}/{OTHER}")) == {rel: f"other after {rel}" for rel in DK_FILES}
    assert hash_of(d, emu, "live") == hash_of(d, emu, sid)


def test_extras_go_but_links_are_never_followed(d, tmp_path):
    put_game(d, BN_PKG, DK, "from bananative")
    sid = snap(d, "bananative")
    put_game(d, AW_PKG, DK, "asterwake's own", extra=("0/extra.sav", "x/y/z.sav"))
    put_game(d, AW_PKG, OTHER, "other")
    outside = tmp_path / "outside"
    (outside / "keep").mkdir(parents=True)
    (outside / "keep" / "precious.sav").write_text("precious")
    (outside / "file.sav").write_text("precious file")
    game = d.dev(f"{saves(AW_PKG)}/{DK}")
    os.symlink(str(outside / "keep"), f"{game}/linkdir")
    os.symlink(str(outside / "file.sav"), f"{game}/0/link.sav")
    other_before = tree(d.dev(f"{saves(AW_PKG)}/{OTHER}"))
    rc, _, why, _ = call(d, f"TITLE_MODE=exact; restore_title bananative {sid} asterwake {DK}")
    assert rc == 0, why
    assert tree(game) == {rel: f"from bananative {rel}" for rel in DK_FILES}
    assert not os.path.lexists(f"{game}/linkdir") and not os.path.lexists(f"{game}/0/link.sav")
    assert (outside / "keep" / "precious.sav").read_text() == "precious"
    assert (outside / "file.sav").read_text() == "precious file"
    assert tree(d.dev(f"{saves(AW_PKG)}/{OTHER}")) == other_before


def test_title_missing_in_the_target_is_made(d):
    put_game(d, BN_PKG, DK, "from bananative")
    sid = snap(d, "bananative")
    rc, _, why, _ = call(d, f"restore_title bananative {sid} asterwake {DK}")
    assert rc == 0, why
    game = d.dev(f"{saves(AW_PKG)}/{DK}")
    assert tree(game) == {rel: f"from bananative {rel}" for rel in DK_FILES}
    # No .work existed, so none is made: the app makes its own.
    assert not os.path.exists(game + ".work")


def test_owner_and_label_are_the_targets(d):
    put_game(d, BN_PKG, DK, "from bananative")
    sid = snap(d, "bananative")
    put_game(d, AW_PKG, DK, "asterwake's own")
    asterwake_owner(d)
    rc, _, why, _ = call(d, f"restore_title bananative {sid} asterwake {DK}")
    assert rc == 0, why
    game = d.dev(f"{saves(AW_PKG)}/{DK}")
    calls = d.shim_calls()
    for rel in DK_FILES:
        assert f"chown {AW_UID}:{AW_UID} {game}/{rel}" in calls, calls
        assert f"chcon {AW_LABEL} {game}/{rel}" in calls, calls
    assert not [c for c in calls if c.startswith(("chown ", "chcon ")) and BN_PKG in c]
    assert any(re.fullmatch(rf"chcon -R {re.escape(AW_LABEL)} {re.escape(game)}\.work\.restore\.\d+", c) for c in calls)
    assert re.search(r" owner asterwake fixed=\d+ skipped=0 label=chcon$", d.log(), re.M)


@pytest.mark.parametrize("src,dst", [("peanuts", "bananative"), ("bananative", "peanuts"),
                                     ("peanuts", "asterwake"), ("asterwake", "peanuts")])
def test_peanuts_is_refused(d, src, dst):
    spkg = {"peanuts": PN_PKG, "bananative": BN_PKG, "asterwake": AW_PKG}
    put_game(d, spkg[src], DK, f"from {src}")
    sid = snap(d, src)
    put_game(d, spkg[dst], DK, f"{dst}'s own")
    before = tree(d.dev(saves(spkg[dst])))
    rc, _, why, _ = call(d, f"restore_title {src} {sid} {dst} {DK}")
    assert rc == 1
    assert "is not a Switch 2 port" in why
    assert tree(d.dev(saves(spkg[dst]))) == before


@pytest.mark.parametrize("args,why", [
    ("bananative nope asterwake " + DK, "no snapshot nope of bananative"),
    ("bananative {sid} asterwake 0100", "'0100' is not a title id"),
    ("bananative {sid} asterwake 0100FFFF00000000", "has no save of 0100FFFF00000000"),
    ("bananative {sid} nothere " + DK, "no usable EMU_nothere line"),
])
def test_bad_requests_change_nothing(d, args, why):
    put_game(d, BN_PKG, DK, "from bananative")
    sid = snap(d, "bananative")
    put_game(d, AW_PKG, DK, "asterwake's own")
    before = tree(d.dev(saves(AW_PKG)))
    rc, _, got, _ = call(d, "restore_title " + args.format(sid=sid))
    assert rc == 1 and why in got, got
    assert tree(d.dev(saves(AW_PKG))) == before


def test_a_damaged_snapshot_changes_nothing(d):
    d.no_tar()
    put_game(d, BN_PKG, DK, "from bananative")
    sid = snap(d, "bananative")
    d.put(f"/data/media/0/SaveBackups/bananative/{sid}/{saves(BN_PKG)[1:]}/{DK}/config.sav", "tampered")
    put_game(d, AW_PKG, DK, "asterwake's own")
    before = tree(d.dev(saves(AW_PKG)))
    rc, _, why, _ = call(d, f"restore_title bananative {sid} asterwake {DK}")
    assert rc == 1 and why.startswith("snapshot damaged"), why
    assert tree(d.dev(saves(AW_PKG))) == before


def test_target_never_opened_is_refused(tmp_path):
    dev = device_at(tmp_path, "n", conf(DK))
    put_game(dev, BN_PKG, DK, "from bananative")
    sid = snap(dev, "bananative")
    rc, _, why, _ = call(dev, f"restore_title bananative {sid} asterwake {DK}")
    assert rc == 1 and "open asterwake once first" in why
    assert not os.path.exists(dev.dev(saves(AW_PKG)))


def hash_of(device, emu, which, key=DK):
    rc, out, _, _ = call(device, f"title_hash {emu} {which} {key}")
    assert rc == 0 and len(out) == 1, out
    return out[0]


def test_title_hash_is_stable_and_follows_the_save(d):
    put_game(d, BN_PKG, DK, "from bananative")
    put_game(d, BN_PKG, OTHER, "other")
    sid = snap(d, "bananative")
    live = hash_of(d, "bananative", "live")
    assert live != "-" and re.fullmatch(r"[0-9a-f]+", live)
    assert hash_of(d, "bananative", "live") == live
    assert hash_of(d, "bananative", sid) == live
    # Another game, the .work copy and the lock don't count.
    d.put(f"{saves(BN_PKG)}/{OTHER}/0/progress.sav", "changed")
    d.put(f"{saves(BN_PKG)}/{DK}.work/0/progress.sav", "mid-commit")
    assert hash_of(d, "bananative", "live") == live
    # A changed file in the game or its device save does.
    d.put(f"{saves(BN_PKG)}/{DK}/0/progress.sav", "more progress")
    changed = hash_of(d, "bananative", "live")
    assert changed != live
    d.put(f"{saves(BN_PKG)}/{DK}_device/dev.sav", "new device save")
    assert hash_of(d, "bananative", "live") not in (live, changed)
    assert hash_of(d, "bananative", sid) == live


def test_title_hash_matches_across_the_pair_after_restore(d):
    put_game(d, BN_PKG, DK, "from bananative")
    sid = snap(d, "bananative")
    put_game(d, AW_PKG, DK, "asterwake's own")
    assert hash_of(d, "asterwake", "live") != hash_of(d, "bananative", sid)
    rc, _, why, _ = call(d, f"restore_title bananative {sid} asterwake {DK}")
    assert rc == 0, why
    assert hash_of(d, "asterwake", "live") == hash_of(d, "bananative", sid) == hash_of(d, "bananative", "live")


def test_title_hash_without_the_title_is_a_dash(d):
    put_game(d, BN_PKG, DK, "from bananative")
    sid = snap(d, "bananative")
    assert hash_of(d, "asterwake", "live") == "-"
    assert hash_of(d, "bananative", sid, OTHER) == "-"


@pytest.mark.parametrize("args", ["peanuts live " + DK, "bananative live 0100", "bananative nope " + DK])
def test_title_hash_refuses_bad_arguments(d, args):
    rc, out, _, _ = call(d, "title_hash " + args)
    assert rc == 1 and out == []


def test_allow_empty_empties_the_title_and_its_work(d):
    """Undo of a first sync: the snapshot from before has no save of the game."""
    put_game(d, BN_PKG, OTHER, "other")
    sid = snap(d, "bananative")
    put_game(d, BN_PKG, DK, "synced in", extra=("x/y/z.sav",))
    other_before = tree(d.dev(f"{saves(BN_PKG)}/{OTHER}"))
    rc, _, why, _ = call(d, f"restore_title bananative {sid} bananative {DK}")
    assert rc == 1 and "has no save of" in why
    assert tree(d.dev(f"{saves(BN_PKG)}/{DK}")) != {}
    rc, _, why, files = call(d, f"TITLE_ALLOW_EMPTY=1; restore_title bananative {sid} bananative {DK}")
    assert rc == 0, why
    assert files == "0"
    game = d.dev(f"{saves(BN_PKG)}/{DK}")
    # The folders stay, empty, so the app finds no save rather than a missing folder.
    for folder in (game, game + ".work", game + "_device"):
        assert os.path.isdir(folder) and os.listdir(folder) == [], folder
    assert os.path.exists(game + ".lock")
    assert tree(d.dev(f"{saves(BN_PKG)}/{OTHER}")) == other_before
    assert hash_of(d, "bananative", "live") == "-"


def test_allow_empty_without_the_title_in_the_target_writes_nothing(d):
    put_game(d, BN_PKG, OTHER, "other")
    sid = snap(d, "bananative")
    before = tree(d.dev(saves(AW_PKG)))
    rc, _, why, _ = call(d, f"TITLE_ALLOW_EMPTY=1; restore_title bananative {sid} asterwake {DK}")
    assert rc == 0, why
    assert tree(d.dev(saves(AW_PKG))) == before
    assert not os.path.exists(d.dev(f"{saves(AW_PKG)}/{DK}"))


def test_failed_precheck_changes_nothing(d):
    put_game(d, BN_PKG, DK, "from bananative")
    sid = snap(d, "bananative")
    put_game(d, AW_PKG, DK, "asterwake's own", extra=("0/extra.sav",))
    before = tree(d.dev(saves(AW_PKG)))
    marker = d.dev("/data/local/tmp/precheck.ran")
    rc, _, why, _ = call(d, f'pre() {{ : > "{marker}"; return 1; }}; TITLE_PRECHECK=pre; '
                            f"restore_title bananative {sid} asterwake {DK}")
    assert rc == 1 and why == "precheck"
    assert os.path.exists(marker)
    assert tree(d.dev(saves(AW_PKG))) == before
    assert not [c for c in d.shim_calls() if c.startswith(("chown ", "chcon ")) and saves(AW_PKG) in c]


def test_precheck_runs_only_after_the_checks(d):
    put_game(d, BN_PKG, DK, "from bananative")
    sid = snap(d, "bananative")
    marker = d.dev("/data/local/tmp/precheck.ran")
    rc, _, why, _ = call(d, f'pre() {{ : > "{marker}"; }}; TITLE_PRECHECK=pre; '
                            f"restore_title bananative {sid} asterwake 0100FFFF00000000")
    assert rc == 1 and "has no save of" in why
    assert not os.path.exists(marker)


def test_precheck_may_hash_the_live_target(d):
    """Sync's precheck compares the target's live hash with its ledger: title_hash reuses
    the work files restore_title needs afterwards, so they must survive it."""
    put_game(d, BN_PKG, DK, "from bananative")
    sid = snap(d, "bananative")
    put_game(d, AW_PKG, DK, "asterwake's own", extra=("0/extra.sav",))
    put_game(d, AW_PKG, OTHER, "other")
    other_before = tree(d.dev(f"{saves(AW_PKG)}/{OTHER}"))
    want = hash_of(d, "asterwake", "live")
    rc, out, why, _ = call(d, f'pre() {{ h=$(title_hash asterwake live {DK}); echo "pre=$h"; [ "$h" = {want} ]; }}; '
                              f"TITLE_PRECHECK=pre; restore_title bananative {sid} asterwake {DK}")
    assert rc == 0, why
    assert out == [f"pre={want}"]
    game = d.dev(f"{saves(AW_PKG)}/{DK}")
    assert tree(game) == {rel: f"from bananative {rel}" for rel in DK_FILES}
    assert tree(game + ".work") == tree(game)
    assert tree(d.dev(f"{saves(AW_PKG)}/{OTHER}")) == other_before
    assert hash_of(d, "asterwake", "live") == hash_of(d, "bananative", sid)


def call_kept(device, line):
    """call() plus TITLE_KEPT and TITLE_REMOVED."""
    rc, out, why, files = call(device, f'{line}; k=$?; echo "kept=$TITLE_KEPT removed=$TITLE_REMOVED"; (exit $k)')
    counts = dict(x.split("=") for x in out[-1].split())
    return rc, why, files, int(counts["kept"]), int(counts["removed"])


@pytest.mark.parametrize("mode", ["", "TITLE_MODE=keep-folders; "])
def test_folders_only_the_target_has_are_kept(d, mode):
    """Mario Kart World (#118): a small new save from one app must not delete a folder only
    the other app wrote. Target has Play/ and Reenactors/, the source only Play/."""
    d.put(f"{saves(AW_PKG)}/{DK}/Play/account.sav", "aw account")
    d.put(f"{saves(AW_PKG)}/{DK}/Play/ghost1.dat", "aw ghost")
    sid = snap(d, "asterwake")
    d.put(f"{saves(BN_PKG)}/{DK}/Play/account.sav", "bn account")
    d.put(f"{saves(BN_PKG)}/{DK}/Play/old_ghost.dat", "bn stale ghost")
    d.put(f"{saves(BN_PKG)}/{DK}/Reenactors/record_list.sav", "bn records")
    d.put(f"{saves(BN_PKG)}/{DK}/Reenactors/r/1.rp", "bn replay")
    d.put(f"{saves(BN_PKG)}/{DK}/top_only.sav", "bn top file")
    rc, why, files, kept, removed = call_kept(d, f"{mode}restore_title asterwake {sid} bananative {DK}")
    assert rc == 0, (why, d.log())
    assert files == "2" and kept == 1 and removed == 2
    game = d.dev(f"{saves(BN_PKG)}/{DK}")
    assert tree(game) == {"Play/account.sav": "aw account", "Play/ghost1.dat": "aw ghost",
                          "Reenactors/record_list.sav": "bn records", "Reenactors/r/1.rp": "bn replay"}


def test_exact_mode_removes_folders_only_the_target_has(d):
    d.put(f"{saves(AW_PKG)}/{DK}/Play/account.sav", "aw account")
    sid = snap(d, "asterwake")
    d.put(f"{saves(BN_PKG)}/{DK}/Reenactors/record_list.sav", "bn records")
    rc, why, _, kept, _ = call_kept(d, f"TITLE_MODE=exact; restore_title asterwake {sid} bananative {DK}")
    assert rc == 0, why
    assert kept == 0
    assert tree(d.dev(f"{saves(BN_PKG)}/{DK}")) == {"Play/account.sav": "aw account"}


@pytest.mark.parametrize("emu,pkg", [("bananative", BN_PKG), ("asterwake", AW_PKG)])
def test_undo_removes_everything_the_snapshot_lacks(d, emu, pkg):
    """Undo (same app, from -presync) puts back the state from before the sync exactly,
    including removing top-level folders the sync brought in."""
    d.put(f"{saves(pkg)}/{DK}/Play/account.sav", "before")
    d.put(f"{saves(pkg)}/{DK}/Reenactors/record_list.sav", "before records")
    sid = snap(d, emu)
    d.put(f"{saves(pkg)}/{DK}/Play/account.sav", "synced in")
    d.put(f"{saves(pkg)}/{DK}/Play/ghost1.dat", "synced in")
    d.put(f"{saves(pkg)}/{DK}/Brought/new.sav", "synced in")
    d.put(f"{saves(pkg)}/{DK}/top.sav", "synced in")
    rc, why, _, kept, _ = call_kept(d, f"restore_title {emu} {sid} {emu} {DK}")
    assert rc == 0, why
    assert kept == 0
    game = d.dev(f"{saves(pkg)}/{DK}")
    assert tree(game) == {"Play/account.sav": "before", "Reenactors/record_list.sav": "before records"}
    assert not os.path.exists(f"{game}/Brought")
    assert hash_of(d, emu, "live") == hash_of(d, emu, sid)


def test_allow_empty_between_apps_is_exact(d):
    put_game(d, BN_PKG, OTHER, "other")
    sid = snap(d, "bananative")
    d.put(f"{saves(AW_PKG)}/{DK}/Reenactors/record_list.sav", "aw records")
    rc, why, _, kept, _ = call_kept(d, f"TITLE_ALLOW_EMPTY=1; restore_title bananative {sid} asterwake {DK}")
    assert rc == 0, why
    assert kept == 0 and os.listdir(d.dev(f"{saves(AW_PKG)}/{DK}")) == []


def test_bad_mode_changes_nothing(d):
    put_game(d, BN_PKG, DK, "from bananative")
    sid = snap(d, "bananative")
    put_game(d, AW_PKG, DK, "asterwake's own", extra=("x/y.sav",))
    before = tree(d.dev(saves(AW_PKG)))
    rc, _, why, _ = call(d, f"TITLE_MODE=merge; restore_title bananative {sid} asterwake {DK}")
    assert rc == 1 and "TITLE_MODE 'merge'" in why
    assert tree(d.dev(saves(AW_PKG))) == before


@pytest.mark.parametrize("emu,pkg", [("bananative", BN_PKG), ("asterwake", AW_PKG)])
def test_undo_empties_a_device_folder_the_sync_made(d, emu, pkg):
    """The -presync snapshot has <tid>/ but no <tid>_device/; the sync made one. Undo
    leaves it (and its .work) empty, so the title hashes the same as before the sync."""
    d.put(f"{saves(pkg)}/{DK}/Play/account.sav", "before")
    sid = snap(d, emu)
    d.put(f"{saves(pkg)}/{DK}/Play/account.sav", "synced in")
    d.put(f"{saves(pkg)}/{DK}_device/dev.sav", "synced in")
    d.put(f"{saves(pkg)}/{DK}_device/sub/more.sav", "synced in")
    d.put(f"{saves(pkg)}/{DK}_device.work/dev.sav", "synced in")
    rc, why, _, _, _ = call_kept(d, f"restore_title {emu} {sid} {emu} {DK}")
    assert rc == 0, why
    game = d.dev(f"{saves(pkg)}/{DK}")
    assert tree(game) == {"Play/account.sav": "before"}
    for folder in (game + "_device", game + "_device.work"):
        assert os.path.isdir(folder) and os.listdir(folder) == [], folder
    assert hash_of(d, emu, "live") == hash_of(d, emu, sid)


def test_keep_folders_leaves_a_device_folder_the_source_lacks(d):
    d.put(f"{saves(AW_PKG)}/{DK}/Play/account.sav", "aw account")
    sid = snap(d, "asterwake")
    d.put(f"{saves(BN_PKG)}/{DK}_device/dev.sav", "bn device")
    rc, why, _, _, _ = call_kept(d, f"restore_title asterwake {sid} bananative {DK}")
    assert rc == 0, why
    assert tree(d.dev(f"{saves(BN_PKG)}/{DK}_device")) == {"dev.sav": "bn device"}


def test_undo_puts_back_each_files_mode(d):
    """fix_owners gives a recreated file the folder's mode (660 under a 770 folder); undo
    from the app's own snapshot puts back the mode the snapshot recorded."""
    game = d.dev(f"{saves(BN_PKG)}/{DK}")
    d.put(f"{saves(BN_PKG)}/{DK}/Play/account.sav", "before")
    d.put(f"{saves(BN_PKG)}/{DK}/Play/replaced.sav", "before")
    for p in (game, f"{game}/Play"):
        os.chmod(p, 0o770)
    os.chmod(f"{game}/Play/account.sav", 0o640)
    os.chmod(f"{game}/Play/replaced.sav", 0o640)
    sid = snap(d, "bananative")
    os.remove(f"{game}/Play/account.sav")
    d.put(f"{saves(BN_PKG)}/{DK}/Play/replaced.sav", "synced in")
    os.chmod(f"{game}/Play/replaced.sav", 0o600)
    rc, why, _, _, _ = call_kept(d, f"restore_title bananative {sid} bananative {DK}")
    assert rc == 0, why
    assert tree(game) == {"Play/account.sav": "before", "Play/replaced.sav": "before"}
    for name in ("account.sav", "replaced.sav"):
        assert os.stat(f"{game}/Play/{name}").st_mode & 0o7777 == 0o640, name
