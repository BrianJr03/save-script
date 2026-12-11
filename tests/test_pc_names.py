"""Names for PC games (#76): Steam names for units named by an app id (acf, Goldberg's
configs.app.ini, the drive link GameNative points at the game's folder), engine and
publisher folders named from their one game folder, and a short list. Trees from the
Thor's name probes (2026-12-10)."""
import os

from test_pc import GH, GN, GN_HOME, GN_PKG, GH_PKG, STEAM_U, XUSER, conf, gh_c, gn_c, link

GN_COMMON = f"/data/user/0/{GN_PKG}/Steam/steamapps/common"


def steam_prefix(device, appid, ini=None, drive=None):
    home = f"{GN_HOME}/xuser-STEAM_{appid}"
    if ini is not None:
        device.put(f"{gn_c(f'xuser-STEAM_{appid}')}/Program Files (x86)/Steam/steam_settings/configs.app.ini",
                   f"[app::dlcs]\nunlock_all=0\n[app::paths]\n{appid}={ini}\n")
    if drive is not None:
        # The target string only: the link is read, never followed.
        os.makedirs(device.dev(f"{home}/.wine/dosdevices"), exist_ok=True)
        os.symlink(drive, device.dev(f"{home}/.wine/dosdevices/a:"))
    os.makedirs(device.dev(f"{home}/.wine/dosdevices"), exist_ok=True)
    link(device, f"{home}/.wine/dosdevices/z:", "/")
    return gn_c(f"xuser-STEAM_{appid}")


def userdata(c, appid):
    return f"{c}/Program Files (x86)/Steam/userdata/352814189/{appid}/remote/save.dat"


def gamenative_names(device):
    b = steam_prefix(device, 2379780, ini="./steamapps/common/Balatro", drive=f"{GN_COMMON}/Balatro")
    device.put(f"{b}/{XUSER}/AppData/Roaming/Balatro/1/save.jkr", "b")
    device.put(f"{b}/{XUSER}/AppData/Roaming/GSE Saves/2379780/remote/x", "g")
    device.put(userdata(b, 2379780), "u")
    # Only the drive link knows this one's name.
    a = steam_prefix(device, 3832490, drive=f"{GN_COMMON}/Antivirus Survivors 2003 Professional")
    device.put(f"{a}/{XUSER}/AppData/Roaming/AntivirusSurvivors/profiles/p", "a")
    device.put(f"{a}/{XUSER}/AppData/Roaming/GSE Saves/3832490/x", "g")
    # Nothing knows it but its Godot folder.
    g = steam_prefix(device, 4689340)
    device.put(f"{g}/{XUSER}/AppData/Roaming/Godot/app_userdata/Bad Football/save.dat", "bf")
    device.put(userdata(g, 4689340), "u")
    # An acf in the app's Steam library wins over the drive link.
    bl = steam_prefix(device, 49520, drive=f"{GN_COMMON}/Borderlands 2")
    device.put(f"/data/data/{GN_PKG}/Steam/steamapps/appmanifest_49520.acf",
               '"AppState"\n{\n\t"appid"\t\t"49520"\n\t"name"\t\t"Borderlands 2 GOTY"\n\t"installdir"\t\t"Borderlands 2"\n}\n')
    device.put(f"{bl}/{XUSER}/Documents/My games/Borderlands 2/WillowGame/SaveData/x.sav", "bl")
    device.put(f"{bl}/{XUSER}/AppData/Roaming/GSE Saves/49520/x", "g")
    h = steam_prefix(device, 2274510, drive=f"{GN_COMMON}/HoodWarfare")
    device.put(f"{h}/{XUSER}/AppData/LocalLow/TrapstarGames/HoodWarfare/s.dat", "h")
    device.put(userdata(h, 2274510), "u")
    device.version(GN_PKG, "1.4.0")


def names(device, emu):
    r = device.run("games", emu)
    assert r.returncode == 0, device.log()
    text = open(os.path.join(device.here, "savescript_games.txt"), encoding="utf-8").read()
    return {f[2]: f[7] for f in (line.split("\t") for line in text.splitlines()) if f[0] == "GAME"}


def test_gamenative_steam_ids_get_their_names(device):
    gamenative_names(device)
    conf(device, "gamenative", GN_PKG)
    assert names(device, "gamenative") == {
        "xuser-STEAM_2379780:AppData/Roaming/Balatro": "Balatro",
        "xuser-STEAM_2379780:AppData/Roaming/GSE Saves/2379780": "Balatro",
        "xuser-STEAM_2379780:Program Files (x86)/Steam/userdata/352814189/2379780": "Balatro",
        "xuser-STEAM_3832490:AppData/Roaming/AntivirusSurvivors": "AntivirusSurvivors",
        "xuser-STEAM_3832490:AppData/Roaming/GSE Saves/3832490": "Antivirus Survivors 2003 Professional",
        "xuser-STEAM_4689340:AppData/Roaming/Godot": "Bad Football",
        "xuser-STEAM_4689340:Program Files (x86)/Steam/userdata/352814189/4689340": "Bad Football",
        "xuser-STEAM_49520:Documents/My games/Borderlands 2": "Borderlands 2",
        "xuser-STEAM_49520:AppData/Roaming/GSE Saves/49520": "Borderlands 2 GOTY",
        "xuser-STEAM_2274510:AppData/LocalLow/TrapstarGames": "HoodWarfare",
        "xuser-STEAM_2274510:Program Files (x86)/Steam/userdata/352814189/2274510": "HoodWarfare",
    }


def test_a_drive_link_outside_the_apps_steam_library_names_nothing(device):
    a = steam_prefix(device, 1, drive="/storage/emulated/0/Download/PC Rom/Some Game")
    device.put(f"{a}/{XUSER}/AppData/Roaming/GSE Saves/1/x", "g")
    b = steam_prefix(device, 2, drive=f"{GN_COMMON}/../../../../../data/system")
    device.put(f"{b}/{XUSER}/AppData/Roaming/GSE Saves/2/x", "g")
    c = steam_prefix(device, 3, drive=f"/data/user/0/com.other.app/Steam/steamapps/common/Other")
    device.put(f"{c}/{XUSER}/AppData/Roaming/GSE Saves/3/x", "g")
    conf(device, "gamenative", GN_PKG)
    assert names(device, "gamenative") == {
        "xuser-STEAM_1:AppData/Roaming/GSE Saves/1": "1",
        "xuser-STEAM_2:AppData/Roaming/GSE Saves/2": "2",
        "xuser-STEAM_3:AppData/Roaming/GSE Saves/3": "3",
    }


def test_names_from_files_are_cleaned_and_cut(device):
    a = steam_prefix(device, 7001, ini="./steamapps/common/Bal\tatro\x01 ")
    device.put(f"{a}/{XUSER}/AppData/Roaming/GSE Saves/7001/x", "g")
    long_name = "é" * 80  # 160 bytes in UTF-8
    device.put(f"/data/data/{GN_PKG}/Steam/steamapps/appmanifest_7002.acf",
               f'"AppState"\n{{\n\t"name"\t\t"{long_name}"\n}}\n')
    b = steam_prefix(device, 7002)
    device.put(f"{b}/{XUSER}/AppData/Roaming/GSE Saves/7002/x", "g")
    device.put(f"/data/data/{GN_PKG}/Steam/steamapps/appmanifest_7003.acf", '"AppState"\n{\n\t"name"\t\t"-"\n}\n')
    c = steam_prefix(device, 7003)
    device.put(f"{c}/{XUSER}/AppData/Roaming/GSE Saves/7003/x", "g")
    conf(device, "gamenative", GN_PKG)
    got = names(device, "gamenative")
    assert got["xuser-STEAM_7001:AppData/Roaming/GSE Saves/7001"] == "Bal atro"
    cut = got["xuser-STEAM_7002:AppData/Roaming/GSE Saves/7002"]
    assert 0 < len(cut.encode()) <= 100 and set(cut) == {"é"}, cut
    # "-" means no name in the games file: the folder's name instead.
    assert got["xuser-STEAM_7003:AppData/Roaming/GSE Saves/7003"] == "7003"


def test_an_acf_that_is_a_link_is_not_read(device):
    device.put("/data/system/fake.acf", '"AppState"\n{\n\t"name"\t\t"SECRET"\n}\n')
    link(device, f"/data/data/{GN_PKG}/Steam/steamapps/appmanifest_7004.acf", "/data/system/fake.acf")
    a = steam_prefix(device, 7004)
    device.put(f"{a}/{XUSER}/AppData/Roaming/GSE Saves/7004/x", "g")
    conf(device, "gamenative", GN_PKG)
    assert names(device, "gamenative") == {"xuser-STEAM_7004:AppData/Roaming/GSE Saves/7004": "7004"}


def test_gamehub_engine_publisher_and_listed_folders(device):
    def put(container, rel, text="x"):
        device.put(f"{gh_c(container)}/{STEAM_U}/{rel}", text)
    put("virtual_containers/124508", "AppData/LocalLow/Ved/Megabonk/save.dat")
    put("virtual_containers/114583", "AppData/LocalLow/neko_works/Super Night Riders/s.dat")
    put("virtual_containers/120813", "AppData/LocalLow/MCC/Config/c.ini")
    put("virtual_containers/120813", "AppData/LocalLow/MCC/Saved/s.sav")
    put("virtual_containers/120813", "AppData/LocalLow/Studio/Saves/s.sav")
    put("virtual_containers/10521", "AppData/Roaming/PlatinumGames/NierAutomata/x.ini")
    put("virtual_containers/local_c25f810e", "Documents/Respawn/Titanfall2/profile.cfg")
    put("virtual_containers/steam_local28c9a595", "AppData/Roaming/RenPy/FreshWomen-1593632962/persistent")
    put("virtual_containers/steam_local2a0d7549", "AppData/Roaming/RenPy/One-1/persistent")
    put("virtual_containers/steam_local2a0d7549", "AppData/Roaming/RenPy/Two-2/persistent")
    put("virtual_containers/local_693a89c8", "AppData/Roaming/com.mcleodgaming.ssf2/Local Store/x.sol")
    put("virtual_containers/7281", "AppData/Roaming/Balatro/1/save.jkr")
    conf(device, "gamehub_lite", GH_PKG)
    got = names(device, "gamehub_lite")
    assert got == {
        "virtual_containers/124508:AppData/LocalLow/Ved": "Megabonk",
        "virtual_containers/114583:AppData/LocalLow/neko_works": "Super Night Riders",
        "virtual_containers/120813:AppData/LocalLow/MCC": "MCC",
        "virtual_containers/120813:AppData/LocalLow/Studio": "Studio",
        "virtual_containers/10521:AppData/Roaming/PlatinumGames": "NierAutomata",
        "virtual_containers/local_c25f810e:Documents/Respawn": "Titanfall2",
        "virtual_containers/steam_local28c9a595:AppData/Roaming/RenPy": "FreshWomen",
        "virtual_containers/steam_local2a0d7549:AppData/Roaming/RenPy": "RenPy",
        "virtual_containers/local_693a89c8:AppData/Roaming/com.mcleodgaming.ssf2": "Super Smash Flash 2",
        "virtual_containers/7281:AppData/Roaming/Balatro": "Balatro",
    }
