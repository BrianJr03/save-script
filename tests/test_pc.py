"""PC games in GameHub Lite and GameNative (#68): saves inside each app's Wine prefixes,
one unit per save folder, keyed <container>:<path in drive_c>. The trees below mirror the
ones on the user's Thor (probe of 2026-12-10)."""
import os
import re
import tarfile

import pytest

DEST = "/data/media/0/SaveBackups"
GH_PKG = "gamehub.lite"
GN_PKG = "app.gamenative"
GH = f"/data/data/{GH_PKG}/files/usr/home"
GN = f"/data/data/{GN_PKG}/files"
GN_HOME = f"{GN}/imagefs_shared/home"
STEAM_U = "users/steamuser"
XUSER = "users/xuser"
MB = 1024 * 1024


NOT_SAVES = (
    "AppData/Roaming/EasyAntiCheat",
    "AppData/LocalLow/UnrealEngine",
    "AppData/Local/UnrealEngine",
    "AppData/Roaming/wine_gecko",
    "AppData/Local/wine_mono",
    "AppData/Local/GameAnalytics",
    "AppData/Local/nwjs",
    "AppData/Local/User Data",
)


def gh_c(container):
    return f"{GH}/{container}/drive_c"


def gn_c(home):
    return f"{GN_HOME}/{home}/.wine/drive_c"


def conf(device, emu, pkg, games="", extra=""):
    device.conf(f'SETTLE=0\nENABLED={emu}\nEMU_{emu}="{pkg}|@wine_saves|-"\nGAMES_{emu}="{games}"\n{extra}')


def link(device, path, target):
    """A link at device path 'path' to device path 'target' (inside the fake device)."""
    host = device.dev(path)
    os.makedirs(os.path.dirname(host), exist_ok=True)
    os.symlink(device.dev(target) if target.startswith("/") else target, host)


def secrets(device):
    """Files a followed link would reach: they must never be listed or backed up."""
    device.put("/data/system/secret.db", "SECRET")
    device.put("/data/data/com.other.app/files/token", "SECRET")


def gamehub(device):
    secrets(device)
    c0 = gh_c("containers/0")
    device.put(f"{c0}/{STEAM_U}/AppData/Roaming/Microsoft/Crypto/key", "ms")
    device.put(f"{c0}/{STEAM_U}/AppData/Local/Microsoft/Windows/x", "ms")
    device.put(f"{c0}/{STEAM_U}/AppData/Local/Temp/tmp1", "temp")
    os.makedirs(device.dev(f"{c0}/{STEAM_U}/Documents/Music"))
    device.put(f"{c0}/{STEAM_U}/Documents/Downloads/setup.exe", "dl")
    device.put(f"{c0}/{STEAM_U}/Saved Games/Hollow Knight/user1.dat", "hk save")
    device.put(f"{c0}/users/Public/Documents/Shared Game/save.dat", "public save")
    device.put(f"{c0}/windows/system32/kernel32.dll", "dll")
    link(device, f"{GH}/containers/0/dosdevices/z:", "/")
    # Balatro in a virtual container, plus what Wine and Steam leave next to it.
    v = gh_c("virtual_containers/7281")
    device.put(f"{v}/{STEAM_U}/AppData/Roaming/Balatro/1/save.jkr", "balatro gh")
    device.put(f"{v}/{STEAM_U}/AppData/Roaming/Balatro/settings.jkr", "settings")
    device.put(f"{v}/{STEAM_U}/AppData/Local/Steam/htmlcache/x", "steam")
    device.put(f"{v}/{STEAM_U}/AppData/Local/dd_vcredistMSI22B4.txt", "log")
    device.put(f"{v}/{STEAM_U}/AppData/Local/CEF/User Data/x", "cef")
    device.put(f"{v}/{STEAM_U}/AppData/LocalLow/Microsoft/CryptnetUrlCache/x", "ms")
    link(device, f"{v}/{STEAM_U}/AppData/Roaming/Balatro/escape", "/")
    link(device, f"{v}/{STEAM_U}/AppData/Roaming/Escape", "/data/system")
    link(device, f"{GH}/virtual_containers/7281/dosdevices/z:", "/")
    # Rockstar Games holds one folder per game next to its launcher's and Social Club's
    # (crash logs and caches, #72). GTA IV's is big and has a cache of its own.
    r = gh_c("virtual_containers/2551")
    device.put(f"{r}/{STEAM_U}/Documents/Rockstar Games/GTA V/Profiles/ABC/SGTA50000", "gta save")
    device.put(f"{r}/{STEAM_U}/Documents/Rockstar Games/Social Club/Profiles/x.dat", "social")
    device.put(f"{r}/{STEAM_U}/Documents/Rockstar Games/Launcher/launcher.log", "log")
    device.put(f"{r}/{STEAM_U}/AppData/Local/Rockstar Games/launcher.log", "loose")
    device.put(f"{r}/{STEAM_U}/AppData/Local/Rockstar Games/Launcher/settings.dat", "launcher")
    device.put(f"{r}/{STEAM_U}/AppData/Local/Rockstar Games/Launcher/GPUCache/data_1", "c" * 2 * MB)
    device.put(f"{r}/{STEAM_U}/AppData/Local/Rockstar Games/Launcher/CrashDumps/d.dmp", "dump")
    device.put(f"{r}/{STEAM_U}/AppData/Local/Rockstar Games/Social Club/big.bin", "b" * 2 * MB)
    device.put(f"{r}/{STEAM_U}/AppData/Local/Rockstar Games/GTA IV/Settings/SETTINGS.CFG", "gta4 settings")
    device.put(f"{r}/{STEAM_U}/AppData/Local/Rockstar Games/GTA IV/big.bin", "g" * 2 * MB)
    device.put(f"{r}/{STEAM_U}/AppData/Local/Rockstar Games/GTA IV/ShaderCache/s.bin", "shader")
    # Not game saves (#72): anti-cheat, engine and Wine downloads, telemetry, browser data.
    e = gh_c("virtual_containers/120813")
    for rel in NOT_SAVES:
        device.put(f"{e}/{STEAM_U}/{rel}/x.bin", "not a save")
    # Real saves whose names are part of a left-out name ("my games", "user data").
    device.put(f"{e}/{STEAM_U}/Documents/Games/save.sav", "games")
    device.put(f"{e}/{STEAM_U}/AppData/LocalLow/Data/save.sav", "data")
    # "My games" in any case.
    n = gh_c("virtual_containers/10521")
    device.put(f"{n}/{STEAM_U}/Documents/My Games/NieR_Automata/SlotData_0.dat", "nier")
    device.put(f"{n}/{STEAM_U}/AppData/Roaming/PlatinumGames/x.ini", "pg")
    m = gh_c("virtual_containers/95662")
    device.put(f"{m}/{STEAM_U}/Documents/My games/Saints Row/save.sav", "saints")
    # A Documents folder that is a link (Wine can link it to a home folder).
    os.makedirs(device.dev(f"{gh_c('containers/1')}/{STEAM_U}"))
    link(device, f"{gh_c('containers/1')}/{STEAM_U}/Documents", "/data/system")
    # Not prefixes: a component template and a link to one.
    device.put(f"{GH}/components/Gta5_Setting/drive_c/{STEAM_U}/Documents/Rockstar Games/x", "template")
    link(device, f"{GH}/virtual_containers/linked", f"{GH}/components/Gta5_Setting")
    device.version(GH_PKG, "5.1.4")


def gamenative(device):
    secrets(device)
    b = gn_c("xuser-STEAM_2379780")
    device.put(f"{b}/{XUSER}/AppData/Roaming/Balatro/1/save.jkr", "balatro gn")
    device.put(f"{b}/{XUSER}/AppData/Roaming/GSE Saves/2379780/remote/data.bin", "gse")
    device.put(f"{b}/{XUSER}/AppData/Roaming/GSE Saves/settings/user.ini", "gse settings")
    device.put(f"{b}/{XUSER}/AppData/Roaming/Microsoft/x", "ms")
    steam = f"{b}/Program Files (x86)/Steam"
    device.put(f"{steam}/userdata/352814189/2379780/remote/save.jkr", "cloud")
    device.put(f"{steam}/userdata/352814189/7/remote/sharedconfig.vdf", "client")
    device.put(f"{steam}/userdata/352814189/settings/x", "settings")
    device.put(f"{steam}/steam_settings/configs.user.ini", "goldberg")
    link(device, f"{GN_HOME}/xuser-STEAM_2379780/.wine/dosdevices/z:", "/")
    w = gn_c("xuser-CUSTOM_GAME_532440121")
    device.put(f"{w}/{XUSER}/Documents/My Games/Watch_Dogs 2/save.dat", "wd2")
    device.put(f"{w}/{XUSER}/Documents/CPY_SAVES/1/save", "cpy")
    device.put(f"{w}/{XUSER}/AppData/Roaming/Goldberg SocialClub Emu Saves/GTA5/x.sav", "gb")
    # A Linux file name Windows can't have: its key would have a "|".
    device.put(f"{gn_c('xuser-CUSTOM_GAME_1')}/{XUSER}/AppData/Roaming/Bad|Name/x", "bad")
    # imagefs/home is a link to imagefs_shared/home; proton's base prefix is a template.
    link(device, f"{GN}/imagefs/home", f"{GN_HOME}")
    device.put(f"{GN}/imagefs_shared/proton/proton-10.0-arm64ec/base_prefix/.wine/drive_c/{XUSER}/AppData/Roaming/Tpl/x", "t")
    device.put(f"{GN}/imagefs_shared/components/container_pattern_common/home/xuser/.wine/drive_c/{XUSER}/AppData/Roaming/Tpl/x", "t")
    device.version(GN_PKG, "1.4.0")


def games(device, emu):
    r = device.run("games", emu)
    assert r.returncode == 0, r.stdout + r.stderr + device.log()
    text = open(os.path.join(device.here, "savescript_games.txt")).read()
    return [line.split("\t") for line in text.splitlines() if line.startswith("GAME\t")], text


def archive(device, emu):
    snaps = device.snaps(emu)
    assert snaps, device.log()
    with tarfile.open(device.dev(f"{DEST}/{emu}/{snaps[-1]}.tar.gz")) as t:
        members = t.getmembers()
        files = {m.name: t.extractfile(m).read().decode() for m in members if m.isfile()}
        return files, [m.name for m in members if m.issym() or m.islnk()]


GH_KEYS = {
    "containers/0:Saved Games/Hollow Knight": f"{gh_c('containers/0')}/{STEAM_U}/Saved Games/Hollow Knight",
    "containers/0:users/Public/Documents/Shared Game": f"{gh_c('containers/0')}/users/Public/Documents/Shared Game",
    "virtual_containers/10521:AppData/Roaming/PlatinumGames": f"{gh_c('virtual_containers/10521')}/{STEAM_U}/AppData/Roaming/PlatinumGames",
    "virtual_containers/10521:Documents/My Games/NieR_Automata": f"{gh_c('virtual_containers/10521')}/{STEAM_U}/Documents/My Games/NieR_Automata",
    "virtual_containers/120813:AppData/LocalLow/Data": f"{gh_c('virtual_containers/120813')}/{STEAM_U}/AppData/LocalLow/Data",
    "virtual_containers/120813:Documents/Games": f"{gh_c('virtual_containers/120813')}/{STEAM_U}/Documents/Games",
    "virtual_containers/2551:AppData/Local/Rockstar Games/GTA IV": f"{gh_c('virtual_containers/2551')}/{STEAM_U}/AppData/Local/Rockstar Games/GTA IV",
    "virtual_containers/2551:Documents/Rockstar Games/GTA V": f"{gh_c('virtual_containers/2551')}/{STEAM_U}/Documents/Rockstar Games/GTA V",
    "virtual_containers/7281:AppData/Roaming/Balatro": f"{gh_c('virtual_containers/7281')}/{STEAM_U}/AppData/Roaming/Balatro",
    "virtual_containers/95662:Documents/My games/Saints Row": f"{gh_c('virtual_containers/95662')}/{STEAM_U}/Documents/My games/Saints Row",
}


def test_gamehub_lists_one_pc_unit_per_save_folder(device):
    gamehub(device)
    conf(device, "gamehub_lite", GH_PKG)
    rows, text = games(device, "gamehub_lite")
    assert "EMU\tgamehub_lite\tscanned" in text
    assert {r[2]: r[6] for r in rows} == GH_KEYS
    assert all(len(r) == 8 and r[1] == "gamehub_lite" and r[3] == "pc" for r in rows), rows
    names = {r[2]: r[7] for r in rows}
    assert names["virtual_containers/7281:AppData/Roaming/Balatro"] == "Balatro"
    assert names["virtual_containers/10521:Documents/My Games/NieR_Automata"] == "NieR_Automata"
    # Balatro's size counts its files but never what its link points at.
    bal = next(r for r in rows if r[2].endswith("Balatro"))
    assert int(bal[4]) == len("balatro gh") + len("settings")
    # GTA IV counts its own files, not its shader cache.
    rs = next(r for r in rows if r[2] == "virtual_containers/2551:AppData/Local/Rockstar Games/GTA IV")
    assert int(rs[4]) == len("gta4 settings") + 2 * MB
    assert names["virtual_containers/2551:AppData/Local/Rockstar Games/GTA IV"] == "GTA IV"
    for word in ("Microsoft", "Temp", "Steam/", "CEF", "dd_vcredist", "Downloads", "Music", "components",
                 "Gta5_Setting", "linked", "SECRET", "system32", "dosdevices", "Escape", "Launcher", "Social Club",
                 "launcher.log", "EasyAntiCheat", "UnrealEngine", "wine_gecko", "wine_mono", "GameAnalytics",
                 "nwjs", "User Data"):
        assert word not in text, word


def test_gamenative_lists_steam_and_custom_games(device):
    gamenative(device)
    conf(device, "gamenative", GN_PKG)
    rows, text = games(device, "gamenative")
    b = gn_c("xuser-STEAM_2379780")
    w = gn_c("xuser-CUSTOM_GAME_532440121")
    assert {r[2]: r[6] for r in rows} == {
        "xuser-STEAM_2379780:AppData/Roaming/Balatro": f"{b}/{XUSER}/AppData/Roaming/Balatro",
        "xuser-STEAM_2379780:AppData/Roaming/GSE Saves/2379780": f"{b}/{XUSER}/AppData/Roaming/GSE Saves/2379780",
        "xuser-STEAM_2379780:Program Files (x86)/Steam/userdata/352814189/2379780":
            f"{b}/Program Files (x86)/Steam/userdata/352814189/2379780",
        "xuser-CUSTOM_GAME_532440121:AppData/Roaming/Goldberg SocialClub Emu Saves/GTA5":
            f"{w}/{XUSER}/AppData/Roaming/Goldberg SocialClub Emu Saves/GTA5",
        "xuser-CUSTOM_GAME_532440121:Documents/CPY_SAVES": f"{w}/{XUSER}/Documents/CPY_SAVES",
        "xuser-CUSTOM_GAME_532440121:Documents/My Games/Watch_Dogs 2": f"{w}/{XUSER}/Documents/My Games/Watch_Dogs 2",
    }
    # Never through the imagefs/home link, never the templates, never Steam's own folders.
    for word in ("imagefs/", "proton", "container_pattern", "Tpl", "steam_settings", "/7/", "settings/x",
                 "Microsoft", "SECRET"):
        assert word not in text, word


def test_a_key_with_a_bar_is_skipped_and_logged(device):
    gamenative(device)
    conf(device, "gamenative", GN_PKG)
    rows, text = games(device, "gamenative")
    assert "Bad|Name" not in text
    assert re.search(r"games gamenative: skipped a unit .*xuser-CUSTOM_GAME_1:AppData/Roaming/Bad\|Name", device.log())


def test_the_same_game_in_two_containers_gets_two_keys_ending_the_same(device):
    gamehub(device)
    c3 = gh_c("containers/3")
    device.put(f"{c3}/{STEAM_U}/AppData/Roaming/Balatro/1/save.jkr", "balatro other")
    conf(device, "gamehub_lite", GH_PKG)
    rows, _ = games(device, "gamehub_lite")
    keys = [r[2] for r in rows if r[2].endswith(":AppData/Roaming/Balatro")]
    assert sorted(keys) == ["containers/3:AppData/Roaming/Balatro", "virtual_containers/7281:AppData/Roaming/Balatro"]
    # Backing up one leaves the other out.
    conf(device, "gamehub_lite", GH_PKG, "containers/3:AppData/Roaming/Balatro")
    assert device.run("now").returncode == 0, device.log()
    files, _ = archive(device, "gamehub_lite")
    assert files == {f"{c3[1:]}/{STEAM_U}/AppData/Roaming/Balatro/1/save.jkr": "balatro other"}


def test_backup_takes_only_the_chosen_save_folders_and_no_links(device):
    gamehub(device)
    conf(device, "gamehub_lite", GH_PKG, "virtual_containers/7281:AppData/Roaming/Balatro|"
                                         "virtual_containers/2551:Documents/Rockstar Games/GTA V|"
                                         "containers/0:users/Public/Documents/Shared Game")
    assert device.run("now").returncode == 0, device.log()
    files, links = archive(device, "gamehub_lite")
    v = gh_c("virtual_containers/7281")[1:]
    assert files == {
        f"{v}/{STEAM_U}/AppData/Roaming/Balatro/1/save.jkr": "balatro gh",
        f"{v}/{STEAM_U}/AppData/Roaming/Balatro/settings.jkr": "settings",
        f"{gh_c('virtual_containers/2551')[1:]}/{STEAM_U}/Documents/Rockstar Games/GTA V/Profiles/ABC/SGTA50000": "gta save",
        f"{gh_c('containers/0')[1:]}/users/Public/Documents/Shared Game/save.dat": "public save",
    }
    assert links == []
    meta, manifest = device.meta("gamehub_lite", device.snaps("gamehub_lite")[0])
    assert meta["games"] == ("virtual_containers/7281:AppData/Roaming/Balatro|"
                             "virtual_containers/2551:Documents/Rockstar Games/GTA V|"
                             "containers/0:users/Public/Documents/Shared Game")
    assert not [m for m in manifest if "SECRET" in "\t".join(m) or "escape" in m[-1]]


def test_caches_inside_a_save_folder_are_left_out(device):
    gamehub(device)
    conf(device, "gamehub_lite", GH_PKG, "virtual_containers/2551:AppData/Local/Rockstar Games/GTA IV", "PC_MAX_MB=10\n")
    assert device.run("now").returncode == 0, device.log()
    files, _ = archive(device, "gamehub_lite")
    base = f"{gh_c('virtual_containers/2551')[1:]}/{STEAM_U}/AppData/Local/Rockstar Games/GTA IV"
    assert sorted(files) == [f"{base}/Settings/SETTINGS.CFG", f"{base}/big.bin"]


def test_a_unit_over_the_cap_is_listed_but_not_backed_up(device):
    gamehub(device)
    big = "virtual_containers/2551:AppData/Local/Rockstar Games/GTA IV"
    small = "virtual_containers/7281:AppData/Roaming/Balatro"
    conf(device, "gamehub_lite", GH_PKG, f"{big}|{small}", "PC_MAX_MB=1\n")
    rows, _ = games(device, "gamehub_lite")
    assert big in [r[2] for r in rows]
    assert device.run("now").returncode == 0, device.log()
    files, _ = archive(device, "gamehub_lite")
    assert files and all("Balatro" in f for f in files), files
    assert re.search(rf" skip gamehub_lite {re.escape(big)} over PC_MAX_MB=1 \(2\.0 MB\)$", device.log(), re.M)
    assert device.meta("gamehub_lite", device.snaps("gamehub_lite")[0])[0]["games"] == small
    # Never logged as a new game.
    device.put(f"{gh_c('virtual_containers/7281')}/{STEAM_U}/AppData/Roaming/Balatro/1/save.jkr", "played")
    device.run("now")
    assert f"new gamehub_lite {big}" not in device.log()


def test_only_the_over_cap_unit_chosen_skips_the_emulator(device):
    gamehub(device)
    big = "virtual_containers/2551:AppData/Local/Rockstar Games/GTA IV"
    conf(device, "gamehub_lite", GH_PKG, big, "PC_MAX_MB=1\n")
    assert device.run("now").returncode == 0, device.log()
    assert device.snaps("gamehub_lite") == []
    assert device.log_lines()[-1].endswith("skip gamehub_lite no chosen game to back up")


def test_no_cap_with_zero(device):
    gamehub(device)
    big = "virtual_containers/2551:AppData/Local/Rockstar Games/GTA IV"
    conf(device, "gamehub_lite", GH_PKG, big, "PC_MAX_MB=0\n")
    assert device.run("now").returncode == 0, device.log()
    files, _ = archive(device, "gamehub_lite")
    assert any(f.endswith("big.bin") for f in files)


ALL_GN = ("xuser-STEAM_2379780:AppData/Roaming/Balatro|"
          "xuser-STEAM_2379780:Program Files (x86)/Steam/userdata/352814189/2379780|"
          "xuser-CUSTOM_GAME_532440121:Documents/My Games/Watch_Dogs 2")


def test_steam_cloud_skip_leaves_out_games_steam_keeps(device):
    gamenative(device)
    conf(device, "gamenative", GN_PKG, ALL_GN, "PC_STEAM_CLOUD=skip\n")
    assert device.run("now").returncode == 0, device.log()
    files, _ = archive(device, "gamenative")
    assert list(files.values()) == ["wd2"], files
    log = device.log()
    assert " skip gamenative xuser-STEAM_2379780:AppData/Roaming/Balatro in Steam Cloud" in log
    assert " skip gamenative xuser-STEAM_2379780:Program Files (x86)/Steam/userdata/352814189/2379780 in Steam Cloud" in log


def test_steam_cloud_backup_is_the_default(device):
    gamenative(device)
    conf(device, "gamenative", GN_PKG, ALL_GN)
    assert device.run("now").returncode == 0, device.log()
    files, _ = archive(device, "gamenative")
    assert sorted(files.values()) == ["balatro gn", "cloud", "wd2"]
    assert "Steam Cloud" not in device.log()


def test_a_steam_game_without_userdata_is_backed_up_with_skip(device):
    gamenative(device)
    b = gn_c("xuser-STEAM_49520")
    device.put(f"{b}/{XUSER}/Documents/My games/Borderlands 2/save.sav", "bl2")
    conf(device, "gamenative", GN_PKG, "xuser-STEAM_49520:Documents/My games/Borderlands 2", "PC_STEAM_CLOUD=skip\n")
    assert device.run("now").returncode == 0, device.log()
    files, _ = archive(device, "gamenative")
    assert list(files.values()) == ["bl2"]


def test_resolver_never_goes_through_a_link(device):
    gamehub(device)
    gamenative(device)
    conf(device, "gamehub_lite", GH_PKG)
    assert device.run("report").returncode == 0
    report = device.report()
    assert "path not allowed" not in report
    for word in ("/imagefs/home", "linked", "/data/system", "com.other.app", "Escape"):
        assert word not in report, word


def test_not_installed(device):
    conf(device, "gamenative", GN_PKG, "x:y")
    device.uninstalled(GN_PKG)
    device.run("now")
    assert device.log_lines()[-1].endswith("missing gamenative not installed")


def test_example_has_both_apps_and_the_pc_settings(device):
    text = open(os.path.join(device.here, "savescript.conf.example")).read()
    enabled = re.search(r"^ENABLED=(.*)$", text, re.M).group(1).split(",")
    assert "gamehub_lite" in enabled and "gamenative" in enabled
    assert f'\nEMU_gamehub_lite="{GH_PKG}|@wine_saves|-"\n' in text
    assert f'\nEMU_gamenative="{GN_PKG}|@wine_saves|-"\n' in text
    # ThorSM shows its PC settings when these lines are there, uncommented.
    assert re.search(r"^PC_MAX_MB=50$", text, re.M)
    assert re.search(r"^PC_STEAM_CLOUD=backup$", text, re.M)
    assert re.search(r"^# new emulators in [^:]*: gamehub_lite gamenative$", text, re.M)


@pytest.mark.parametrize("value,want", [("", "50"), ("abc", "50"), ("20", "20"), ("0", "0")])
def test_report_shows_the_pc_settings(device, value, want):
    device.conf(f"PC_MAX_MB={value}\nPC_STEAM_CLOUD=maybe\n")
    device.run("report")
    assert f"PC_MAX_MB={want} PC_STEAM_CLOUD=backup" in device.report()


def test_a_choice_made_before_the_rockstar_split_backs_up_its_games(device):
    """GAMES_ saved with the whole Rockstar Games folder (before #72) still backs up the
    game folders in it, and never the launcher's or Social Club's."""
    gamehub(device)
    conf(device, "gamehub_lite", GH_PKG, "virtual_containers/2551:AppData/Local/Rockstar Games|"
                                         "virtual_containers/2551:Documents/Rockstar Games")
    assert device.run("now").returncode == 0, device.log()
    files, _ = archive(device, "gamehub_lite")
    r = f"{gh_c('virtual_containers/2551')[1:]}/{STEAM_U}"
    assert sorted(files) == [
        f"{r}/AppData/Local/Rockstar Games/GTA IV/Settings/SETTINGS.CFG",
        f"{r}/AppData/Local/Rockstar Games/GTA IV/big.bin",
        f"{r}/Documents/Rockstar Games/GTA V/Profiles/ABC/SGTA50000",
    ]
    assert device.meta("gamehub_lite", device.snaps("gamehub_lite")[0])[0]["games"] == (
        "virtual_containers/2551:AppData/Local/Rockstar Games/GTA IV|"
        "virtual_containers/2551:Documents/Rockstar Games/GTA V")
    assert " new gamehub_lite " not in device.log()


def test_a_missing_chosen_key_is_not_widened_for_other_kinds(device):
    """Only PC keys stand for the folders under them: a RetroArch core folder chosen by
    mistake doesn't pick every game in it."""
    saves = "/data/media/0/RetroArch/saves"
    device.conf(f'SETTLE=0\nENABLED=retroarch\nEMU_retroarch="com.retroarch|{saves}|-"\nGAMES_retroarch="mGBA"\n')
    device.put(f"{saves}/mGBA/Metroid.srm", "m")
    device.run("now")
    assert device.snaps("retroarch") == []
    assert device.log_lines()[-1].endswith("skip retroarch no chosen game found")
