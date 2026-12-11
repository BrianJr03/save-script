"""DroidDeck (#79): a Linux launcher with real Steam. Its Windows games run in Proton
prefixes of its internal Steam library, compatdata/<id>/pfx/drive_c, keyed
compatdata/<id>:<path in drive_c>; Steam's own userdata/<steam id>/<appid> folders are
steam:userdata/<steam id>/<appid>. The tree mirrors the root probe of the user's Thor
(2026-12-11, DroidDeck 0.7.1)."""
import os
import re
import shutil

import pytest

from harness import RUN
from test_pc import GN_PKG, XUSER, archive, games, gamenative, gn_c, link, secrets
from test_pc_restore import BLOB, get_bytes, put_bytes, tree

DD_PKG = "com.droiddeck.launcher"
LINUXFS = f"/data/data/{DD_PKG}/files/linuxfs"
STEAM = f"{LINUXFS}/root/.local/share/Steam"
COMPAT = f"{STEAM}/steamapps/compatdata"
STEAM_U = "users/steamuser"
LABEL = "u:object_r:app_data_file:s0:c239,c256,c512,c768"
MOUNTS = "/dev/block/dm-5 /data f2fs rw 0 0\n"

BAD_FOOTBALL = 4689340
BALATRO = 2379780
GTA = 3961488162  # a non-Steam shortcut's id (2^31 or more)
EMPTY = 3899302187


def dd_c(prefix):
    return f"{COMPAT}/{prefix}/pfx/drive_c"


def acf(device, appid, name):
    device.put(f"{STEAM}/steamapps/appmanifest_{appid}.acf",
               f'"AppState"\n{{\n\t"appid"\t\t"{appid}"\n\t"name"\t\t"{name}"\n\t"installdir"\t\t"{name}"\n}}\n')


def wine_basics(device, c):
    """What Proton puts in every prefix: none of it is a save."""
    device.put(f"{c}/{STEAM_U}/AppData/Roaming/Microsoft/Crypto/key", "ms")
    device.put(f"{c}/{STEAM_U}/AppData/Local/Microsoft/Windows/x", "ms")
    os.makedirs(device.dev(f"{c}/{STEAM_U}/AppData/Local/Temp"), exist_ok=True)
    for d in ("Downloads", "Music", "Pictures", "Templates", "Videos"):
        os.makedirs(device.dev(f"{c}/{STEAM_U}/Documents/{d}"), exist_ok=True)
    os.makedirs(device.dev(f"{c}/users/Public/Documents"), exist_ok=True)
    device.put(f"{c}/windows/system32/kernel32.dll", "dll")


def droiddeck(device):
    secrets(device)
    # Proton's default prefix: FEX's cache only.
    c0 = dd_c(0)
    wine_basics(device, c0)
    device.put(f"{c0}/{STEAM_U}/AppData/Local/fex-emu/cache.bin", "fex")
    # Bad Football: a Godot game with a Steam appmanifest.
    acf(device, BAD_FOOTBALL, "Bad Football")
    bf = dd_c(BAD_FOOTBALL)
    wine_basics(device, bf)
    device.put(f"{bf}/{STEAM_U}/AppData/Roaming/Godot/app_userdata/Bad Football/save.dat", "bf save")
    device.put(f"{bf}/{STEAM_U}/AppData/Local/GameAnalytics/x", "telemetry")
    # Balatro: installed, played, no save folder in its prefix (Steam Cloud keeps it).
    acf(device, BALATRO, "Balatro")
    wine_basics(device, dd_c(BALATRO))
    # A non-Steam GTA IV: Goldberg and Rockstar folders, and DXVK's shader cache.
    g = dd_c(GTA)
    wine_basics(device, g)
    device.put(f"{g}/{STEAM_U}/AppData/Roaming/Goldberg SocialClub Emu Saves/GTA IV/0F74F4C4/SGTA400", "gta save")
    device.put(f"{g}/{STEAM_U}/AppData/Local/Rockstar Games/GTA IV/Settings/SETTINGS.CFG", "gta settings")
    device.put(f"{g}/{STEAM_U}/AppData/Local/dxvk/GTAIV.dxvk-cache", "d" * 4096)
    # A shortcut prefix with nothing in it, and compatdata folders of tools (no pfx).
    wine_basics(device, dd_c(EMPTY))
    os.makedirs(device.dev(f"{COMPAT}/4427310"), exist_ok=True)
    # Not prefixes: a non-numeric compatdata folder, and drive links to the whole device.
    device.put(f"{COMPAT}/tools/pfx/drive_c/{STEAM_U}/AppData/Roaming/Tpl/x", "template")
    link(device, f"{COMPAT}/{GTA}/pfx/dosdevices/z:", "/")
    # Steam's own userdata: the client (7), screenshots (760), controller configs (241100),
    # an empty folder for every game played, config, and one game's cloud files.
    ud = f"{STEAM}/userdata/352814189"
    device.put(f"{ud}/7/remote/sharedconfig.vdf", "client")
    device.put(f"{ud}/760/screenshots.vdf", "shots")
    device.put(f"{ud}/241100/remote/controller.vdf", "pad")
    os.makedirs(device.dev(f"{ud}/{BALATRO}"))
    device.put(f"{ud}/config/localconfig.vdf", "config")
    device.put(f"{ud}/config/.droiddeck-games.json", "{}")
    # The rootfs' links to Steam: never followed.
    link(device, f"{LINUXFS}/root/.steam/steam", "/root/.local/share/Steam")
    link(device, f"{LINUXFS}/root/SD Games", "/mnt/droiddeck-sd/steamapps/common")
    device.version(DD_PKG, "0.7.1")


def conf(device, games_="", extra=""):
    device.conf(f'SETTLE=0\nENABLED=droiddeck\nEMU_droiddeck="{DD_PKG}|@wine_saves|-"\n'
                f'GAMES_droiddeck="{games_}"\n{extra}')


BF_KEY = f"compatdata/{BAD_FOOTBALL}:AppData/Roaming/Godot"
GOLD_KEY = f"compatdata/{GTA}:AppData/Roaming/Goldberg SocialClub Emu Saves/GTA IV"
ROCK_KEY = f"compatdata/{GTA}:AppData/Local/Rockstar Games/GTA IV"
BF = f"{dd_c(BAD_FOOTBALL)}/{STEAM_U}/AppData/Roaming/Godot"
GOLD = f"{dd_c(GTA)}/{STEAM_U}/AppData/Roaming/Goldberg SocialClub Emu Saves/GTA IV"
ROCK = f"{dd_c(GTA)}/{STEAM_U}/AppData/Local/Rockstar Games/GTA IV"


@pytest.fixture
def dd(device):
    droiddeck(device)
    return device


def test_lists_one_unit_per_save_folder_and_nothing_else(dd):
    conf(dd)
    rows, text = games(dd, "droiddeck")
    assert "EMU\tdroiddeck\tscanned" in text
    assert {r[2]: r[6] for r in rows} == {BF_KEY: BF, GOLD_KEY: GOLD, ROCK_KEY: ROCK}
    assert all(len(r) == 8 and r[1] == "droiddeck" and r[3] == "pc" for r in rows), rows
    for word in ("fex-emu", "dxvk", "GameAnalytics", "Microsoft", "Temp", "Downloads", "compatdata/0:",
                 f"compatdata/{EMPTY}", "compatdata/tools", "Tpl", "system32", "dosdevices", "SECRET",
                 "userdata", "SD Games", ".steam"):
        assert word not in text, word


def test_names_from_the_appmanifest_and_from_save_folders(dd):
    conf(dd)
    rows, _ = games(dd, "droiddeck")
    names = {r[2]: r[7] for r in rows}
    assert names[BF_KEY] == "Bad Football"
    # A shortcut has no appmanifest: its folders name it.
    assert names[GOLD_KEY] == "GTA IV"
    assert names[ROCK_KEY] == "GTA IV"


def test_the_appmanifest_names_every_unit_of_a_steam_prefix(dd):
    acf(dd, BAD_FOOTBALL, "Bad Football Deluxe")
    dd.put(f"{dd_c(BAD_FOOTBALL)}/{STEAM_U}/Documents/My Games/BF/save.sav", "bf2")
    conf(dd)
    rows, _ = games(dd, "droiddeck")
    names = {r[2]: r[7] for r in rows}
    assert names[BF_KEY] == "Bad Football Deluxe"
    assert names[f"compatdata/{BAD_FOOTBALL}:Documents/My Games/BF"] == "Bad Football Deluxe"


def test_steam_userdata_with_files_is_a_unit(dd):
    ud = f"{STEAM}/userdata/352814189/{BAD_FOOTBALL}"
    dd.put(f"{ud}/remote/save.dat", "cloud")
    conf(dd)
    rows, text = games(dd, "droiddeck")
    key = f"steam:userdata/352814189/{BAD_FOOTBALL}"
    assert {r[2]: r[6] for r in rows}[key] == ud
    assert {r[2]: r[7] for r in rows}[key] == "Bad Football"
    # The empty Balatro folder, the client's, screenshots, controllers and config are not.
    for word in (f"/{BALATRO}", "/7", "/760", "/241100", "config"):
        assert f"steam:userdata/352814189{word}" not in text, word


def test_a_link_on_the_way_to_a_prefix_is_never_followed(device):
    droiddeck(device)
    # compatdata itself replaced by a link to a prefix elsewhere.
    elsewhere = "/data/data/com.other.app/files/compat"
    device.put(f"{elsewhere}/123/pfx/drive_c/{STEAM_U}/AppData/Roaming/Stolen/x", "SECRET")
    shutil.rmtree(device.dev(COMPAT))
    link(device, COMPAT, elsewhere)
    conf(device)
    rows, text = games(device, "droiddeck")
    assert rows == [] and "Stolen" not in text and "SECRET" not in text


def test_backup_takes_the_chosen_folders_and_skips_caches(dd):
    conf(dd, f"{BF_KEY}|{GOLD_KEY}")
    assert dd.run("now").returncode == 0, dd.log()
    files, links = archive(dd, "droiddeck")
    assert files == {
        f"{BF[1:]}/app_userdata/Bad Football/save.dat": "bf save",
        f"{GOLD[1:]}/0F74F4C4/SGTA400": "gta save",
    }
    assert links == []


def test_steam_cloud_skip(dd):
    ud = f"{STEAM}/userdata/352814189"
    dd.put(f"{ud}/{BAD_FOOTBALL}/remote/save.dat", "cloud")
    acf(dd, 2000, "Other")
    dd.put(f"{dd_c(2000)}/{STEAM_U}/Saved Games/Other/s", "other")
    # A userdata folder without remote/ isn't Steam Cloud.
    dd.put(f"{ud}/2000/config.vdf", "local")
    chosen = f"{BF_KEY}|steam:userdata/352814189/{BAD_FOOTBALL}|compatdata/2000:Saved Games/Other|{GOLD_KEY}"
    conf(dd, chosen, "PC_STEAM_CLOUD=skip\n")
    assert dd.run("now").returncode == 0, dd.log()
    files, _ = archive(dd, "droiddeck")
    assert sorted(files.values()) == ["gta save", "other"]
    log = dd.log()
    assert f" skip droiddeck {BF_KEY} in Steam Cloud" in log
    assert f" skip droiddeck steam:userdata/352814189/{BAD_FOOTBALL} in Steam Cloud" in log


def test_restore_round_trip_with_owner_and_label(dd):
    put_bytes(dd, f"{GOLD}/0F74F4C4/SGTA401", BLOB)
    conf(dd, f"{BF_KEY}|{GOLD_KEY}")
    assert dd.run("now").returncode == 0, dd.log()
    snap = dd.snaps("droiddeck")[0]
    before = {BF: tree(dd, BF), GOLD: tree(dd, GOLD)}
    put_bytes(dd, f"{GOLD}/0F74F4C4/SGTA400", b"edited")
    shutil.rmtree(dd.dev(BF))
    dd.mounts(MOUNTS)
    roaming = f"{dd_c(BAD_FOOTBALL)}/{STEAM_U}/AppData/Roaming"
    dd.labels({roaming: LABEL, f"{GOLD}/0F74F4C4": LABEL})
    r = dd.run("restore", "droiddeck", snap)
    assert r.returncode == 0, dd.log()
    for path, files in before.items():
        assert tree(dd, path) == files
    st = os.stat(dd.dev(roaming))
    c = dd.shim_calls()
    host = dd.dev(f"{BF}/app_userdata/Bad Football/save.dat")
    assert f"chown {st.st_uid}:{st.st_gid} {host}" in c and f"chcon {LABEL} {host}" in c
    assert "am force-stop com.droiddeck.launcher" in c
    assert re.search(rf"restore droiddeck snap={snap} pre=\S+-prerestore warn=none$", dd.log(), re.M)


def test_restore_of_steam_userdata(dd):
    ud = f"{STEAM}/userdata/352814189/{BAD_FOOTBALL}"
    dd.put(f"{ud}/remote/save.dat", "cloud")
    conf(dd, f"steam:userdata/352814189/{BAD_FOOTBALL}")
    assert dd.run("now").returncode == 0, dd.log()
    snap = dd.snaps("droiddeck")[0]
    put_bytes(dd, f"{ud}/remote/save.dat", b"edited")
    assert dd.run("restore", "droiddeck", snap).returncode == 0, dd.log()
    assert get_bytes(dd, f"{ud}/remote/save.dat") == b"cloud"


def test_restore_into_a_prefix_that_is_gone_is_refused(dd):
    conf(dd, BF_KEY)
    assert dd.run("now").returncode == 0, dd.log()
    snap = dd.snaps("droiddeck")[0]
    shutil.rmtree(dd.dev(f"{COMPAT}/{BAD_FOOTBALL}"))
    r = dd.run("restore", "droiddeck", snap)
    assert r.returncode != 0
    assert f"the container of {BF_KEY} is gone (compatdata/{BAD_FOOTBALL})" in dd.status()["state"]


# ---- moving a save between GameNative and DroidDeck ----

def mv_conf(device, gn_games, dd_games):
    device.conf(f'SETTLE=0\nENABLED=gamenative,droiddeck\n'
                f'EMU_gamenative="{GN_PKG}|@wine_saves|-"\nEMU_droiddeck="{DD_PKG}|@wine_saves|-"\n'
                f'GAMES_gamenative="{gn_games}"\nGAMES_droiddeck="{dd_games}"\n')


def mv_records(device, kind):
    text = device.read(os.path.join(device.here, "savescript_move.txt"))
    return [line.split("\t")[1:] for line in text.splitlines() if line.startswith(kind + "\t")]


def test_balatro_moves_from_gamenative_to_droiddeck(device):
    gamenative(device)
    droiddeck(device)
    mv_conf(device, "xuser-STEAM_2379780:AppData/Roaming/Balatro", BF_KEY)
    assert device.run("now").returncode == 0, device.log()
    snap = [s for s in device.snaps("gamenative")][0]
    key = "xuser-STEAM_2379780:AppData/Roaming/Balatro"
    r = device.run("move", "gamenative", snap, key, "droiddeck", "-", "plan")
    assert r.returncode == 0, device.log()
    containers = {c[0]: c for c in mv_records(device, "CONTAINER")}
    assert containers[f"compatdata/{BALATRO}"] == [f"compatdata/{BALATRO}", "0", "steamuser"]
    assert "compatdata/0" not in containers and "compatdata/tools" not in containers
    r = device.run("move", "gamenative", snap, key, "droiddeck", f"compatdata/{BALATRO}")
    assert r.returncode == 0, device.log()
    dst = f"{dd_c(BALATRO)}/{STEAM_U}/AppData/Roaming/Balatro/1/save.jkr"
    assert get_bytes(device, dst) == b"balatro gn"
    assert [s for s in device.snaps("droiddeck") if s.endswith("-premove")]


@pytest.mark.parametrize("container", ["compatdata/0", "compatdata/abc", "compatdata/../x", "steam"])
def test_a_bad_droiddeck_container_is_refused(device, container):
    gamenative(device)
    droiddeck(device)
    mv_conf(device, "xuser-STEAM_2379780:AppData/Roaming/Balatro", "")
    assert device.run("now").returncode == 0, device.log()
    snap = device.snaps("gamenative")[0]
    r = device.run("move", "gamenative", snap, "xuser-STEAM_2379780:AppData/Roaming/Balatro", "droiddeck", container)
    assert r.returncode != 0
    assert mv_records(device, "REFUSE")[0][0] == "bad_args"


def test_droiddeck_steam_userdata_is_never_moved(device):
    droiddeck(device)
    gamenative(device)
    dd_ud = f"{STEAM}/userdata/352814189/{BAD_FOOTBALL}"
    device.put(f"{dd_ud}/remote/save.dat", "cloud")
    key = f"steam:userdata/352814189/{BAD_FOOTBALL}"
    mv_conf(device, "", key)
    assert device.run("now").returncode == 0, device.log()
    snap = device.snaps("droiddeck")[0]
    r = device.run("move", "droiddeck", snap, key, "gamenative", "xuser-STEAM_2379780")
    assert r.returncode != 0
    assert mv_records(device, "REFUSE")[0][0] == "steam_userdata"
    assert not [s for s in device.snaps("gamenative") if s.endswith("-premove")]


def test_example_has_droiddeck_as_new_in_0_1_6(device):
    text = open(os.path.join(device.here, "savescript.conf.example")).read()
    enabled = re.search(r"^ENABLED=(.*)$", text, re.M).group(1).split(",")
    assert "droiddeck" in enabled
    assert f'\nEMU_droiddeck="{DD_PKG}|@wine_saves|-"\n' in text
    assert re.search(r"^# new emulators in 0\.1\.6: droiddeck$", text, re.M)
