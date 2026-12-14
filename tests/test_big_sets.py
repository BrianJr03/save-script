"""Big save sets (#91): every file is read even when a long argument list would be refused.

On the Thor, toybox find -exec <cmd> {} + made batches execve refused ("Argument list too
long") and the files in them were lost without a word. The shims here refuse a command
line over 70000 bytes the same way.
"""
import os
import shutil

SAVES = "/data/media/0/Fake/saves"
DEEP = SAVES + "/" + "/".join(["a_rather_long_folder_name_for_saves"] * 3)
LIMIT = 70000
N = 900


def limit_args(device, *names):
    for name in names:
        real = shutil.which(name)
        device.shim(name, f'n=$(printf "%s " "$@" | wc -c)\n'
                          f'if [ "$n" -gt {LIMIT} ]; then echo "{name}: Argument list too long" >&2; exit 126; fi\n'
                          f'exec "{real}" "$@"\n')


def big_set(device):
    names = []
    for i in range(N):
        path = f"{DEEP}/save_slot_with_a_long_name_{i:04d}.srm"
        device.put(path, "s" * (i % 5 + 1))
        names.append(path[1:])
    device.version("com.example.fake", "1.2.3")
    return names


def test_snapshot_reads_every_file(device):
    names = big_set(device)
    limit_args(device, "stat", "md5sum", "sha1sum")
    assert device.run("now", "fake").returncode == 0, device.log()
    snap = device.snaps("fake")[0]
    fields, manifest = device.meta("fake", snap)
    assert fields["files"] == str(N)
    assert sorted(m[6] for m in manifest) == sorted(names)
    assert all(len(m[2]) in (32, 40) for m in manifest), "every file has a hash"
    assert len(device.archive_names("fake", snap)) == N
    # Nothing changed: the second run reads the same list and skips.
    device.run("now", "fake")
    assert device.log_lines()[-1].endswith("skip fake unchanged")


def test_unreadable_file_never_makes_a_short_snapshot(device):
    big_set(device)
    device.run("now", "fake")
    first = device.snaps("fake")
    device.put(f"{DEEP}/save_slot_with_a_long_name_0001.srm", "changed")
    # A hash that fails: the manifest is retried, then the snapshot is unstable.
    for name in ("md5sum", "sha1sum"):
        real = shutil.which(name)
        device.shim(name, f'case "$*" in *_0002.srm*) exit 1 ;; esac\nexec "{real}" "$@"\n')
    assert device.run("now", "fake").returncode != 0
    assert device.snaps("fake") == first
    assert device.log_lines()[-2:][0].endswith("error fake cannot read every file")
    assert device.log_lines()[-1].endswith("unstable fake")
    # A size that fails: the games listing can't say which games have files, so no snapshot.
    real = shutil.which("stat")
    device.shim("stat", f'case "$*" in *_0002.srm*) exit 1 ;; esac\nexec "{real}" "$@"\n')
    assert device.run("now", "fake").returncode != 0
    assert device.snaps("fake") == first
    assert device.log_lines()[-1].endswith("error fake cannot read every file")


def test_games_scan_counts_every_file(device):
    big_set(device)
    limit_args(device, "stat")
    assert device.run("games", "fake").returncode == 0, device.log()
    lines = [l.split("\t") for l in device.read(os.path.join(device.here, "savescript_games.txt")).splitlines()]
    [game] = [f for f in lines if f[0] == "GAME"]
    assert game[2] == "_shared" and game[4] == str(sum(i % 5 + 1 for i in range(N)))


def test_games_scan_logs_a_short_read(device):
    big_set(device)
    real = shutil.which("stat")
    device.shim("stat", f'case "$*" in *_0002.srm*) exit 1 ;; esac\nexec "{real}" "$@"\n')
    assert device.run("games", "fake").returncode == 0
    assert "error fake games: cannot read every file, the list may be short" in device.log()


def test_restore_checks_every_file(device):
    big_set(device)
    limit_args(device, "stat", "md5sum", "sha1sum")
    device.run("now", "fake")
    snap = device.snaps("fake")[0]
    target = f"{DEEP}/save_slot_with_a_long_name_0003.srm"
    device.put(target, "lost progress")
    r = device.run("restore", "fake", snap)
    assert r.returncode == 0, device.log()
    assert device.read(device.dev(target)) == "ssss"


def test_restore_refuses_when_it_cannot_check_a_file(device):
    big_set(device)
    device.run("now", "fake")
    snap = device.snaps("fake")[0]
    real = shutil.which("stat")
    # Only the staged copy's check fails: its paths start with ./ (cd into the stage).
    device.shim("stat", f'case "$*" in *./data/*_0004.srm*) exit 1 ;; esac\nexec "{real}" "$@"\n')
    for name in ("md5sum", "sha1sum"):
        real_h = shutil.which(name)
        if real_h:
            device.shim(name, f'case "$*" in *./data/*_0004.srm*) exit 1 ;; esac\nexec "{real_h}" "$@"\n')
    assert device.run("restore", "fake", snap).returncode != 0
    assert "cannot read every unpacked file" in device.status()["state"]


def test_works_without_xargs(device):
    big_set(device)
    device.shim("xargs", "exit 127\n")
    assert device.run("now", "fake").returncode == 0, device.log()
    snap = device.snaps("fake")[0]
    assert device.meta("fake", snap)[0]["files"] == str(N)
