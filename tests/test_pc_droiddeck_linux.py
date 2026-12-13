"""DroidDeck's native Linux games (#85): no Proton prefix, saves in root's home in its
rootfs (files/linuxfs/root/.local/share/<X>, .config/<X>, .config/unity3d/<company>),
keyed linux:<path in the home>. Antivirus Survivors (3832490) is the one on the user's
Thor (2026-12-11 probe, DroidDeck 0.7.1): .local/share/AntivirusSurvivors, its
appmanifest named "Antivirus Survivors 2003 Professional"."""
import os
import re
import shutil
import subprocess

import pytest

from harness import PACKAGE, SHELL
from test_pc import archive, gamenative, games, link
from test_pc_droiddeck import (BF_KEY, DD_PKG, GOLD_KEY, LABEL, LINUXFS, MOUNTS, STEAM, conf, droiddeck,
                               mv_conf, mv_records)
from test_pc_restore import BLOB, forged, get_bytes, put_bytes, tree, unit_of
from test_transfer import carry, device_at, export, result

HOME = f"{LINUXFS}/root"
SHARE = f"{HOME}/.local/share"
CONFIG = f"{HOME}/.config"
AVS = 3832490
AVS_NAME = "Antivirus Survivors 2003 Professional"

AVS_KEY = "linux:.local/share/AntivirusSurvivors"
AVS_DIR = f"{SHARE}/AntivirusSurvivors"
# One game with folders in both .local/share and .config.
MOON_SHARE_KEY = "linux:.local/share/MoonGame"
MOON_CONF_KEY = "linux:.config/MoonGame"
UNITY_KEY = "linux:.config/unity3d/Pixel Co"
GODOT_KEY = "linux:.local/share/godot"


def acf(device, appid, name, installdir=None):
    device.put(f"{STEAM}/steamapps/appmanifest_{appid}.acf",
               f'"AppState"\n{{\n\t"appid"\t\t"{appid}"\n\t"name"\t\t"{name}"\n'
               f'\t"StateFlags"\t\t"6"\n\t"installdir"\t\t"{installdir or name}"\n'
               f'\t"UserConfig"\n\t{{\n\t\t"name"\t\t"Not this"\n\t}}\n}}\n')


def linux_home(device):
    droiddeck(device)
    acf(device, AVS, AVS_NAME)
    acf(device, 1628350, "Steam Linux Runtime 3.0 (sniper)", "SteamLinuxRuntime_sniper")
    device.put(f"{AVS_DIR}/save/slot1.json", "avs save")
    device.put(f"{AVS_DIR}/settings.cfg", "avs settings")
    os.makedirs(device.dev(f"{AVS_DIR}/shadercache"))
    device.put(f"{AVS_DIR}/shadercache/x.bin", "cache")
    # A Linux game in both places, with an exact appmanifest match.
    acf(device, 4000, "Moon Game", "MoonGame")
    device.put(f"{SHARE}/MoonGame/save.dat", "moon save")
    device.put(f"{CONFIG}/MoonGame/options.ini", "moon options")
    # Unity and Godot.
    device.put(f"{CONFIG}/unity3d/Pixel Co/Star Farm/prefs", "unity save")
    device.put(f"{SHARE}/godot/app_userdata/Little Knight/save.tres", "godot save")
    # What DroidDeck and the desktop keep there: never a game.
    for d in ("applications/x.desktop", "droiddeck-compat/x", "droiddeck-components/x/y",
              "droiddeck-esync/x", "icons/hicolor/x.png", "vulkan/implicit_layer.d/x.json",
              "Trash/files/x", "mesa_shader_cache/x", ".hidden/x"):
        device.put(f"{SHARE}/{d}", "system")
    for d in ("pulse/cookie", "fontconfig/fonts.conf", "dconf/user", "gtk-3.0/settings.ini",
              "procps/toprc", "steamtinkerlaunch/x", "unity3d/loose-file"):
        device.put(f"{CONFIG}/{d}", "system")
    # An empty folder is no game.
    os.makedirs(device.dev(f"{SHARE}/EmptyGame/sub"))
    # Links: a folder that is a link, and one inside a save folder.
    device.put("/data/data/com.other.app/files/secret/x", "SECRET")
    link(device, f"{SHARE}/Linked", "/data/data/com.other.app/files/secret")
    link(device, f"{AVS_DIR}/escape", "/data/data/com.other.app/files/secret")


@pytest.fixture
def lx(device):
    linux_home(device)
    return device


def keys_and_paths(device):
    rows, text = games(device, "droiddeck")
    return {r[2]: r[6] for r in rows}, {r[2]: r[7] for r in rows}, text


def test_lists_linux_save_folders_and_nothing_else(lx):
    conf(lx)
    paths, _, text = keys_and_paths(lx)
    linux = {k: v for k, v in paths.items() if k.startswith("linux:")}
    assert linux == {
        AVS_KEY: AVS_DIR,
        MOON_SHARE_KEY: f"{SHARE}/MoonGame",
        MOON_CONF_KEY: f"{CONFIG}/MoonGame",
        UNITY_KEY: f"{CONFIG}/unity3d/Pixel Co",
        GODOT_KEY: f"{SHARE}/godot",
    }
    # The Windows games are still there.
    assert BF_KEY in paths and GOLD_KEY in paths
    for word in ("Steam:", ".local/share/Steam\t", "applications", "droiddeck-", "icons", "vulkan",
                 "Trash", "mesa", ".hidden", "pulse", "fontconfig", "dconf", "gtk-3.0", "procps",
                 "steamtinkerlaunch", "loose-file", "EmptyGame", "Linked", "SECRET"):
        assert word not in text, word


def test_names_come_from_steam_or_the_engine(lx):
    conf(lx)
    _, names, _ = keys_and_paths(lx)
    # Folder name AntivirusSurvivors starts the appmanifest's name (and installdir).
    assert names[AVS_KEY] == AVS_NAME
    assert names[MOON_SHARE_KEY] == "Moon Game"
    assert names[MOON_CONF_KEY] == "Moon Game"
    assert names[UNITY_KEY] == "Star Farm"
    assert names[GODOT_KEY] == "Little Knight"


def test_a_game_whose_name_starts_with_steam_is_listed(lx):
    lx.put(f"{SHARE}/SteamWorld Dig/save0", "dig")
    lx.put(f"{SHARE}/steam-runtime/x", "runtime")
    conf(lx)
    paths, _, text = keys_and_paths(lx)
    assert paths["linux:.local/share/SteamWorld Dig"] == f"{SHARE}/SteamWorld Dig"
    assert "steam-runtime" not in text


def test_an_unknown_or_ambiguous_folder_keeps_its_own_name(lx):
    acf(lx, 5000, "Antivirus Survivors Classic")
    lx.put(f"{SHARE}/Unlisted Game/s", "x")
    conf(lx)
    _, names, _ = keys_and_paths(lx)
    assert names[AVS_KEY] == "AntivirusSurvivors"
    assert names["linux:.local/share/Unlisted Game"] == "Unlisted Game"


def test_backup_takes_the_chosen_linux_folders_without_caches_or_links(lx):
    conf(lx, f"{AVS_KEY}|{MOON_CONF_KEY}")
    assert lx.run("now").returncode == 0, lx.log()
    files, links = archive(lx, "droiddeck")
    assert files == {
        f"{AVS_DIR[1:]}/save/slot1.json": "avs save",
        f"{AVS_DIR[1:]}/settings.cfg": "avs settings",
        f"{CONFIG[1:]}/MoonGame/options.ini": "moon options",
    }
    assert links == []
    assert f"games={AVS_KEY}|{MOON_CONF_KEY}" in lx.read(lx.dev(
        f"/data/media/0/SaveBackups/droiddeck/{lx.snaps('droiddeck')[0]}.meta"))


def test_restore_round_trip_with_owner_and_label(lx):
    put_bytes(lx, f"{AVS_DIR}/save/slot2.bin", BLOB)
    conf(lx, f"{AVS_KEY}|{MOON_SHARE_KEY}|{MOON_CONF_KEY}|{BF_KEY}")
    assert lx.run("now").returncode == 0, lx.log()
    snap = lx.snaps("droiddeck")[0]
    before = {p: tree(lx, p) for p in (AVS_DIR, f"{SHARE}/MoonGame", f"{CONFIG}/MoonGame")}
    put_bytes(lx, f"{AVS_DIR}/save/slot1.json", b"edited")
    shutil.rmtree(lx.dev(f"{CONFIG}/MoonGame"))
    lx.mounts(MOUNTS)
    lx.labels({CONFIG: LABEL, f"{AVS_DIR}/save": LABEL})
    r = lx.run("restore", "droiddeck", snap)
    assert r.returncode == 0, lx.log()
    for path, files in before.items():
        assert tree(lx, path) == files, path
    st = os.stat(lx.dev(CONFIG))
    c = lx.shim_calls()
    host = lx.dev(f"{CONFIG}/MoonGame/options.ini")
    assert f"chown {st.st_uid}:{st.st_gid} {host}" in c and f"chcon {LABEL} {host}" in c
    replaced = lx.dev(f"{AVS_DIR}/save/slot1.json")
    assert f"chcon {LABEL} {replaced}" in c
    assert "am force-stop com.droiddeck.launcher" in c
    assert re.search(rf"restore droiddeck snap={snap} pre=\S+-prerestore warn=none$", lx.log(), re.M)


def test_restore_makes_a_linux_save_folder_that_is_gone(lx):
    conf(lx, AVS_KEY)
    assert lx.run("now").returncode == 0, lx.log()
    snap = lx.snaps("droiddeck")[0]
    shutil.rmtree(lx.dev(AVS_DIR))
    assert lx.run("restore", "droiddeck", snap).returncode == 0, lx.log()
    assert lx.read(lx.dev(f"{AVS_DIR}/save/slot1.json")) == "avs save"


def test_restore_without_the_linux_home_is_refused(lx):
    conf(lx, AVS_KEY)
    assert lx.run("now").returncode == 0, lx.log()
    snap = lx.snaps("droiddeck")[0]
    shutil.rmtree(lx.dev(HOME))
    r = lx.run("restore", "droiddeck", snap)
    assert r.returncode != 0
    assert f"the container of {AVS_KEY} is gone (linux)" in lx.status()["state"]


@pytest.mark.parametrize("path", [
    f"{SHARE}/droiddeck-compat/x",
    f"{SHARE}/Steam/config/config.vdf",
    f"{SHARE}/icons/x.png",
    f"{CONFIG}/pulse/cookie",
    f"{CONFIG}/unity3d/loose-file",
    f"{SHARE}/.hidden/x",
    f"{SHARE}/loose-file",
    f"{HOME}/.bashrc",
    f"{HOME}/ROMs/game/x",
])
def test_a_file_outside_the_linux_save_folders_is_an_unsafe_snapshot(lx, path):
    conf(lx, AVS_KEY)
    forged(lx, "droiddeck", "2026-12-13_120000", path)
    r = lx.run("restore", "droiddeck", "2026-12-13_120000")
    assert r.returncode == 1
    assert "restore failed: unsafe snapshot, nothing changed (files in no save folder" in lx.status()["state"]
    assert "am force-stop com.droiddeck.launcher" not in lx.shim_calls()


def test_a_linux_game_is_never_moved(device):
    linux_home(device)
    gamenative(device)
    mv_conf(device, "", AVS_KEY)
    assert device.run("now").returncode == 0, device.log()
    snap = device.snaps("droiddeck")[0]
    r = device.run("move", "droiddeck", snap, AVS_KEY, "droiddeck", "compatdata/2379780")
    assert r.returncode != 0
    assert mv_records(device, "REFUSE")[0][0] == "linux_game"
    assert not [s for s in device.snaps("droiddeck") if s.endswith("-premove")]


def test_linux_is_no_move_target(device):
    linux_home(device)
    gamenative(device)
    mv_conf(device, "xuser-STEAM_2379780:AppData/Roaming/Balatro", "")
    assert device.run("now").returncode == 0, device.log()
    snap = device.snaps("gamenative")[0]
    r = device.run("move", "gamenative", snap, "xuser-STEAM_2379780:AppData/Roaming/Balatro", "droiddeck", "linux")
    assert r.returncode != 0
    assert mv_records(device, "REFUSE")[0][0] == "bad_args"
    r = device.run("move", "gamenative", snap, "xuser-STEAM_2379780:AppData/Roaming/Balatro", "droiddeck", "-", "plan")
    assert r.returncode == 0, device.log()
    assert "linux" not in {c[0] for c in mv_records(device, "CONTAINER")}


def test_export_import_and_restore_on_another_device(tmp_path):
    cfg = (f'SETTLE=0\nENABLED=droiddeck\nEMU_droiddeck="{DD_PKG}|@wine_saves|-"\n'
           f'GAMES_droiddeck="{AVS_KEY}"\n')
    a = device_at(tmp_path, "a", cfg)
    linux_home(a)
    assert a.run("now").returncode == 0, a.log()
    b = device_at(tmp_path, "b", cfg)
    os.makedirs(b.dev(SHARE))
    b.version(DD_PKG, "0.7.1")
    sid, path = export(a, "droiddeck")
    r = b.run("import", carry(path, b))
    assert r.returncode == 0, (b.log(), result(b))
    r = b.run("restore", "droiddeck", f"{sid}-imported")
    assert r.returncode == 0, b.log()
    assert get_bytes(b, f"{AVS_DIR}/save/slot1.json") == b"avs save"


@pytest.mark.parametrize("path,unit", [
    (f"{AVS_DIR}/save/a", AVS_DIR),
    (f"{CONFIG}/MoonGame/o.ini", f"{CONFIG}/MoonGame"),
    (f"{CONFIG}/unity3d/Pixel Co/Star Farm/prefs", f"{CONFIG}/unity3d/Pixel Co"),
    (f"{CONFIG}/unity3d/Pixel Co/p", f"{CONFIG}/unity3d/Pixel Co"),
    (f"{SHARE}/AntivirusSurvivors", None),
    (f"{SHARE}/a/../Steam/x", None),
    (f"{SHARE}/a//b", None),
    (f"{SHARE}/a/./b", None),
    (f"{SHARE}/steam-runtime/x", None),
])
def test_the_save_folder_of_a_path(device, path, unit):
    """sbr_wine_unit_of works from paths alone, so a restore can make a folder that is gone."""
    got = unit_of(device, DD_PKG, path)
    assert got == (None if unit is None else [HOME, unit])


def test_keys_of_linux_folders(device):
    script = ('. "$1"; for p in "$3/.local/share/AntivirusSurvivors" "$3/.config/unity3d/Pixel Co" '
              '"$3/.config/MoonGame" "$3/.local/share/a/b" "$3/.config/a/b" "$3/.config/unity3d/a/b"; do '
              'sbr_wine_key "$2" "$p" || echo -; done')
    r = subprocess.run([SHELL, "-c", script, "sh", os.path.join(PACKAGE, "savescript_resolve.sh"), DD_PKG, HOME],
                       capture_output=True, text=True, env=device.env())
    assert r.stdout.splitlines() == [AVS_KEY, UNITY_KEY, MOON_CONF_KEY, "-", "-", "-"], r.stderr
