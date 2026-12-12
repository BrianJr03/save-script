"""How much work "games all" does on a device shaped like the user's Thor (#82): 81 save
folders over 6 emulators, 35 Wine prefixes. Seconds vary with the machine, so the guard
counts the programs the scan starts (tr, awk, sed, find, ...), through logging shims."""
import os

import pytest

from harness import SHELL, Device

GH_PKG = "gamehub.lite"
GN_PKG = "app.gamenative"
DD_PKG = "com.droiddeck.launcher"
GH = f"/data/data/{GH_PKG}/files/usr/home"
GN_HOME = f"/data/data/{GN_PKG}/files/imagefs_shared/home"
DD_STEAM = f"/data/data/{DD_PKG}/files/linuxfs/root/.local/share/Steam"
ANDROID_DATA = "/data/media/0/Android/data"
DOLPHIN = f"{ANDROID_DATA}/org.dolphinemu.dolphinemu/files"

COUNTED = ("tr", "awk", "sed", "grep", "cat", "head", "tail", "find", "stat", "sort", "od", "cut", "wc",
           "readlink", "cmp", "uniq", "dd", "date", "mkdir", "rm", "mv", "ls")
# Programs started by one "games all" on the fixture (measured 2026-12-11): before #82 mksh
# 1418, dash 1438 (each folder name the Wine scanner looks at was lowercased with tr: 1024
# runs, and each PC game's name took awk, sed, head and tr runs); after #82 mksh 408, dash
# 1349 (dash has no typeset -l, so it still lowercases with tr; the device runs mksh). The
# limits leave room for small changes, not for a per-folder or per-game program again.
EXEC_LIMIT = {"mksh": 520, "dash": 1700}

CONF = f"""SETTLE=0
ENABLED=dolphin,peanuts,bananative,gamehub_lite,gamenative,droiddeck
EMU_dolphin="org.dolphinemu.dolphinemu|@dolphin_saves|@dolphin_states"
EMU_peanuts="dev.nxnative.android.peanuts|@nxnative_saves|-"
EMU_bananative="dev.bananative.android|@nxnative_saves|-"
EMU_gamehub_lite="{GH_PKG}|@wine_saves|-"
EMU_gamenative="{GN_PKG}|@wine_saves|-"
EMU_droiddeck="{DD_PKG}|@wine_saves|-"
"""


def wine_prefix(device, c, user):
    """What Wine puts in every prefix and the scanner has to walk past."""
    for n in ("Microsoft", "Temp", "CEF", "UnrealEngine", "CrashDumps", "GameAnalytics", "nwjs", "dxvk_cache"):
        device.put(f"{c}/users/{user}/AppData/Local/{n}/x.dat", "n")
    for n in ("Microsoft", "EasyAntiCheat"):
        device.put(f"{c}/users/{user}/AppData/Roaming/{n}/x.dat", "n")
    device.put(f"{c}/users/{user}/AppData/LocalLow/Microsoft/x.dat", "n")
    for n in ("Downloads", "Music", "Pictures", "Templates", "Videos"):
        os.makedirs(device.dev(f"{c}/users/{user}/Documents/{n}"), exist_ok=True)
    os.makedirs(device.dev(f"{c}/users/Public/Documents"), exist_ok=True)
    for i in range(5):
        device.put(f"{c}/windows/system32/lib{i}.dll", "dll")


def acf(device, steamapps, appid, name):
    device.put(f"{steamapps}/appmanifest_{appid}.acf",
               f'"AppState"\n{{\n\t"appid"\t\t"{appid}"\n\t"name"\t\t"{name}"\n}}\n')


def thor(device):
    # GameHub Lite: 29 save folders in 23 containers, 6 of them with two games.
    for i in range(23):
        c = f"{GH}/virtual_containers/{9000 + i}/drive_c"
        wine_prefix(device, c, "steamuser")
        device.put(f"{c}/users/steamuser/AppData/Roaming/Game{i}/save.dat", "s")
        if i < 6:
            device.put(f"{c}/users/steamuser/Documents/My Games/Other{i}/save.dat", "s")
    # GameNative: 22 save folders in 9 Steam containers, named from the app's Steam library.
    for i in range(9):
        appid = 1000 + i
        c = f"{GN_HOME}/xuser-STEAM_{appid}/.wine/drive_c"
        wine_prefix(device, c, "xuser")
        acf(device, f"/data/data/{GN_PKG}/Steam/steamapps", appid, f"Steam Game {i}")
        device.put(f"{c}/users/xuser/AppData/Roaming/GSE Saves/{appid}/remote/data.bin", "s")
        device.put(f"{c}/users/xuser/AppData/Roaming/Game{i}/save.dat", "s")
        if i < 4:
            device.put(f"{c}/users/xuser/Saved Games/Extra{i}/save.dat", "s")
    # DroidDeck: 7 save folders in 3 Proton prefixes.
    for i, appid in enumerate((4689340, 3855761928, 3961488162)):
        c = f"{DD_STEAM}/steamapps/compatdata/{appid}/pfx/drive_c"
        wine_prefix(device, c, "steamuser")
        device.put(f"{c}/users/steamuser/AppData/Roaming/Game{i}/save.dat", "s")
        device.put(f"{c}/users/steamuser/AppData/Local/Rockstar Games/GTA {i}/save.dat", "s")
    acf(device, f"{DD_STEAM}/steamapps", 4689340, "Bad Football")
    device.put(f"{DD_STEAM}/steamapps/compatdata/4689340/pfx/drive_c/users/steamuser/Saved Games/X/s", "s")
    # Dolphin: 12 (GameCube saves, Wii titles, shared files, states).
    for i in range(5):
        device.put(f"{DOLPHIN}/GC/USA/Card A/0{i}-GM{i}E-save{i}.gci", "g")
    for i, t in enumerate(("52445345", "524d4345", "534d4e45", "53544b45", "57334645", "574a4545")):
        device.put(f"{DOLPHIN}/Wii/title/0001000{i % 2}/{t}/data/save.bin", "w")
    device.put(f"{DOLPHIN}/StateSaves/SMNE01.s00", "st")
    # Peanuts 7, Banana Native 4.
    for i in range(7):
        device.put(f"{ANDROID_DATA}/dev.nxnative.android.peanuts/files/saves/01001510{i:08X}/save", "p")
    for i in range(4):
        device.put(f"{ANDROID_DATA}/dev.bananative.android/files/saves/0400C3F0{i:08X}/save", "b")


@pytest.fixture(scope="module")
def device(tmp_path_factory):
    d = Device(tmp_path_factory.mktemp("thor"))
    d.conf(CONF)
    thor(d)
    return d


def run_counted(device):
    device.passthrough(*COUNTED)
    open(device.shimlog, "w").close()
    r = device.run("games", "all")
    assert r.returncode == 0, device.log()
    # The log holds raw arguments (tr ranges, folder names), not always UTF-8 (CI is Linux).
    with open(device.shimlog, encoding="utf-8", errors="replace") as f:
        calls = [c.split(" ", 1)[0] for c in f.read().splitlines()]
    return sum(1 for c in calls if c in COUNTED), calls


def test_games_all_on_a_thor_sized_device_starts_few_programs(device):
    n, calls = run_counted(device)
    games = device.read(os.path.join(device.here, "savescript_games.txt")).splitlines()
    units = [g.split("\t") for g in games if g.startswith("GAME\t")]
    per_emu = {}
    for u in units:
        per_emu[u[1]] = per_emu.get(u[1], 0) + 1
    assert per_emu == {"dolphin": 12, "peanuts": 7, "bananative": 4, "gamehub_lite": 29, "gamenative": 22,
                       "droiddeck": 7}, per_emu
    shell = os.path.basename(SHELL)
    limit = EXEC_LIMIT.get(shell, max(EXEC_LIMIT.values()))
    top = sorted(((calls.count(c), c) for c in set(calls) if c in COUNTED), reverse=True)[:6]
    assert n <= limit, f"{n} programs started (limit {limit} for {shell}); most: {top}"


def test_pc_names_come_from_the_steam_table(device):
    device.run("games", "gamenative")
    names = {g.split("\t")[2]: g.split("\t")[7] for g in
             device.read(os.path.join(device.here, "savescript_games.txt")).splitlines() if g.startswith("GAME\t")}
    assert names["xuser-STEAM_1003:AppData/Roaming/GSE Saves/1003"] == "Steam Game 3"
    assert names["xuser-STEAM_1003:AppData/Roaming/Game3"] == "Game3"
    assert names["xuser-STEAM_1003:Saved Games/Extra3"] == "Extra3"
