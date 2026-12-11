import io
import os
import re
import shutil
import tarfile
import time

import pytest

from harness import RUN

DEST = "/data/media/0/SaveBackups"
SAVES = "/data/media/0/Fake/saves"
LABEL = "u:object_r:media_rw_data_file:s0:c208,c256,c512,c768"
RESTORE_RE = re.compile(r"\d{2}-\d{2} \d{2}:\d{2}:\d{2} restore fake snap=(\S+) pre=(\S+) warn=(none|version)$")


def first_snap(device):
    snaps = device.snaps("fake")
    assert len(snaps) == 1, snaps
    return snaps[0]


def read(device, path):
    with open(device.dev(path)) as f:
        return f.read()


def calls(device, prefix):
    return [i for i, c in enumerate(device.shim_calls()) if c.startswith(prefix)]


def write_snapshot(device, emu, snap, t, members=None, fmt="tgz", states=0, version="1.2.3", dest=DEST):
    """A snapshot made by hand. members: list of TarInfo-like tuples (name, kind, data/link)."""
    d = device.dev(f"{dest}/{emu}")
    os.makedirs(d, exist_ok=True)
    if fmt == "tgz":
        with tarfile.open(os.path.join(d, f"{snap}.tar.gz"), "w:gz") as tar:
            for name, kind, data in members or [("data/media/0/x", "file", "x")]:
                info = tarfile.TarInfo(name)
                if kind == "file":
                    raw = data.encode()
                    info.size = len(raw)
                    tar.addfile(info, io.BytesIO(raw))
                else:
                    info.type = tarfile.SYMTYPE if kind == "symlink" else tarfile.LNKTYPE
                    info.linkname = data
                    tar.addfile(info)
    else:
        os.makedirs(os.path.join(d, snap), exist_ok=True)
    with open(os.path.join(d, f"{snap}.meta"), "w") as f:
        f.write(f"id={snap}\nemu={emu}\ntime={t}\nbytes=1\nfiles=1\nversion={version}\n"
                f"states={states}\nformat={fmt}\nreason=manual\nmanifest:\n")


# ---- restore ----

def test_restore_order_and_content(saves):
    saves.run("now")
    snap = first_snap(saves)
    time.sleep(1.1)
    saves.put(f"{SAVES}/game one.srm", "edited")
    saves.running("com.example.fake", linger=True)
    saves.tar_logged()
    r = saves.run("restore", "fake", snap)
    assert r.returncode == 0, saves.log()
    assert read(saves, f"{SAVES}/game one.srm") == "save-1"
    m = RESTORE_RE.match(saves.log_lines()[-1])
    assert m and m.group(1) == snap and m.group(2).endswith("-prerestore") and m.group(3) == "none"
    pre = m.group(2)
    assert pre in saves.snaps("fake")
    assert saves.meta("fake", pre)[0]["reason"] == "prerestore"
    with tarfile.open(saves.dev(f"{DEST}/fake/{pre}.tar.gz")) as t:
        assert t.extractfile(f"{SAVES[1:]}/game one.srm").read() == b"edited"
    c = saves.shim_calls()
    stage = [i for i, x in enumerate(c) if x.startswith("tar ") and "-xf" in x and "/stage." in x]
    stop = calls(saves, "am force-stop com.example.fake")
    gone = calls(saves, "pidof-> none")
    create = [i for i, x in enumerate(c) if x.startswith("tar ") and "-cf" in x and "prerestore" in x]
    assert stage and stop and gone and create, c
    # unpacked privately and checked first, then stop, wait, pre-restore snapshot
    assert stage[0] < stop[0] < gone[-1] < create[0]
    assert calls(saves, "pidof-> 4321"), "it waited while the app was still running"
    assert not os.path.exists(saves.dev(f"{RUN}/restoring.fake"))
    assert not os.path.exists(saves.dev(f"{RUN}/snap.lock"))
    assert sorted(os.listdir(saves.dev(RUN))) == ["savescript_log.txt"]
    assert "put back" in saves.status()["state"]


def test_restore_keeps_files_added_later(saves):
    saves.run("now")
    snap = first_snap(saves)
    saves.put(f"{SAVES}/newer.srm", "n")
    assert saves.run("restore", "fake", snap).returncode == 0
    assert read(saves, f"{SAVES}/newer.srm") == "n"


OLD = 1700000000  # an mtime well before any restore


def old_saves(device):
    device.put(f"{SAVES}/game one.srm", "save-1", mtime=OLD)
    device.put(f"{SAVES}/sub/game2.srm", "save-2", mtime=OLD + 60)


def test_restore_keeps_mtimes_and_next_now_skips(saves):
    old_saves(saves)
    saves.run("now")
    snap = first_snap(saves)
    assert saves.run("restore", "fake", snap).returncode == 0, saves.log()
    assert int(os.stat(saves.dev(f"{SAVES}/game one.srm")).st_mtime) == OLD
    assert int(os.stat(saves.dev(f"{SAVES}/sub/game2.srm")).st_mtime) == OLD + 60
    pre = RESTORE_RE.match(saves.log_lines()[-1]).group(2)
    assert saves.run("now").returncode == 0
    assert saves.log_lines()[-1].endswith("skip fake unchanged")
    assert saves.snaps("fake") == sorted([snap, pre])
    assert saves.status()["state"].startswith("now: 0 backed up, 1 unchanged")


def test_restore_of_older_content_gets_its_mtime(saves):
    old_saves(saves)
    saves.run("now")
    snap = first_snap(saves)
    saves.put(f"{SAVES}/game one.srm", "edited")
    assert saves.run("restore", "fake", snap).returncode == 0
    assert read(saves, f"{SAVES}/game one.srm") == "save-1"
    assert int(os.stat(saves.dev(f"{SAVES}/game one.srm")).st_mtime) == OLD


def test_edit_after_restore_is_backed_up(saves):
    old_saves(saves)
    saves.run("now")
    snap = first_snap(saves)
    saves.run("restore", "fake", snap)
    time.sleep(1.1)
    saves.put(f"{SAVES}/game one.srm", "played")
    saves.run("now")
    m = re.search(r"backup fake snap=\S+ files=2 changed=1 ", saves.log_lines()[-1])
    assert m, saves.log_lines()[-1]
    assert len(saves.snaps("fake")) == 3


def test_tarless_restore_keeps_mtimes(saves):
    saves.no_tar()
    old_saves(saves)
    saves.run("now")
    snap = first_snap(saves)
    saves.put(f"{SAVES}/game one.srm", "edited")
    assert saves.run("restore", "fake", snap).returncode == 0, saves.log()
    assert int(os.stat(saves.dev(f"{SAVES}/game one.srm")).st_mtime) == OLD


UNSAFE = {
    "dotdot": [("data/media/0/Fake/saves/../../../evil", "file", "x")],
    "absolute": [("/data/evil", "file", "x")],
    "outside": [("data/media/0/Other/evil", "file", "x")],
    "dot": [("data/media/0/Fake/saves/./evil", "file", "x")],
    "symlink_out": [("data/media/0/Fake/saves/link", "symlink", "/data/system"),
                    ("data/media/0/Fake/saves/link/evil", "file", "x")],
    "symlink_rel": [("data/media/0/Fake/saves/link", "symlink", "../../../../evil")],
    "hardlink": [("data/media/0/Fake/saves/hl", "hardlink", "data/media/0/Fake/saves/game one.srm")],
}


@pytest.mark.parametrize("case", sorted(UNSAFE))
def test_unsafe_snapshot_changes_nothing(saves, case):
    write_snapshot(saves, "fake", "2026-01-01_000000", 1767225600, UNSAFE[case])
    saves.running("com.example.fake")
    before = read(saves, f"{SAVES}/game one.srm")
    r = saves.run("restore", "fake", "2026-01-01_000000")
    assert r.returncode == 1
    assert re.search(r" error fake unsafe snapshot \(.+\)$", saves.log_lines()[-1]), saves.log()
    assert "unsafe snapshot, nothing changed" in saves.status()["state"]
    assert saves.snaps("fake") == ["2026-01-01_000000"]
    assert not calls(saves, "am "), "the emulator must not be stopped"
    assert read(saves, f"{SAVES}/game one.srm") == before
    for d, dirs, files in os.walk(os.path.dirname(saves.root)):
        assert "evil" not in files and "hl" not in files and "link" not in files + dirs, d


def test_unsafe_folder_snapshot_with_symlink(saves):
    write_snapshot(saves, "fake", "2026-01-01_000000", 1767225600, fmt="dir")
    base = saves.dev(f"{DEST}/fake/2026-01-01_000000/{SAVES[1:]}")
    os.makedirs(base)
    os.symlink("/etc", os.path.join(base, "link"))
    r = saves.run("restore", "fake", "2026-01-01_000000")
    assert r.returncode == 1 and " error fake unsafe snapshot (link or special file: " in saves.log_lines()[-1]


def test_link_in_target_aborts_before_copy(saves, tmp_path):
    saves.run("now")
    snap = first_snap(saves)
    outside = tmp_path / "outside"
    outside.mkdir()
    sub = saves.dev(f"{SAVES}/sub")
    os.remove(os.path.join(sub, "game2.srm"))
    os.rmdir(sub)
    os.symlink(str(outside), sub)
    r = saves.run("restore", "fake", snap)
    assert r.returncode == 1
    assert "unsafe target" in saves.status()["state"]
    assert os.listdir(outside) == []


def test_ownership_copied_from_target_folder(saves):
    saves.run("now")
    snap = first_snap(saves)
    os.remove(saves.dev(f"{SAVES}/sub/game2.srm"))
    os.rmdir(saves.dev(f"{SAVES}/sub"))
    os.remove(saves.dev(f"{SAVES}/game one.srm"))
    saves.labels({SAVES: LABEL})
    assert saves.run("restore", "fake", snap).returncode == 0, saves.log()
    st = os.stat(saves.dev(SAVES))
    owner = f"{st.st_uid}:{st.st_gid}"
    dmode = format(st.st_mode & 0o7777, "o")
    fmode = "".join(str(int(x) & 6) for x in dmode[-3:])
    c = saves.shim_calls()
    for p in (f"{SAVES}/sub", f"{SAVES}/sub/game2.srm", f"{SAVES}/game one.srm"):
        host = saves.dev(p)
        assert f"chown {owner} {host}" in c, c
        assert f"chcon {LABEL} {host}" in c, c
    assert f"chmod {dmode} {saves.dev(SAVES + '/sub')}" in c
    assert f"chmod {fmode} {saves.dev(SAVES + '/sub/game2.srm')}" in c
    assert re.search(r"owner fake fixed=3 skipped=0 label=chcon$", saves.log(), re.M)


def test_replaced_file_keeps_mode_but_gets_owner(saves):
    saves.run("now")
    snap = first_snap(saves)
    saves.put(f"{SAVES}/game one.srm", "edited")
    assert saves.run("restore", "fake", snap).returncode == 0
    c = saves.shim_calls()
    host = saves.dev(f"{SAVES}/game one.srm")
    assert any(x.startswith("chown ") and x.endswith(host) for x in c)
    assert not any(x.startswith("chmod ") and x.endswith(host) for x in c)


def test_sd_card_skips_owner_fix(device):
    device.conf('SETTLE=0\nEMU_sd="com.example.sd|/storage/3A0D-5000/Emu/saves|-"\nGAMES_sd=_shared\n')
    device.put("/storage/3A0D-5000/Emu/saves/x.sav", "x")
    device.mounts("/dev/block/dm-5 /data f2fs rw 0 0\n"
                  "/dev/block/vold/public:179,129 /mnt/media_rw/3A0D-5000 exfat rw 0 0\n"
                  "/dev/fuse /storage/3A0D-5000 fuse rw 0 0\n")
    device.run("now")
    snap = device.snaps("sd")[0]
    device.put("/storage/3A0D-5000/Emu/saves/x.sav", "changed")
    assert device.run("restore", "sd", snap).returncode == 0, device.log()
    assert read(device, "/storage/3A0D-5000/Emu/saves/x.sav") == "x"
    # The only chown is the run folder's own (made root's), never a restored file's.
    assert [c for c in device.shim_calls() if c.startswith("chown ")] == [f"chown 0:0 {device.dev(RUN)}"]
    assert not calls(device, "chcon ")
    assert re.search(r"owner sd fixed=0 skipped=1 label=none$", device.log(), re.M)


def test_states_version_warning(saves):
    saves.conf(open(os.path.join(saves.here, "savescript.conf")).read().replace("STATES=0", "STATES=1"))
    saves.run("now")
    snap = first_snap(saves)
    saves.version("com.example.fake", "2.0.0")
    assert saves.run("restore", "fake", snap).returncode == 0
    assert RESTORE_RE.match(saves.log_lines()[-1]).group(3) == "version"
    pre = RESTORE_RE.match(saves.log_lines()[-1]).group(2)
    assert saves.meta("fake", pre)[0]["states"] == "1"


def test_no_version_warning_without_states(saves):
    saves.run("now")
    snap = first_snap(saves)
    saves.version("com.example.fake", "2.0.0")
    saves.run("restore", "fake", snap)
    assert RESTORE_RE.match(saves.log_lines()[-1]).group(3) == "none"


def test_pidof_timeout_changes_nothing(saves):
    saves.run("now")
    snap = first_snap(saves)
    saves.put(f"{SAVES}/game one.srm", "edited")
    saves.running("com.example.fake", stubborn=True)
    r = saves.run("restore", "fake", snap)
    assert r.returncode == 1
    assert "did not stop" in saves.log_lines()[-1]
    assert read(saves, f"{SAVES}/game one.srm") == "edited"
    assert saves.snaps("fake") == [snap]


def test_failed_prerestore_snapshot_aborts(saves):
    saves.run("now")
    snap = first_snap(saves)
    saves.put(f"{SAVES}/game one.srm", "edited")
    saves.tar_create_fails()
    r = saves.run("restore", "fake", snap)
    assert r.returncode == 1
    assert "pre-restore snapshot failed" in saves.log_lines()[-1]
    assert read(saves, f"{SAVES}/game one.srm") == "edited"


def test_tarless_folder_restore(saves):
    saves.no_tar()
    saves.run("now")
    snap = first_snap(saves)
    time.sleep(1.1)
    saves.put(f"{SAVES}/game one.srm", "edited")
    os.remove(saves.dev(f"{SAVES}/sub/game2.srm"))
    assert saves.run("restore", "fake", snap).returncode == 0, saves.log()
    assert read(saves, f"{SAVES}/game one.srm") == "save-1"
    assert read(saves, f"{SAVES}/sub/game2.srm") == "save-2"
    pre = RESTORE_RE.match(saves.log_lines()[-1]).group(2)
    assert saves.meta("fake", pre)[0]["format"] == "dir"


# ---- a folder snapshot is restored from a private copy (#58) ----

def folder_snapshot(device):
    """No tar: a plain-folder snapshot of the saves, then the saves edited."""
    device.no_tar()
    device.run("now")
    snap = first_snap(device)
    assert device.meta("fake", snap)[0]["format"] == "dir"
    device.put(f"{SAVES}/game one.srm", "edited")
    return snap


def secret_file(device):
    """Another app's private file, which only root can read on the device."""
    return device.put("/data/data/com.other.app/files/secret.txt", "secret data")


def staged_left(device):
    run = device.dev(RUN)
    return [n for n in os.listdir(run) if n.startswith("stage.")] if os.path.isdir(run) else []


def test_folder_snapshot_restores_from_a_private_copy(saves):
    snap = folder_snapshot(saves)
    os.remove(saves.dev(f"{SAVES}/sub/game2.srm"))
    assert saves.run("restore", "fake", snap).returncode == 0, saves.log()
    assert read(saves, f"{SAVES}/game one.srm") == "save-1"
    assert read(saves, f"{SAVES}/sub/game2.srm") == "save-2"
    # The private copy keeps the snapshot's modified times, and so do the restored files.
    src = os.stat(saves.dev(f"{DEST}/fake/{snap}/{ONE}"))
    assert int(os.stat(saves.dev(f"{SAVES}/game one.srm")).st_mtime) == int(src.st_mtime)
    assert staged_left(saves) == []


def test_folder_snapshot_file_swapped_for_a_link_after_staging_is_never_followed(saves):
    snap = folder_snapshot(saves)
    secret = secret_file(saves)
    src = saves.dev(f"{DEST}/fake/{snap}/{ONE}")
    # After the checks, while the emulator is being stopped, an app swaps the snapshot's
    # file for a link to another app's private file.
    saves.shim("am", f'[ "$1" = force-stop ] && {{ rm -f "{src}"; ln -s "{secret}" "{src}"; }}\n')
    assert saves.run("restore", "fake", snap).returncode == 0, saves.log()
    assert os.path.islink(src), "the swap happened"
    assert read(saves, f"{SAVES}/game one.srm") == "save-1"
    for d, _, files in os.walk(saves.dev(SAVES)):
        for f in files:
            assert open(os.path.join(d, f)).read() != "secret data", f
    assert staged_left(saves) == []


@pytest.mark.parametrize("what", ["file", "folder", "snapshot", "fifo"])
def test_link_or_special_file_in_a_folder_snapshot_is_refused_before_the_stop(saves, what):
    snap = folder_snapshot(saves)
    secret = secret_file(saves)
    base = saves.dev(f"{DEST}/fake/{snap}")
    if what == "file":
        os.remove(os.path.join(base, ONE))
        os.symlink(secret, os.path.join(base, ONE))
    elif what == "folder":
        sub = os.path.join(base, SAVES[1:], "sub")
        shutil.rmtree(sub)
        os.symlink(os.path.dirname(secret), sub)
    elif what == "snapshot":
        moved = base + ".moved"
        os.rename(base, moved)
        os.symlink(moved, base)
    else:
        os.mkfifo(os.path.join(base, SAVES[1:], "pipe"))
    r = saves.run("restore", "fake", snap)
    assert r.returncode == 1
    assert " error fake unsafe snapshot (link or special file: " in saves.log_lines()[-1], saves.log()
    assert "unsafe snapshot, nothing changed (link or special file: " in saves.status()["state"]
    assert not calls(saves, "am "), "the emulator must not be stopped"
    assert read(saves, f"{SAVES}/game one.srm") == "edited"
    assert staged_left(saves) == []


# ---- the snapshot against its manifest (#48) ----

def rewrite_archive(device, snap, change):
    """Rebuilds snapshot snap's tar.gz; change(name, data) returns new data, or None to drop
    the member. Extra members come from change("+", None) as a {name: data} dict."""
    path = device.dev(f"{DEST}/fake/{snap}.tar.gz")
    members = []
    with tarfile.open(path) as t:
        for m in t.getmembers():
            data = t.extractfile(m).read() if m.isfile() else None
            if m.isfile():
                data = change(m.name, data)
                if data is None:
                    continue
            members.append((m, data))
    extra = change("+", None) or {}
    with tarfile.open(path, "w:gz") as t:
        for m, data in members:
            if data is None:
                t.addfile(m)
            else:
                m.size = len(data)
                t.addfile(m, io.BytesIO(data))
        for name, data in extra.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))


ONE = f"{SAVES[1:]}/game one.srm"


def damaged(device, why):
    """The restore was refused before the emulator was stopped, and nothing changed."""
    assert device.log_lines()[-1].endswith(" error fake snapshot damaged"), device.log_lines()[-1]
    state = device.status()["state"]
    assert state.startswith("restore failed: snapshot damaged, nothing changed") and why in state, state
    assert not calls(device, "am "), "the emulator must not be stopped"
    assert not [s for s in device.snaps("fake") if s.endswith("-prerestore")]
    assert read(device, f"{SAVES}/game one.srm") == "edited"
    assert sorted(os.listdir(device.dev(RUN))) == ["savescript_log.txt"]


@pytest.mark.parametrize("case,why", [
    ("changed", "changed data/media/0/Fake/saves/game one.srm"),  # same size, other content
    ("missing", "missing data/media/0/Fake/saves/game one.srm"),
    ("extra", "extra data/media/0/Fake/saves/planted.srm"),
])
def test_damaged_snapshot_changes_nothing(saves, case, why):
    saves.run("now")
    snap = first_snap(saves)
    saves.put(f"{SAVES}/game one.srm", "edited")
    rewrite_archive(saves, snap, {
        "changed": lambda n, d: (b"save-9" if n == ONE else d) if n != "+" else None,
        "missing": lambda n, d: (None if n == ONE else d) if n != "+" else None,
        "extra": lambda n, d: d if n != "+" else {f"{SAVES[1:]}/planted.srm": b"x"},
    }[case])
    saves.running("com.example.fake")
    assert saves.run("restore", "fake", snap).returncode == 1
    damaged(saves, why)


def test_damaged_folder_snapshot_changes_nothing(saves):
    saves.no_tar()
    saves.run("now")
    snap = first_snap(saves)
    saves.put(f"{SAVES}/game one.srm", "edited")
    with open(saves.dev(f"{DEST}/fake/{snap}/{ONE}"), "w") as f:
        f.write("save-9")
    assert saves.run("restore", "fake", snap).returncode == 1
    damaged(saves, "changed data/media/0/Fake/saves/game one.srm")


def test_snapshot_without_hashes_is_checked_by_size(saves):
    saves.no_hash()
    saves.run("now")
    snap = first_snap(saves)
    assert [row[2] for row in saves.meta("fake", snap)[1]] == ["-", "-"]
    saves.put(f"{SAVES}/game one.srm", "edited")
    # Same size, other content: sizes can't tell, so it restores and says why it couldn't.
    rewrite_archive(saves, snap, lambda n, d: (b"save-9" if n == ONE else d) if n != "+" else None)
    assert saves.run("restore", "fake", snap).returncode == 0, saves.log()
    assert [x for x in saves.log_lines() if x.endswith(f" warn fake snapshot {snap} has no hashes to check, checked sizes")]
    assert read(saves, f"{SAVES}/game one.srm") == "save-9"
    # Another size is caught.
    saves.put(f"{SAVES}/game one.srm", "edited")
    rewrite_archive(saves, snap, lambda n, d: (b"longer save" if n == ONE else d) if n != "+" else None)
    assert saves.run("restore", "fake", snap).returncode == 1
    assert saves.log_lines()[-1].endswith(" error fake snapshot damaged")


def test_intact_snapshot_logs_no_size_warning(saves):
    saves.run("now")
    assert saves.run("restore", "fake", first_snap(saves)).returncode == 0, saves.log()
    assert not [x for x in saves.log_lines() if " warn fake " in x]


# ---- between checking the targets and copying (#49) ----

def two_folders(device):
    """Saves in two folders, A and B, backed up; then both edited."""
    device.put(f"{SAVES}/A/x.srm", "x-1")
    device.put(f"{SAVES}/B/y.srm", "y-1")
    device.run("now")
    snap = first_snap(device)
    device.put(f"{SAVES}/A/x.srm", "x-2")
    device.put(f"{SAVES}/B/y.srm", "y-2")
    return snap


def swap_on_first_copy(device, outside, what):
    """A cp that, on the restore's first copy, turns the other folder (what=folder) or the
    other folder's save (what=file) into a link to 'outside', then copies as usual."""
    real = shutil.which("cp")
    base = device.dev(SAVES)
    flag = os.path.join(device.tmp, "swapped")
    body = (
        f'case "$2" in *.restore.*) ;; *) exec "{real}" "$@" ;; esac\n'
        f'if [ ! -e "{flag}" ]; then\n'
        f'  : > "{flag}"\n'
        '  case "$2" in */saves/A/*) d=B; f=y.srm ;; *) d=A; f=x.srm ;; esac\n'
        f'  if [ {what} = folder ]; then mv "{base}/$d" "{base}/$d.moved"; ln -s "{outside}" "{base}/$d"\n'
        f'  else rm -f "{base}/$d/$f"; ln -s "{outside}/$f" "{base}/$d/$f"; fi\n'
        'fi\n'
        f'exec "{real}" "$@"\n'
    )
    device.shim("cp", body)


@pytest.mark.parametrize("what", ["folder", "file"])
def test_link_made_between_plan_and_copy_is_refused(device, tmp_path, what):
    snap = two_folders(device)
    outside = tmp_path / "outside"
    outside.mkdir()
    swap_on_first_copy(device, str(outside), what)
    r = device.run("restore", "fake", snap)
    assert r.returncode == 1, device.log()
    line = device.log_lines()[-1]
    assert re.search(r" error fake unsafe target: /data/media/0/Fake/saves/[AB](/[xy]\.srm)? is a link, "
                     r"copy stopped after [01] files; pre-restore snapshot \S+-prerestore has", line), line
    assert os.listdir(outside) == [], "nothing may be written through the link"
    for d, _, files in os.walk(device.dev(SAVES)):
        assert not [f for f in files if ".restore." in f], (d, files)


def test_files_are_replaced_by_rename_and_keep_their_mode(saves):
    saves.run("now")
    snap = first_snap(saves)
    target = saves.dev(f"{SAVES}/game one.srm")
    saves.put(f"{SAVES}/game one.srm", "edited")
    os.chmod(target, 0o640)
    before = os.stat(target).st_ino
    assert saves.run("restore", "fake", snap).returncode == 0, saves.log()
    assert read(saves, f"{SAVES}/game one.srm") == "save-1"
    assert os.stat(target).st_ino != before, "a new file renamed over the old one"
    # chmod is a logging shim here: the replaced file's mode was put on the temp file.
    assert [c for c in saves.shim_calls() if re.fullmatch(r"chmod 640 .*/\.game one\.srm\.restore\.\d+", c)]
    for d, _, files in os.walk(saves.dev(SAVES)):
        assert not [f for f in files if ".restore." in f], (d, files)


def test_restore_bad_input(saves):
    assert saves.run("restore", "fake").returncode == 2
    assert saves.run("restore", "fake", "../x").returncode == 2
    assert saves.run("restore", "fake", "2026-01-01_000000").returncode == 1
    assert "no snapshot" in saves.status()["state"]


# ---- prune ----

def midnight():
    lt = time.localtime()
    return int(time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1)))


def snap_at(t, pre=False):
    return time.strftime("%Y-%m-%d_%H%M%S", time.localtime(t)) + ("-prerestore" if pre else "")


def prune_conf(device, keep, daily):
    device.conf(f"SETTLE=0\nKEEP={keep}\nKEEP_DAILY={daily}\n"
                'EMU_fake="com.example.fake|/sdcard/Fake/saves|-"\nGAMES_fake=_shared\n')


def test_retention_across_days(device):
    prune_conf(device, keep=2, daily=3)
    m = midnight()
    day = 86400
    plan = {
        snap_at(m + 180): True,                 # today, newest
        snap_at(m + 120): True,                 # today, second (KEEP=2)
        snap_at(m + 60): False,                 # today, third
        snap_at(m - day + 120): True,           # yesterday, newest of the day
        snap_at(m - day + 60): False,
        snap_at(m - 2 * day + 60): True,        # 2 days ago, inside KEEP_DAILY=3
        snap_at(m - 5 * day + 60): False,       # too old
        snap_at(m - 10 * day, pre=True): True,  # pre-restore, younger than 30 days
        snap_at(m - 40 * day, pre=True): False,  # pre-restore, too old
    }
    for snap in plan:
        t = int(time.mktime(time.strptime(snap[:17], "%Y-%m-%d_%H%M%S")))
        write_snapshot(device, "fake", snap, t)
    write_snapshot(device, "fake", "my-copy", 1)  # not a snapshot id: never touched
    r = device.run("prune")
    assert r.returncode == 0
    kept = set(device.snaps("fake"))
    assert kept == {s for s, keep in plan.items() if keep} | {"my-copy"}
    assert device.log_lines()[-1].endswith("prune fake removed=4")
    left = os.listdir(device.dev(f"{DEST}/fake"))
    assert len([n for n in left if n.endswith(".tar.gz")]) == len(kept)
    assert device.status()["state"] == "prune: removed 4 snapshots"


def test_prune_never_removes_newest(device):
    prune_conf(device, keep=0, daily=0)
    m = midnight() - 60 * 86400
    for i in range(3):
        write_snapshot(device, "fake", snap_at(m + i * 60), m + i * 60)
    write_snapshot(device, "fake", snap_at(m + 600, pre=True), m + 600)
    device.run("prune", "fake")
    assert device.snaps("fake") == [snap_at(m + 600, pre=True)]


def test_prune_removes_folder_snapshots(device):
    prune_conf(device, keep=1, daily=0)
    m = midnight() - 60 * 86400
    write_snapshot(device, "fake", snap_at(m), m, fmt="dir")
    write_snapshot(device, "fake", snap_at(m + 60), m + 60, fmt="dir")
    device.run("prune", "fake")
    assert not os.path.exists(device.dev(f"{DEST}/fake/{snap_at(m)}"))
    assert os.path.isdir(device.dev(f"{DEST}/fake/{snap_at(m + 60)}"))


def test_now_prunes_after_backup(device):
    prune_conf(device, keep=1, daily=0)
    device.put(f"{SAVES}/a.srm", "1")
    device.run("now")
    time.sleep(1.1)
    device.put(f"{SAVES}/a.srm", "22")
    device.run("now")
    assert len(device.snaps("fake")) == 1
    assert device.log_lines()[-1].endswith("prune fake removed=1")


def test_prune_bad_id(device):
    assert device.run("prune", "../x").returncode == 2
