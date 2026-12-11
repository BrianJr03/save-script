"""Snapshots made before #72 hold folders it no longer backs up (Rockstar Games/Launcher,
EasyAntiCheat, ...). A restore puts back the rest and skips those files with a log line;
any other file outside the save folders still refuses the whole snapshot."""
import io
import os
import re
import tarfile

from test_pc import DEST, GH_PKG, STEAM_U, conf, gamehub, gh_c

SNAP = "2026-12-10_120000"
C2551 = gh_c("virtual_containers/2551")
ROCKSTAR = f"{C2551}/{STEAM_U}/AppData/Local/Rockstar Games"
EAC = f"{gh_c('virtual_containers/120813')}/{STEAM_U}/AppData/Roaming/EasyAntiCheat"
GTA4 = f"{ROCKSTAR}/GTA IV/Settings/SETTINGS.CFG"


def old_snapshot(device, files, emu="gamehub_lite", snap=SNAP):
    """A tgz snapshot as SaveScript wrote it before #72: one member per folder on the way
    to each file (below the save folder), no hashes in the manifest."""
    d = device.dev(f"{DEST}/{emu}")
    os.makedirs(d, exist_ok=True)
    dirs = set()
    for path in files:
        rel = path[1:]
        parts = rel.split("/")
        # Folders from the old save folder down (drive_c/users/<u>/AppData/<kind>/<X>).
        start = parts.index("drive_c") + 1
        for i in range(start + 4, len(parts)):
            dirs.add("/".join(parts[:i]))
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for name in sorted(dirs):
            info = tarfile.TarInfo(name)
            info.type = tarfile.DIRTYPE
            info.mode = 0o771
            t.addfile(info)
        for path, data in sorted(files.items()):
            info = tarfile.TarInfo(path[1:])
            info.size = len(data)
            info.mode = 0o660
            info.mtime = 1765000000
            t.addfile(info, io.BytesIO(data))
    with open(f"{d}/{snap}.tar.gz", "wb") as f:
        f.write(buf.getvalue())
    manifest = "".join(f"{len(data)}\t1765000000\t-\t10135\t10135\t660\t{path[1:]}\n"
                       for path, data in sorted(files.items()))
    with open(f"{d}/{snap}.meta", "w") as f:
        f.write(f"id={snap}\nemu={emu}\npackage={GH_PKG}\ntime=1765000000\nbytes=1\nfiles={len(files)}\n"
                f"version=5.1.4\nstates=0\ngames=*\nformat=tgz\nreason=manual\nctl=0.1.5\nmanifest:\n{manifest}")


def read(device, path):
    with open(device.dev(path), "rb") as f:
        return f.read()


OLD_FILES = {
    GTA4: b"gta4 settings from the snapshot",
    f"{ROCKSTAR}/launcher.log": b"old loose log",
    f"{ROCKSTAR}/Launcher/settings.dat": b"old launcher",
    f"{ROCKSTAR}/Launcher/logs/launcher.log": b"old launcher log",
    f"{ROCKSTAR}/Social Club/profile.dat": b"old social club",
    f"{EAC}/settings.json": b"old eac",
    f"{C2551}/{STEAM_U}/Documents/Rockstar Games/GTA V/Profiles/ABC/SGTA50000": b"gta5 from the snapshot",
}


def test_an_old_snapshot_restores_its_saves_and_skips_folders_no_longer_backed_up(device):
    gamehub(device)
    conf(device, "gamehub_lite", GH_PKG, "virtual_containers/2551:AppData/Local/Rockstar Games/GTA IV")
    old_snapshot(device, OLD_FILES)
    r = device.run("restore", "gamehub_lite", SNAP)
    assert r.returncode == 0, device.log()
    assert read(device, GTA4) == OLD_FILES[GTA4]
    gta5 = f"{C2551}/{STEAM_U}/Documents/Rockstar Games/GTA V/Profiles/ABC/SGTA50000"
    assert read(device, gta5) == OLD_FILES[gta5]
    # The skipped files are neither written nor created.
    assert read(device, f"{ROCKSTAR}/Launcher/settings.dat") == b"launcher"
    assert read(device, f"{ROCKSTAR}/launcher.log") == b"loose"
    assert not os.path.exists(device.dev(f"{ROCKSTAR}/Social Club/profile.dat"))
    assert not os.path.exists(device.dev(f"{ROCKSTAR}/Launcher/logs"))
    assert not os.path.exists(device.dev(f"{EAC}/settings.json"))
    log = device.log()
    m = re.search(r" skip gamehub_lite (\d+) files no longer backed up \((.*)\)$", log, re.M)
    assert m, log
    assert m.group(1) == "5"
    assert set(m.group(2).split(", ")) == {
        "virtual_containers/2551:AppData/Local/Rockstar Games",
        "virtual_containers/2551:AppData/Local/Rockstar Games/Launcher",
        "virtual_containers/2551:AppData/Local/Rockstar Games/Social Club",
        "virtual_containers/120813:AppData/Roaming/EasyAntiCheat",
    }
    assert re.search(rf" restore gamehub_lite snap={SNAP} pre=\S+ warn=none$", log, re.M)
    assert "5 files in folders no longer backed up were left out" in device.status()["state"]


def test_a_file_in_windows_still_refuses_the_snapshot(device):
    gamehub(device)
    conf(device, "gamehub_lite", GH_PKG, "virtual_containers/2551:AppData/Local/Rockstar Games/GTA IV")
    files = dict(OLD_FILES)
    files[f"{C2551}/windows/system32/evil.dll"] = b"not a save"
    old_snapshot(device, files)
    r = device.run("restore", "gamehub_lite", SNAP)
    assert r.returncode != 0
    assert "unsafe snapshot" in device.status()["state"], device.status()
    assert read(device, GTA4) != OLD_FILES[GTA4]
    assert not os.path.exists(device.dev(f"{C2551}/windows/system32/evil.dll"))


def test_a_file_in_a_folder_that_was_never_a_save_still_refuses(device):
    """Only what #72 newly left out is skipped: Temp was never backed up."""
    gamehub(device)
    conf(device, "gamehub_lite", GH_PKG, "virtual_containers/2551:AppData/Local/Rockstar Games/GTA IV")
    files = {GTA4: b"x", f"{C2551}/{STEAM_U}/AppData/Local/Temp/t.tmp": b"temp"}
    old_snapshot(device, files)
    assert device.run("restore", "gamehub_lite", SNAP).returncode != 0
    assert "unsafe snapshot" in device.status()["state"]


def test_an_old_snapshot_with_only_skipped_files_restores_nothing(device):
    gamehub(device)
    conf(device, "gamehub_lite", GH_PKG, "virtual_containers/2551:AppData/Local/Rockstar Games/GTA IV")
    old_snapshot(device, {f"{ROCKSTAR}/Launcher/settings.dat": b"old launcher"})
    assert device.run("restore", "gamehub_lite", SNAP).returncode != 0
    assert "has no files" in device.status()["state"], device.status()
    assert read(device, f"{ROCKSTAR}/Launcher/settings.dat") == b"launcher"
