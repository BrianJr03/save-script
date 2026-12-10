"""Restore of PC games (#70): each save goes back into the app and container it came from,
never through a link, never into a container that is gone, and not while any process of
the app's uid (Wine, box64, the game) still runs. Trees from the Thor probe (test_pc)."""
import io
import os
import re
import shutil
import subprocess
import tarfile

import pytest

from harness import PACKAGE, SHELL
from test_pc import (DEST, GH, GH_PKG, GN_HOME, GN_PKG, STEAM_U, XUSER, conf, gamehub, gamenative, gh_c,
                     gn_c, link)

LABEL_GN = "u:object_r:app_data_file:s0:c124,c256,c512,c768"
LABEL_GH = "u:object_r:app_data_file:s0:c135,c256,c512,c768"
MOUNTS = "/dev/block/dm-5 /data f2fs rw 0 0\n"

BALATRO_GH = f"{gh_c('virtual_containers/7281')}/{STEAM_U}/AppData/Roaming/Balatro"
HOLLOW = f"{gh_c('containers/0')}/{STEAM_U}/Saved Games/Hollow Knight"
PUBLIC = f"{gh_c('containers/0')}/users/Public/Documents/Shared Game"
ROCKSTAR = f"{gh_c('virtual_containers/2551')}/{STEAM_U}/AppData/Local/Rockstar Games"
GH_GAMES = "virtual_containers/7281:AppData/Roaming/Balatro|containers/0:Saved Games/Hollow Knight"

BALATRO_GN = f"{gn_c('xuser-STEAM_2379780')}/{XUSER}/AppData/Roaming/Balatro"
GTA_ROAMING = f"{gn_c('xuser-CUSTOM_GAME_532440121')}/{XUSER}/AppData/Roaming"
GTA = f"{GTA_ROAMING}/Goldberg SocialClub Emu Saves/GTA5"
GN_GAMES = ("xuser-STEAM_2379780:AppData/Roaming/Balatro"
            "|xuser-CUSTOM_GAME_532440121:AppData/Roaming/Goldberg SocialClub Emu Saves/GTA5")

# Bytes a text write would change: NUL, CR LF, high bytes.
BLOB = bytes(range(256)) * 4 + b"\r\n\x00end"


def put_bytes(device, path, data):
    host = device.dev(path)
    os.makedirs(os.path.dirname(host), exist_ok=True)
    with open(host, "wb") as f:
        f.write(data)


def get_bytes(device, path):
    with open(device.dev(path), "rb") as f:
        return f.read()


def tree(device, path):
    """{relative path: bytes} of every file under device folder path."""
    root = device.dev(path)
    out = {}
    for d, _, files in os.walk(root):
        for n in files:
            p = os.path.join(d, n)
            with open(p, "rb") as f:
                out[os.path.relpath(p, root)] = f.read()
    return out


def backed_up(device, emu, games, extra=""):
    pkg = GH_PKG if emu == "gamehub_lite" else GN_PKG
    conf(device, emu, pkg, games, extra)
    r = device.run("now")
    assert r.returncode == 0, device.log()
    snaps = device.snaps(emu)
    assert len(snaps) == 1, device.log()
    return snaps[0]


def prerestore(device, emu):
    pre = [s for s in device.snaps(emu) if s.endswith("-prerestore")]
    return pre[0] if pre else None


@pytest.fixture
def gh(device):
    gamehub(device)
    put_bytes(device, f"{BALATRO_GH}/1/profile.jkr", BLOB)
    return device


@pytest.fixture
def gn(device):
    gamenative(device)
    put_bytes(device, f"{GTA}/0F74F4C4/SGTA400", BLOB)
    return device


# ---- round trip ----

def test_gamehub_round_trip_is_byte_exact(gh):
    snap = backed_up(gh, "gamehub_lite", GH_GAMES, "PC_MAX_MB=1\n")
    before = {BALATRO_GH: tree(gh, BALATRO_GH), HOLLOW: tree(gh, HOLLOW)}
    put_bytes(gh, f"{BALATRO_GH}/1/profile.jkr", b"edited")
    put_bytes(gh, f"{BALATRO_GH}/1/save.jkr", b"edited")
    os.remove(gh.dev(f"{HOLLOW}/user1.dat"))
    put_bytes(gh, f"{PUBLIC}/save.dat", b"public edited")
    r = gh.run("restore", "gamehub_lite", snap)
    assert r.returncode == 0, gh.log()
    for path, files in before.items():
        assert tree(gh, path) == files
    # Not in the snapshot: left alone.
    assert get_bytes(gh, f"{PUBLIC}/save.dat") == b"public edited"
    assert re.search(rf"restore gamehub_lite snap={snap} pre=\S+-prerestore warn=none$", gh.log(), re.M)


def test_prerestore_takes_every_save_folder_of_every_container_ignoring_the_cap(gh):
    snap = backed_up(gh, "gamehub_lite", GH_GAMES, "PC_MAX_MB=1\n")
    assert gh.run("restore", "gamehub_lite", snap).returncode == 0, gh.log()
    pre = prerestore(gh, "gamehub_lite")
    assert pre and gh.meta("gamehub_lite", pre)[0]["games"] == "*"
    names = gh.archive_names("gamehub_lite", pre)
    for folder in (BALATRO_GH, HOLLOW, PUBLIC, ROCKSTAR):
        assert any(n.startswith(folder[1:] + "/") for n in names), (folder, names)
    # Rockstar's 2 MB Social Club folder is over PC_MAX_MB=1 but still in the safety copy.
    assert f"{ROCKSTAR[1:]}/Social Club/big.bin" in names


def test_gamenative_round_trip_into_a_container_without_the_save_yet(gn):
    snap = backed_up(gn, "gamenative", GN_GAMES)
    before = {BALATRO_GN: tree(gn, BALATRO_GN), GTA: tree(gn, GTA)}
    # The save folder itself is gone (a reinstall, a wiped save): the container is still there.
    shutil.rmtree(gn.dev(f"{GTA_ROAMING}/Goldberg SocialClub Emu Saves"))
    put_bytes(gn, f"{BALATRO_GN}/1/save.jkr", b"edited")
    r = gn.run("restore", "gamenative", snap)
    assert r.returncode == 0, gn.log()
    for path, files in before.items():
        assert tree(gn, path) == files


def test_owner_mode_and_label_come_from_the_folder_above(gn):
    snap = backed_up(gn, "gamenative", GN_GAMES)
    shutil.rmtree(gn.dev(f"{GTA_ROAMING}/Goldberg SocialClub Emu Saves"))
    os.chmod(gn.dev(GTA_ROAMING), 0o700)
    put_bytes(gn, f"{BALATRO_GN}/1/save.jkr", b"edited")
    gn.mounts(MOUNTS)
    gn.labels({GTA_ROAMING: LABEL_GN, f"{BALATRO_GN}/1": LABEL_GN})
    assert gn.run("restore", "gamenative", snap).returncode == 0, gn.log()
    st = os.stat(gn.dev(GTA_ROAMING))
    owner = f"{st.st_uid}:{st.st_gid}"
    c = gn.shim_calls()
    new = [f"{GTA_ROAMING}/Goldberg SocialClub Emu Saves", GTA, f"{GTA}/0F74F4C4", f"{GTA}/0F74F4C4/SGTA400",
           f"{GTA}/x.sav"]
    for p in new:
        host = gn.dev(p)
        assert f"chown {owner} {host}" in c, (p, c)
        assert f"chcon {LABEL_GN} {host}" in c, (p, c)
    assert f"chmod 700 {gn.dev(GTA)}" in c
    assert f"chmod 600 {gn.dev(GTA + '/0F74F4C4/SGTA400')}" in c
    # A replaced file gets the owner and label, and keeps its mode.
    host = gn.dev(f"{BALATRO_GN}/1/save.jkr")
    assert f"chcon {LABEL_GN} {host}" in c
    assert any(x.startswith("chown ") and x.endswith(host) for x in c)
    assert not any(x.startswith("chmod ") and x.endswith(host) for x in c)
    assert re.search(r"owner gamenative fixed=6 skipped=0 label=chcon$", gn.log(), re.M)


# ---- the app must be closed ----

def test_refuses_while_a_wine_process_of_the_app_runs(gn):
    snap = backed_up(gn, "gamenative", GN_GAMES)
    put_bytes(gn, f"{BALATRO_GN}/1/save.jkr", b"edited")
    # app.gamenative itself is gone after the force-stop, Wine is not.
    gn.uid_running(GN_PKG, os.getuid(), [("12005", "wineserver"), ("12013", "C:\\windows\\system32\\services.exe")],
                   stay=True)
    r = gn.run("restore", "gamenative", snap)
    assert r.returncode == 1
    state = gn.status()["state"]
    assert "app.gamenative did not stop (still running: wineserver, C:/windows/system32/services.exe)" in state
    assert "nothing changed" in state
    assert get_bytes(gn, f"{BALATRO_GN}/1/save.jkr") == b"edited"
    assert prerestore(gn, "gamenative") is None
    assert "am force-stop app.gamenative" in gn.shim_calls()


def test_wine_processes_that_end_with_the_force_stop_let_it_go_on(gn):
    snap = backed_up(gn, "gamenative", GN_GAMES)
    put_bytes(gn, f"{BALATRO_GN}/1/save.jkr", b"edited")
    gn.running(GN_PKG)
    gn.uid_running(GN_PKG, os.getuid(), [("12005", "wineserver")])
    # Another app's processes (another uid) never count.
    gn.uid_running(GH_PKG, os.getuid() + 1, [("8867", "gamehub.lite")], stay=True)
    assert gn.run("restore", "gamenative", snap).returncode == 0, gn.log()
    assert get_bytes(gn, f"{BALATRO_GN}/1/save.jkr") == b"balatro gn"


def test_refuses_when_ps_cannot_list_by_uid(gn):
    snap = backed_up(gn, "gamenative", GN_GAMES)
    gn.shim("ps", 'echo "  PID NAME"\n')
    assert gn.run("restore", "gamenative", snap).returncode == 1
    assert "cannot list the processes of app.gamenative" in gn.status()["state"]
    assert prerestore(gn, "gamenative") is None


def test_refuses_when_the_app_folder_is_not_an_app_uid(gn):
    snap = backed_up(gn, "gamenative", GN_GAMES)
    gn.extra_env["SB_APP_UID_MIN"] = str(os.getuid() + 1)
    assert gn.run("restore", "gamenative", snap).returncode == 1
    assert "cannot read the app's user from /data/data/app.gamenative, nothing changed" in gn.status()["state"]
    assert "am force-stop app.gamenative" not in gn.shim_calls()


# ---- links and containers ----

def test_refuses_a_save_folder_that_became_a_link(gh):
    snap = backed_up(gh, "gamehub_lite", GH_GAMES)
    outside = "/data/system/elsewhere"
    os.makedirs(gh.dev(outside))
    shutil.rmtree(gh.dev(f"{BALATRO_GH}/1"))
    link(gh, f"{BALATRO_GH}/1", outside)
    r = gh.run("restore", "gamehub_lite", snap)
    assert r.returncode == 1
    assert "unsafe target" in gh.status()["state"]
    assert os.listdir(gh.dev(outside)) == []


def test_refuses_a_folder_above_the_save_that_became_a_link(gh):
    snap = backed_up(gh, "gamehub_lite", GH_GAMES)
    outside = "/data/system/elsewhere"
    os.makedirs(gh.dev(outside))
    roaming = f"{gh_c('virtual_containers/7281')}/{STEAM_U}/AppData/Roaming"
    shutil.rmtree(gh.dev(roaming))
    link(gh, roaming, outside)
    r = gh.run("restore", "gamehub_lite", snap)
    assert r.returncode == 1
    assert "nothing changed" in gh.status()["state"]
    assert os.listdir(gh.dev(outside)) == []
    assert "am force-stop gamehub.lite" not in gh.shim_calls()


def test_a_container_that_is_gone_fails_and_is_not_made_again(gh):
    snap = backed_up(gh, "gamehub_lite", GH_GAMES)
    shutil.rmtree(gh.dev(f"{GH}/virtual_containers/7281"))
    put_bytes(gh, f"{HOLLOW}/user1.dat", b"edited")
    r = gh.run("restore", "gamehub_lite", snap)
    assert r.returncode == 1
    state = gh.status()["state"]
    assert ("restore failed: the container of virtual_containers/7281:AppData/Roaming/Balatro is gone "
            "(virtual_containers/7281), nothing changed") in state
    assert not os.path.exists(gh.dev(f"{GH}/virtual_containers/7281"))
    assert get_bytes(gh, f"{HOLLOW}/user1.dat") == b"edited"
    assert "am force-stop gamehub.lite" not in gh.shim_calls()
    assert prerestore(gh, "gamehub_lite") is None


def forged(device, emu, snap, path, data=b"x"):
    """A snapshot with one file at device path 'path' and a matching manifest."""
    d = device.dev(f"{DEST}/{emu}")
    os.makedirs(d, exist_ok=True)
    with tarfile.open(os.path.join(d, f"{snap}.tar.gz"), "w:gz") as tar:
        info = tarfile.TarInfo(path[1:])
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    with open(os.path.join(d, f"{snap}.meta"), "w") as f:
        f.write(f"id={snap}\nemu={emu}\ntime=1764000000\nbytes=1\nfiles=1\nversion=-\nstates=0\nformat=tgz\n"
                f"reason=manual\nmanifest:\n{len(data)}\t1764000000\t-\t0\t0\t600\t{path[1:]}\n")


@pytest.mark.parametrize("path", [
    f"{gh_c('containers/0')}/windows/system32/kernel32.dll",
    f"{gh_c('containers/0')}/{STEAM_U}/AppData/Roaming/Microsoft/Crypto/key",
    f"{gh_c('containers/0')}/{STEAM_U}/Documents/loose.txt",
    f"{GH}/components/Gta5_Setting/drive_c/{STEAM_U}/Documents/Rockstar Games/x",
    f"/data/data/{GN_PKG}/files/imagefs_shared/home/xuser-STEAM_2379780/.wine/drive_c/{XUSER}/AppData/Roaming/Balatro/x",
])
def test_a_file_in_no_save_folder_is_an_unsafe_snapshot(gh, path):
    conf(gh, "gamehub_lite", GH_PKG, GH_GAMES)
    forged(gh, "gamehub_lite", "2026-12-10_120000", path)
    r = gh.run("restore", "gamehub_lite", "2026-12-10_120000")
    assert r.returncode == 1
    assert "restore failed: unsafe snapshot, nothing changed (files in no save folder" in gh.status()["state"]
    assert "am force-stop gamehub.lite" not in gh.shim_calls()


# ---- Steam Cloud ----

def test_steam_cloud_games_get_a_warning(gn):
    snap = backed_up(gn, "gamenative", GN_GAMES)
    put_bytes(gn, f"{BALATRO_GN}/1/save.jkr", b"edited")
    assert gn.run("restore", "gamenative", snap).returncode == 0, gn.log()
    log = gn.log()
    assert re.search(r"warn gamenative xuser-STEAM_2379780:AppData/Roaming/Balatro in Steam Cloud, "
                     r"Steam may overwrite the restored save$", log, re.M)
    assert "CUSTOM_GAME_532440121:AppData/Roaming/Goldberg SocialClub Emu Saves/GTA5 in Steam Cloud" not in log
    assert re.search(rf"restore gamenative snap={snap} pre=\S+ warn=steam_cloud$", log, re.M)
    assert gn.status()["state"].endswith("; Steam Cloud may overwrite 1 of these saves")


# ---- the resolver's save folder of a path ----

def unit_of(device, pkg, path):
    r = subprocess.run([SHELL, "-c", '. "$1"; sbr_wine_unit_of "$2" "$3"', "sh",
                        os.path.join(PACKAGE, "savescript_resolve.sh"), pkg, path],
                       capture_output=True, text=True, env=device.env())
    return r.stdout.rstrip("\n").split("\t") if r.returncode == 0 else None


C0 = gh_c("containers/0")
GNB = gn_c("xuser-STEAM_2379780")


@pytest.mark.parametrize("path,unit", [
    (f"{C0}/{STEAM_U}/AppData/Roaming/Balatro/1/save.jkr", f"{C0}/{STEAM_U}/AppData/Roaming/Balatro"),
    (f"{C0}/{STEAM_U}/AppData/LocalLow/Team Cherry/x", f"{C0}/{STEAM_U}/AppData/LocalLow/Team Cherry"),
    (f"{C0}/{STEAM_U}/Documents/My games/Saints Row/s", f"{C0}/{STEAM_U}/Documents/My games/Saints Row"),
    (f"{C0}/{STEAM_U}/Documents/CPY_SAVES/1/s", f"{C0}/{STEAM_U}/Documents/CPY_SAVES"),
    (f"{C0}/{STEAM_U}/Saved Games/Hollow Knight/u", f"{C0}/{STEAM_U}/Saved Games/Hollow Knight"),
    (f"{C0}/users/Public/Documents/Shared Game/s", f"{C0}/users/Public/Documents/Shared Game"),
    (f"{GNB}/{XUSER}/AppData/Roaming/GSE Saves/2379780/remote/d", f"{GNB}/{XUSER}/AppData/Roaming/GSE Saves/2379780"),
    (f"{GNB}/{XUSER}/AppData/Roaming/Goldberg SocialClub Emu Saves/GTA IV/0F74F4C4/SGTA400",
     f"{GNB}/{XUSER}/AppData/Roaming/Goldberg SocialClub Emu Saves/GTA IV"),
    (f"{GNB}/Program Files (x86)/Steam/userdata/352814189/2379780/remote/s",
     f"{GNB}/Program Files (x86)/Steam/userdata/352814189/2379780"),
])
def test_unit_of_a_path_in_a_save_folder(device, path, unit):
    pkg = GH_PKG if path.startswith(f"/data/data/{GH_PKG}/") else GN_PKG
    drive = path[:path.index("/drive_c/") + len("/drive_c")]
    assert unit_of(device, pkg, path) == [drive, unit]


@pytest.mark.parametrize("path", [
    f"{C0}/{STEAM_U}/AppData/Roaming/Microsoft/x",
    f"{C0}/{STEAM_U}/AppData/Local/Temp/x",
    f"{C0}/{STEAM_U}/AppData/Local/Steam/htmlcache/x",
    f"{C0}/{STEAM_U}/AppData/Local/GPUCache/x",
    f"{C0}/{STEAM_U}/AppData/Local/dd_vcredistMSI22B4.txt",
    f"{C0}/{STEAM_U}/AppData/Roaming/GSE Saves/settings/user.ini",
    f"{C0}/{STEAM_U}/Documents/Downloads/setup.exe",
    f"{C0}/{STEAM_U}/Documents/My Games/loose.ini",
    f"{C0}/{STEAM_U}/Saved Games/Hollow Knight",
    f"{C0}/{STEAM_U}/AppData/Roaming/Balatro/../../../../../../../../system/x",
    f"{C0}/{STEAM_U}/AppData/Roaming/./Balatro/x",
    f"{C0}/{STEAM_U}/AppData/Roaming//Balatro/x",
    f"{C0}/windows/system32/kernel32.dll",
    f"{GNB}/Program Files (x86)/Steam/userdata/352814189/7/remote/sharedconfig.vdf",
    f"{GNB}/Program Files (x86)/Steam/userdata/352814189/settings/x",
    f"{GNB}/Program Files (x86)/Steam/steam_settings/configs.user.ini",
    f"{GH}/containers/a:b/drive_c/{STEAM_U}/AppData/Roaming/Balatro/x",
    f"{GH}/components/Gta5_Setting/drive_c/{STEAM_U}/Documents/Rockstar Games/x",
    f"/data/data/{GN_PKG}/files/imagefs_shared/proton/p/base_prefix/.wine/drive_c/{XUSER}/AppData/Roaming/Tpl/x",
    f"/data/data/{GN_PKG}/files/imagefs/home/xuser-STEAM_1/.wine/drive_c/{XUSER}/AppData/Roaming/B/x",
    f"{GN_HOME}/xuser-STEAM_1/drive_c/{XUSER}/AppData/Roaming/B/x",
    f"{GH}/containers/0/.wine/drive_c/{STEAM_U}/AppData/Roaming/B/x",
    f"{C0}/{STEAM_U}/AppData/Roaming/Bal\tatro/x",
])
def test_no_unit_for_a_path_outside_the_save_folders(device, path):
    pkg = GH_PKG if path.startswith(f"/data/data/{GH_PKG}/") else GN_PKG
    assert unit_of(device, pkg, path) is None
