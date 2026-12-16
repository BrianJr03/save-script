"""The games command: savescript_games.sh with the sb_games_ scanners in savescript_resolve.sh,
driven through savescript_ctl.sh. The fixture layouts are the ones found on the user's Thor
(2026-12-09, read-only), with the real header bytes of a Wii banner, a GCI and an SMDH."""
import os
import re
import struct
import subprocess
import time

import pytest

from harness import PACKAGE, RUN, SHELL

MEDIA = "/data/media/0"
VERSION = re.search(r"^VERSION=(\S+)$", open(os.path.join(PACKAGE, "savescript_ctl.sh")).read(), re.M).group(1)
KINDS = {"save", "state", "shared", "card"}

DOLPHIN = f"{MEDIA}/Android/data/org.dolphinemu.dolphinemu/files"
AZ_PKG = "io.github.azaharplus.android"
AZ_URI = "content://com.android.externalstorage.documents/tree/3A0D-5000%3AAyn%20Thor%2FAzahar"
AZ = "/storage/3A0D-5000/Ayn Thor/Azahar"
ID0 = "0" * 32
N3DS = f"{AZ}/sdmc/Nintendo 3DS/{ID0}/{ID0}"
GOLD_URI = ("content://com.android.externalstorage.documents/tree/primary%3AROMs%2Fpsp%2F"
            "PPSSPP%20Gold%2FPSP/document/primary%3AROMs%2Fpsp%2FPPSSPP%20Gold%2FPSP")
PSP = f"{MEDIA}/ROMs/psp/PPSSPP Gold/PSP/PSP"
RA = f"{MEDIA}/RetroArch"
MELON = f"{MEDIA}/Android/data/me.magnum.melonds/files/saves"
NDS_PLAYING = "/storage/3A0D-5000/Ayn Thor/nds/Currently Playing"
NDS_PLAYING_URI = ("content://com.android.externalstorage.documents/tree/3A0D-5000%3AAyn%20Thor%2Fnds%2F"
                   "Currently%20Playing")
PS2 = f"{MEDIA}/Android/data/xyz.aethersx2.android/files"
EDEN = f"{MEDIA}/Android/data/dev.eden.eden_emulator.nightly/files/nand/user/save"
USER1 = "08C5103E910BEEBD07E2CF83793323AB"
USER2 = "BD07E2CF83793323AB00000000000000"
T0 = 1765000000  # a fixed mtime


# ---- fixture files ------------------------------------------------------------------


def put_bytes(device, path, data, mtime=T0):
    host = device.dev(path)
    os.makedirs(os.path.dirname(host), exist_ok=True)
    with open(host, "wb") as f:
        f.write(data)
    os.utime(host, (mtime, mtime))
    return len(data)


def put(device, path, text="x", mtime=T0):
    return put_bytes(device, path, text.encode(), mtime)


def wii_banner(title, subtitle=""):
    """data/banner.bin: WIBN, then the title (UTF-16BE) at 0x20 and the subtitle at 0x60."""
    head = b"WIBN" + b"\0\0\0\0" + b"\0\2" + b"\0" * 22
    return head + title.encode("utf-16-be").ljust(64, b"\0") + subtitle.encode("utf-16-be").ljust(64, b"\0") + b"\0" * 64


def gci(game_id, comment, desc="", addr=0x2000, size=24640, encoding="latin-1"):
    """A GCI file: the 0x40-byte DEntry (game id, maker, ..., comment address at 0x3C), then
    the save blocks with the two 32-byte comment strings at 0x40 + the comment address."""
    head = game_id.encode() + b"\xff\x01" + b"MarioKart Double Dash!!".ljust(32, b"\0")
    head += struct.pack(">IIHHBBHHH", 0x318DA331, 0, 0x15, 0x2A, 4, 0, 5, 3, 0xFFFF) + struct.pack(">I", addr)
    assert len(head) == 0x40
    body = bytearray(max(size - 0x40, addr + 64))
    body[addr:addr + 32] = comment.encode(encoding).ljust(32, b"\0")
    body[addr + 32:addr + 64] = desc.encode(encoding).ljust(32, b"\0")
    return head + bytes(body)


def smdh(english="", japanese=""):
    """An extdata icon: SMDH, then 16 titles of 0x200 bytes (short description first, UTF-16LE);
    Japanese is title 0 (0x08), English title 1 (0x208). 14016 bytes like on the Thor."""
    data = bytearray(14016)
    data[0:4] = b"SMDH"
    data[0x08:0x08 + 0x80] = japanese.encode("utf-16-le").ljust(0x80, b"\0")
    data[0x208:0x208 + 0x80] = english.encode("utf-16-le").ljust(0x80, b"\0")
    return bytes(data)


def param_sfo(title, savedata_title="Save"):
    """PARAM.SFO as PPSSPP writes it (the layout of the ones on the Thor): \0PSF, key table
    offset, data table offset, entry count, 16-byte entries, then the keys and the UTF-8 data."""
    entries = [("CATEGORY", "MS", 4), ("SAVEDATA_TITLE", savedata_title, 128), ("TITLE", title, 128)]
    keys = b"".join(k.encode() + b"\0" for k, _, _ in entries)
    keys += b"\0" * (-len(keys) % 4)
    key_start = 20 + 16 * len(entries)
    index, data, koff = b"", b"", 0
    for k, v, mx in entries:
        raw = v.encode() + b"\0"
        index += struct.pack("<HHIII", koff, 0x0204, len(raw), mx, len(data))
        data += raw.ljust(mx, b"\0")
        koff += len(k) + 1
    return b"\0PSF\1\1\0\0" + struct.pack("<III", key_start, key_start + len(keys), len(entries)) + index + keys + data


def example(device, enabled, extra=""):
    text = open(os.path.join(device.here, "savescript.conf.example")).read()
    device.conf(text + f"\nSETTLE=0\nENABLED={enabled}\n{extra}")


def prefs(device, pkg, body):
    put(device, f"/data/data/{pkg}/shared_prefs/{pkg}_preferences.xml",
        f"<?xml version='1.0' encoding='utf-8' standalone='yes' ?>\n<map>\n{body}</map>\n")


# ---- reading savescript_games.txt -------------------------------------------------------


def games_file(device):
    return os.path.join(device.here, "savescript_games.txt")


def read_games(device, emus=None):
    lines = device.read(games_file(device)).split("\n")
    assert lines[-1] == "", "ends with a newline"
    head = lines[0].split("\t")
    rows = []
    for line in lines[1:-1]:
        f = line.split("\t")
        if f[0] == "EMU":
            # The 4th field (#83): when this emulator was scanned.
            assert len(f) == 4 and f[2] in ("scanned", "not_installed", "no_folder", "disabled") and f[3].isdigit(), line
            assert not [r for r in rows if r["emu"] == f[1]], "the EMU line comes first"
            if emus is not None:
                emus[f[1]] = f[2]
            continue
        assert len(f) == 8 and f[0] == "GAME", line
        assert f[3] in KINDS and f[4].isdigit() and f[5].isdigit(), line
        assert "|" not in f[2] and f[6].startswith("/") and not f[6].startswith(device.root), line
        rows.append(dict(emu=f[1], key=f[2], kind=f[3], bytes=int(f[4]), mtime=int(f[5]), path=f[6], name=f[7]))
    return head, rows


def run_games(device, *args):
    r = device.run("games", *args)
    assert r.returncode == 0, r.stdout + r.stderr + device.log()
    return read_games(device)[1]


def units(rows, emu):
    return {(r["key"], r["kind"]): r for r in rows if r["emu"] == emu}


# ---- header, file and status --------------------------------------------------------------


def test_header_status_and_temp_file(device):
    device.put("/data/media/0/Fake/saves/game one.srm", "save-1")
    stale = games_file(device) + ".tmp"
    with open(stale, "w") as f:
        f.write("left by a run that was killed\n")
    r = device.run("games")
    assert r.returncode == 0, r.stderr
    head, rows = read_games(device)
    assert head[0] == "GAMES" and len(head) == 3 and head[2] == VERSION
    assert abs(int(head[1]) - time.time()) < 120
    assert device.status()["state"] == f"games written to {games_file(device)} (units: {len(rows)})"
    assert not os.path.exists(stale)
    # Each run writes a new file and renames it over the old one.
    before = os.stat(games_file(device)).st_ino
    assert device.run("games").returncode == 0
    assert os.stat(games_file(device)).st_ino != before
    assert not os.path.exists(stale)
    assert not os.path.exists(device.dev(RUN + f"/work.{os.getpid()}"))


def test_invalid_id_keeps_the_old_file(device):
    with open(games_file(device), "w") as f:
        f.write("old\n")
    r = device.run("games", "../x")
    assert r.returncode == 2
    assert device.read(games_file(device)) == "old\n"
    assert device.status()["state"] == "games failed: '../x' is not a valid emulator id"


def test_unknown_emu_writes_header_only_and_logs(device):
    r = device.run("games", "nosuch")
    assert r.returncode == 0
    head, rows = read_games(device)
    assert head[0] == "GAMES" and rows == []
    assert device.log_lines()[-1].endswith("error nosuch no usable EMU_nosuch line")


def test_unwritable_folder_fails(device):
    os.makedirs(games_file(device) + ".tmp")  # the temp file can't be written
    r = device.run("games")
    assert r.returncode == 1
    assert not os.path.exists(games_file(device))
    assert device.status()["state"].startswith("games failed: cannot write ")


def test_missing_games_lib(device):
    os.remove(os.path.join(device.here, "savescript_games.sh"))
    r = device.run("games")
    assert r.returncode == 1
    assert device.status()["state"] == f"games failed: savescript_games.sh is missing from {device.here}"
    assert device.log_lines()[-1].endswith("error games needs savescript_games.sh")


def test_all_means_the_enabled_emulators(device):
    device.conf('ENABLED=fake\nEMU_fake="com.example.fake|/sdcard/Fake/saves|-"\n'
                'EMU_other="com.example.other|/sdcard/Other|-"\n')
    put(device, f"{MEDIA}/Fake/saves/a.srm")
    put(device, f"{MEDIA}/Other/b.srm")
    assert {r["emu"] for r in run_games(device)} == {"fake"}
    assert {r["emu"] for r in run_games(device, "all")} == {"fake"}
    # Not enabled: not scanned, and the others stay (#83).
    assert {r["emu"] for r in run_games(device, "other")} == {"fake"}


def test_an_emu_line_for_every_emulator(device):
    device.conf('ENABLED=fake,gone,empty,commented\n'
                'EMU_fake="com.example.fake|/sdcard/Fake/saves|-"\n'
                'EMU_gone="com.example.gone|/sdcard/Gone|-"\n'
                'EMU_empty="com.example.empty|/sdcard/Empty|-"\n'
                'EMU_off="com.example.off|/sdcard/Off|-"\n'
                '#EMU_commented="com.example.c|/sdcard/C|-"\n')
    put(device, f"{MEDIA}/Fake/saves/a.srm")
    put(device, f"{MEDIA}/Off/b.srm")
    os.makedirs(device.dev(f"{MEDIA}/Empty"))
    device.uninstalled("com.example.gone")
    assert device.run("games").returncode == 0
    emus = {}
    _, rows = read_games(device, emus)
    assert emus == {"fake": "scanned", "gone": "not_installed", "empty": "scanned", "off": "disabled"}
    assert {r["emu"] for r in rows} == {"fake"}
    lines = device.read(games_file(device)).splitlines()
    assert lines[1].startswith("EMU\tfake\tscanned\t") and lines[-1].startswith("EMU\toff\tdisabled\t")
    assert any(line.endswith("error commented no usable EMU_commented line") for line in device.log_lines())
    # A folder that isn't there while the app is installed; one emulator asked for by name.
    os.rmdir(device.dev(f"{MEDIA}/Empty"))
    # "games <emu>" keeps the other emulators' lines (#83), and doesn't scan one that isn't
    # enabled.
    device.run("games", "empty")
    read_games(device, emus := {})
    assert emus == {"fake": "scanned", "gone": "not_installed", "empty": "no_folder", "off": "disabled"}
    device.run("games", "off")
    _, rows = read_games(device, emus := {})
    assert emus == {"fake": "scanned", "gone": "not_installed", "empty": "no_folder", "off": "disabled"}
    assert {r["emu"] for r in rows} == {"fake"}


def test_emulator_without_a_scanner_is_one_shared_unit(device):
    put(device, f"{MEDIA}/Fake/saves/game one.srm", "save-1", mtime=T0)
    put(device, f"{MEDIA}/Fake/saves/sub/game2.srm", "save-22", mtime=T0 + 50)
    put(device, f"{MEDIA}/Fake/states/game one.state", "state", mtime=T0 + 9)
    u = units(run_games(device, "fake"), "fake")
    assert set(u) == {("_shared", "shared"), ("_shared", "state")}
    assert u["_shared", "shared"] == dict(emu="fake", key="_shared", kind="shared", bytes=13, mtime=T0 + 50,
                                          path=f"{MEDIA}/Fake/saves", name="-")
    assert u["_shared", "state"]["path"] == f"{MEDIA}/Fake/states" and u["_shared", "state"]["bytes"] == 5


# ---- Dolphin ----------------------------------------------------------------------------------


def dolphin_tree(device):
    card = f"{DOLPHIN}/GC/USA/Card A"
    sizes = {}
    sizes["mkdd"] = put_bytes(device, f"{card}/01-GM4E-MarioKart Double Dash!!.gci",
                              gci("GM4E01", "Mario Kart: Double Dash!! ", "Game Data 03/22/26"), T0)
    sizes["ghost"] = put_bytes(device, f"{card}/01-GM4E-MKDD Ghost.gci",
                               gci("GM4E01", "Mario Kart: Double Dash!!  ", "Ghost Data", addr=0x40, size=8256), T0 + 30)
    put_bytes(device, f"{card}/69-GOWE-NFSMWAAA.gci", gci("GOWE69", "NFS Most Wanted", "AAA", addr=0x10, size=73792))
    put_bytes(device, f"{card}/01-GC6E-Colosseum.gci", gci("GC6E01", "Pokémon Colosseum", addr=0x40, size=8256))
    put_bytes(device, f"{DOLPHIN}/GC/JAP/Card A/01-GM4J-MKDD.gci",
              gci("GM4J01", "マリオカート", addr=0x40, size=8256, encoding="shift_jis"))
    put_bytes(device, f"{card}/broken.gci", b"\0" * 100)
    sizes["sram"] = put(device, f"{DOLPHIN}/GC/SRAM.raw", "s" * 68)
    put(device, f"{DOLPHIN}/GC/MemoryCardA.USA.raw", "card")
    wii = f"{DOLPHIN}/Wii/title"
    sizes["smnew"] = put_bytes(device, f"{wii}/00010000/534d4e45/data/banner.bin",
                               wii_banner("New Super Mario Bros. Wii", "A new Mario adventure!"))
    sizes["smnew"] += put(device, f"{wii}/00010000/534d4e45/data/NerSMBW.sav", "nsmbw", mtime=T0 + 100)
    put(device, f"{wii}/00010000/534d4e45/content/title.tmd", "tmd")
    put_bytes(device, f"{wii}/00010004/524d4345/data/banner.bin", wii_banner("Mario Kart Wii"))
    put(device, f"{wii}/00010004/524d4345/data/rksys.dat", "rk")
    put(device, f"{wii}/00010000/524d4345/data/old.dat", "disc")
    put_bytes(device, f"{wii}/00010000/52504245/data/banner.bin", wii_banner("Pokémon Battle Revolution"))
    put(device, f"{wii}/00010001/574a4545/data/slot0.bin", "vc")
    put(device, f"{wii}/00010001/574a4545/content/0000000f.app", "installed channel " * 100)
    put(device, f"{wii}/00010000/1234abcd/data/save.bin", "odd id")
    os.makedirs(device.dev(f"{wii}/00010000/534d5245/data"))  # SMRE: no save yet
    sizes["menu"] = put(device, f"{wii}/00000001/00000002/data/setting.txt", "menu")
    put(device, f"{wii}/00000001/00000002/content/00000097.app", "system menu " * 100)
    sizes["mii"] = put(device, f"{wii}/00010002/48414341/data/x", "mii")
    sizes["sysconf"] = put(device, f"{DOLPHIN}/Wii/shared2/sys/SYSCONF", "conf")
    states = f"{DOLPHIN}/StateSaves"
    put(device, f"{states}/SMNE01.s00", "s" * 40)
    put(device, f"{states}/SMNE01.s09", "s" * 41)
    put(device, f"{states}/GM4E01.s01", "g")
    put(device, f"{states}/GM4E01.s01.dtm", "d")
    put(device, f"{states}/lastState.sav", "last")
    return sizes


def test_dolphin(device):
    example(device, "dolphin")
    sizes = dolphin_tree(device)
    u = units(run_games(device), "dolphin")
    gc = f"{DOLPHIN}/GC"
    card = f"{gc}/USA/Card A"
    # GCI files grouped by game id; names from the GCI comment.
    mkdd = u["GM4E01", "save"]
    assert mkdd["bytes"] == sizes["mkdd"] + sizes["ghost"] and mkdd["mtime"] == T0 + 30
    assert mkdd["path"] == f"{card}/01-GM4E-MKDD Ghost.gci"  # the first file of the game
    assert mkdd["name"] == "Mario Kart: Double Dash!!"
    assert u["GOWE69", "save"]["name"] == "NFS Most Wanted"
    assert u["GC6E01", "save"]["name"] == "Pokémon Colosseum"
    assert u["GM4J01", "save"]["name"] == "-"  # Shift-JIS is left to ThorSM
    assert u["broken.gci", "save"]["name"] == "-"
    assert u["MemoryCardA.USA.raw", "card"]["path"] == f"{gc}/MemoryCardA.USA.raw"
    # Wii: game code keys, banner names, 00010000 + 00010004 under one key.
    smnw = u["SMNE", "save"]
    assert smnw["name"] == "New Super Mario Bros. Wii" and smnw["path"] == f"{DOLPHIN}/Wii/title/00010000/534d4e45/data"
    assert smnw["bytes"] == sizes["smnew"] and smnw["mtime"] == T0 + 100
    mkw = u["RMCE", "save"]
    assert mkw["path"] == f"{DOLPHIN}/Wii/title/00010000/524d4345/data" and mkw["bytes"] == len("disc") + len("rk") + 224
    assert mkw["name"] == "Mario Kart Wii"  # from the banner in the 00010004 folder
    assert u["RPBE", "save"]["name"] == "Pokémon Battle Revolution"
    assert u["WJEE", "save"]["bytes"] == 2
    assert u["1234abcd", "save"]["name"] == "-"
    assert ("SMRE", "save") not in u
    # Shared: SRAM, system menu and channel data, shared2; never installed content.
    shared = u["_shared", "shared"]
    assert shared["path"] == gc and shared["name"] == "-"
    assert shared["bytes"] == sizes["sram"] + sizes["menu"] + sizes["mii"] + sizes["sysconf"]
    # States under the game's key (Wii code when it has a Wii save), the rest shared.
    assert u["SMNE", "state"]["bytes"] == 81 and u["SMNE", "state"]["path"] == f"{DOLPHIN}/StateSaves/SMNE01.s00"
    assert u["SMNE", "state"]["name"] == "New Super Mario Bros. Wii"
    assert u["GM4E01", "state"]["bytes"] == 2
    assert u["_shared", "state"]["bytes"] == 4
    assert len(u) == 15, sorted(u)


# ---- Azahar -----------------------------------------------------------------------------------


def azahar_tree(device):
    prefs(device, AZ_PKG, f'    <string name="CITRA_DIRECTORY">{AZ_URI}</string>\n')
    s = {}
    s["nsmb2"] = put(device, f"{N3DS}/title/00040000/0007ae00/data/00000001/main", "nsmb2", mtime=T0 + 5)
    put(device, f"{N3DS}/title/00040000/0007ae00/content/00000000.app", "big game " * 1000)
    s["nsmb2"] += put_bytes(device, f"{N3DS}/extdata/00000000/000007AE/icon", smdh("New Super Mario Bros. 2"))
    s["nsmb2"] += put(device, f"{N3DS}/extdata/00000000/000007AE/metadata", "m" * 16)
    s["nsmb2"] += put(device, f"{N3DS}/extdata/00000000/000007AE/user/coins", "coins", mtime=T0 + 7)
    put(device, f"{N3DS}/title/00040000/00055d00/data/00000001/main", "pkmn")
    put_bytes(device, f"{N3DS}/extdata/00000000/0000055D/icon", smdh("Pokémon X", "ポケモン X"))
    put_bytes(device, f"{N3DS}/extdata/00000000/00001234/icon", smdh("", "とびだせ どうぶつの森"))
    put(device, f"{N3DS}/title/00040000/00030800/data/00000001/main", "mk7")
    put(device, f"{N3DS}/title/0004000e/00055d00/content/00000000.app", "update")
    s["dbs"] = put(device, f"{N3DS}/dbs/title.db", "db")
    put(device, f"{AZ}/sdmc/CTGP-7/savefs/mod/races.sav", "ctgp")
    put(device, f"{AZ}/sdmc/CTGP-7savebak/mod/races.sav", "ctgp-old")
    put(device, f"{AZ}/sdmc/CTGP-7/gamefs/Course/big.szs", "mod data")
    put(device, f"{AZ}/sdmc/3ds/MK64/eeprom.bin", "eeprom")
    put(device, f"{AZ}/sdmc/3ds/MK64/mk64.z64", "rom")
    put(device, f"{AZ}/sdmc/sm64ds/repo/x.bin", "mod repo")
    put(device, f"{AZ}/sdmc/luma/titles/00040000000ABC00/romfs/x", "layeredfs")
    s["sys"] = put(device, f"{AZ}/nand/data/{ID0}/sysdata/00010017/00000000/config", "sys")
    put(device, f"{AZ}/nand/{ID0}/title/00040010/00020000/content/00000000.app", "system app")
    put(device, f"{AZ}/states/000400000007AE00.00.cst", "st" * 10)
    put(device, f"{AZ}/states/notes.txt", "n")
    return s


def test_azahar(device):
    example(device, "azaharplus")
    s = azahar_tree(device)
    u = units(run_games(device), "azaharplus")
    nsmb2 = u["000400000007ae00", "save"]
    assert nsmb2["path"] == f"{N3DS}/title/00040000/0007ae00/data"
    assert nsmb2["bytes"] == s["nsmb2"] and nsmb2["mtime"] == T0 + 7
    assert nsmb2["name"] == "New Super Mario Bros. 2"
    assert u["000400000007ae00", "state"] == dict(
        emu="azaharplus", key="000400000007ae00", kind="state", bytes=20, mtime=T0,
        path=f"{AZ}/states/000400000007AE00.00.cst", name="New Super Mario Bros. 2")
    assert u["0004000000055d00", "save"]["name"] == "Pokémon X"
    # Extdata with no save folder: its own unit, named from the Japanese title.
    orphan = u["0004000000123400", "save"]
    assert orphan["path"] == f"{N3DS}/extdata/00000000/00001234" and orphan["name"] == "とびだせ どうぶつの森"
    assert u["0004000000030800", "save"]["name"] == "-"
    ctgp = u["CTGP-7", "save"]
    assert ctgp["path"] == f"{AZ}/sdmc/CTGP-7/savefs" and ctgp["bytes"] == 12 and ctgp["name"] == "CTGP-7"
    assert u["MK64", "save"] == dict(emu="azaharplus", key="MK64", kind="save", bytes=6, mtime=T0,
                                     path=f"{AZ}/sdmc/3ds/MK64/eeprom.bin", name="Mario Kart 64")
    # Shared: the title database and the nand system saves. Installed games, the update,
    # mods and the port's ROM are never listed.
    shared = u["_shared", "shared"]
    assert shared["path"] == f"{AZ}/sdmc" and shared["bytes"] == s["dbs"] + s["sys"]
    assert u["_shared", "state"]["bytes"] == 1
    assert len(u) == 9, sorted(u)


def test_azahar_full_sdmc_lists_mods_as_shared(device):
    example(device, "azaharplus", "AZAHAR_FULL_SDMC=1\n")
    s = azahar_tree(device)
    u = units(run_games(device), "azaharplus")
    mods = len("mod data") + len("rom") + len("mod repo") + len("layeredfs")
    assert u["_shared", "shared"]["bytes"] == s["dbs"] + s["sys"] + mods
    assert u["MK64", "save"]["bytes"] == 6  # still its own unit


# ---- PPSSPP -----------------------------------------------------------------------------------


def test_ppsspp(device):
    example(device, "ppsspp")
    put(device, "/data/data/org.ppsspp.ppssppgold/files/memstick_dir.txt", GOLD_URI)
    sd = f"{PSP}/SAVEDATA"
    put(device, f"{sd}/.nomedia", "")
    lbp = put_bytes(device, f"{sd}/UCUS98744INSTALL/PARAM.SFO", param_sfo("LittleBigPlanet™", "LittleBigPlanet™ Installed Data"))
    lbp += put(device, f"{sd}/UCUS98744INSTALL/DATA.BIN", "data", mtime=T0 + 3)
    lbp += put_bytes(device, f"{sd}/UCUS98744PROFILE/PARAM.SFO", param_sfo("LittleBigPlanet™", "Profile"))
    put_bytes(device, f"{sd}/ULES00151SYSDATA/PARAM.SFO", param_sfo("Gran Turismo", "System Data"))
    put(device, f"{sd}/ULES00151USER/USER.DAT", "user")
    put_bytes(device, f"{sd}/ULUS10472DATA00/PARAM.SFO", param_sfo("Army of TWO™: The 40th Day", "Shanghai Streets - 11"))
    put(device, f"{sd}/HOMEBREW/save.bin", "hb")
    put(device, f"{sd}/NPJH00001DATA/PARAM.SFO", "not an sfo")
    put(device, f"{PSP}/PPSSPP_STATE/.nomedia", "")
    put(device, f"{PSP}/PPSSPP_STATE/ULUS10472_1.00_0.ppst", "state")
    put(device, f"{PSP}/PPSSPP_STATE/ULUS10472_1.00_0.jpg", "jpg")
    put(device, f"{PSP}/PPSSPP_STATE/NPUH10001_1.01_1.ppst", "state2")
    put(device, f"{PSP}/SYSTEM/ppsspp.ini", "not in a save folder")
    u = units(run_games(device), "ppsspp")
    # Names from PARAM.SFO's TITLE: ThorSM can't read a memory stick inside Android/data.
    assert u["UCUS98744", "save"] == dict(emu="ppsspp", key="UCUS98744", kind="save", bytes=lbp, mtime=T0 + 3,
                                          path=f"{sd}/UCUS98744INSTALL", name="LittleBigPlanet™")
    gt = u["ULES00151", "save"]
    assert gt["path"] == f"{sd}/ULES00151USER"  # SYSDATA is never the main path
    assert gt["name"] == "Gran Turismo"  # USER has no PARAM.SFO; SYSDATA's is read
    assert u["ULUS10472", "save"]["name"] == u["ULUS10472", "state"]["name"] == "Army of TWO™: The 40th Day"
    assert u["HOMEBREW", "save"]["bytes"] == 2 and u["HOMEBREW", "save"]["name"] == "-"
    assert u["NPJH00001", "save"]["name"] == "-"
    assert u["ULUS10472", "state"]["bytes"] == 8
    assert u["NPUH10001", "state"]["path"] == f"{PSP}/PPSSPP_STATE/NPUH10001_1.01_1.ppst"
    assert u["NPUH10001", "state"]["name"] == "-"
    assert set(u) == {("UCUS98744", "save"), ("ULES00151", "save"), ("ULUS10472", "save"), ("HOMEBREW", "save"),
                      ("NPJH00001", "save"), ("ULUS10472", "state"), ("NPUH10001", "state")}


# ---- RetroArch --------------------------------------------------------------------------------

WARIO = "WarioWare, Inc. - Mega Microgame$! (USA)"


def retroarch_tree(device):
    put(device, f"{MEDIA}/Android/data/com.retroarch/files/retroarch.cfg",
        'savefile_directory = "/storage/emulated/0/RetroArch/saves"\n'
        'savestate_directory = "/storage/emulated/0/RetroArch/states"\nsort_savefiles_enable = "true"\n')
    put(device, f"{RA}/saves/mGBA/{WARIO}.srm", "s" * 32, mtime=T0)
    put(device, f"{RA}/saves/mGBA/{WARIO}.rtc", "rtc", mtime=T0 + 1)
    put(device, f"{RA}/saves/Tetris (World).srm", "tetris")
    put(device, f"{RA}/saves/Tetris (World).srm.bak", "excluded")
    put(device, f"{RA}/saves/PPSSPP/PSP/SYSTEM/ppsspp.ini", "core data")
    put(device, f"{RA}/states/mGBA/{WARIO}.state1", "st")
    put(device, f"{RA}/states/mGBA/{WARIO}.state1.png", "png")
    put(device, f"{RA}/states/mGBA/{WARIO}.state.auto", "auto")


def test_retroarch(device):
    example(device, "retroarch", 'EXCLUDE_retroarch="*.bak"\n')
    retroarch_tree(device)
    u = units(run_games(device), "retroarch")
    wario = u[f"mGBA/{WARIO}", "save"]
    assert wario == dict(emu="retroarch", key=f"mGBA/{WARIO}", kind="save", bytes=35, mtime=T0 + 1,
                         path=f"{RA}/saves/mGBA/{WARIO}.rtc", name=WARIO)
    assert u[f"mGBA/{WARIO}", "state"]["bytes"] == 9 and u[f"mGBA/{WARIO}", "state"]["name"] == WARIO
    assert u["Tetris (World)", "save"]["bytes"] == 6
    assert ("Tetris (World).srm", "save") not in u  # the .bak is left out by EXCLUDE_retroarch
    assert u["_shared", "shared"]["bytes"] == len("core data")
    assert len(u) == 4, sorted(u)


def test_bad_keys_are_skipped_and_logged(device):
    example(device, "retroarch")
    retroarch_tree(device)
    put(device, f"{RA}/saves/mGBA/Bad|Name (USA).srm", "bar")
    put(device, f"{RA}/saves/mGBA/Tab\tName (USA).srm", "tab")
    u = units(run_games(device), "retroarch")
    assert not [k for k in u if "Name (USA)" in k[0]]
    # Their files stay in the shared unit, so nothing is lost from a backup of it.
    assert u["_shared", "shared"]["bytes"] == len("core data") + 6
    skipped = [line for line in device.log_lines() if "games retroarch: skipped a unit" in line]
    assert len(skipped) == 2, device.log()
    assert any("mGBA/Bad|Name (USA) save " in line for line in skipped)
    assert any("mGBA/Tab Name (USA) save " in line for line in skipped)


def test_key_with_both_quotes_is_skipped(device):
    example(device, "retroarch")
    retroarch_tree(device)
    put(device, f"{RA}/saves/Say \"Cheese\" it's.srm", "q")
    put(device, f"{RA}/saves/It's \"one\" (USA).srm".replace('"', ""), "ok")
    u = units(run_games(device), "retroarch")
    assert ("It's one (USA)", "save") in u
    assert not [k for k in u if "Cheese" in k[0]]
    assert u["_shared", "shared"]["bytes"] == len("core data") + 1
    assert any("skipped a unit" in line and "Cheese" in line for line in device.log_lines())


# ---- melonDS, NetherSX2, Eden -----------------------------------------------------------------


def test_melonds_lists_saves_and_states_not_roms(device):
    example(device, "melonds")
    prefs(device, "me.magnum.melonds", '    <boolean name="use_rom_dir" value="false" />\n'
          f'    <set name="sram_dir">\n        <string>{NDS_PLAYING_URI}</string>\n    </set>\n')
    mk = "Mario Kart DS (USA, Australia) (En,Fr,De,Es,It)"
    put(device, f"{MELON}/{mk}.sav", "m" * 10)
    put(device, f"{NDS_PLAYING}/Rhythm Heaven (USA).nds", "rom " * 100)
    put(device, f"{NDS_PLAYING}/Rhythm Heaven (USA).sav", "rh")
    put(device, f"{NDS_PLAYING}/Rhythm Heaven (USA).ml1", "state")
    u = units(run_games(device), "melonds")
    assert u[mk, "save"] == dict(emu="melonds", key=mk, kind="save", bytes=10, mtime=T0, path=f"{MELON}/{mk}.sav",
                                 name=mk)
    assert u["Rhythm Heaven (USA)", "save"]["path"] == f"{NDS_PLAYING}/Rhythm Heaven (USA).sav"
    assert u["Rhythm Heaven (USA)", "state"]["bytes"] == 5
    assert len(u) == 3, sorted(u)


def test_nethersx2_cards_and_states(device):
    example(device, "aethersx2")
    put(device, f"{PS2}/memcards/Mcd001.ps2", "1" * 64)
    put(device, f"{PS2}/memcards/Mcd002.ps2", "2" * 32)
    put(device, f"{PS2}/sstates/SCUS-97330 (644CFD03).01.p2s", "s" * 19)
    put(device, f"{PS2}/sstates/SCUS-97330 (644CFD03).02.p2s", "s")
    u = units(run_games(device), "aethersx2")
    assert u["Mcd001.ps2", "card"] == dict(emu="aethersx2", key="Mcd001.ps2", kind="card", bytes=64, mtime=T0,
                                           path=f"{PS2}/memcards/Mcd001.ps2", name="-")
    assert u["Mcd002.ps2", "card"]["bytes"] == 32
    assert u["SCUS-97330", "state"]["bytes"] == 20
    assert len(u) == 3, sorted(u)


def test_eden_groups_a_title_across_users(device):
    example(device, "eden_nightly")
    smash = "01006A800016E000"
    put(device, f"{EDEN}/0000000000000000/{USER1}/{smash}/save_data/mii/mii_64.bin", "mii", mtime=T0)
    put(device, f"{EDEN}/0000000000000000/{USER2}/{smash}/save_data/x", "x2", mtime=T0 + 8)
    put(device, f"{EDEN}/0000000000000000/{USER1}/0100B7C00933A000/f", "game")
    put(device, f"{EDEN}/cache/0000000000000000/x", "cache")
    u = units(run_games(device), "eden_nightly")
    assert u[smash, "save"] == dict(emu="eden_nightly", key=smash, kind="save", bytes=5, mtime=T0 + 8,
                                    path=f"{EDEN}/0000000000000000/{USER1}/{smash}", name="-")
    assert u["0100B7C00933A000", "save"]["bytes"] == 4
    assert u["_shared", "shared"]["bytes"] == 5
    assert len(u) == 3


# ---- Switch names (#61) ------------------------------------------------------------------------

ANDROID_DATA = f"{MEDIA}/Android/data"
PEANUTS = f"{ANDROID_DATA}/dev.nxnative.android.peanuts/files"
BANANA = f"{ANDROID_DATA}/dev.bananative.android/files"
ASTER = f"{ANDROID_DATA}/dev.asterwake.android/files"
EDEN_FILES = f"{ANDROID_DATA}/dev.eden.eden_emulator.nightly/files"
SMASH, BAYO, BAYO2, MK8D, ARCEUS, POKOPIA, NONE = (
    "01006A800016E000", "010076F0049A2000", "01007960049A0000", "0100152000022000", "01001F5010DFA000",
    "0400A3A01EE4C000", "0100B7C00933A000")


def pack_tsv(tid, name):
    """packs/<tid>/pack.tsv as Peanuts and Banana Native write it."""
    return (f"format\t1\ntitle_id\t{tid}\nname\t{name}\nversion\t2031616\ntarget\tandroid\n"
            f"modules\tmain subsdk0 sdk\nromfs\t{name}.nup:update/2031616/romfs\nmade_by\tapp 0.1.11\n")


def library_json(entries):
    """Peanuts' ctl/library.json (pretty printed like on the Thor; names given as JSON text)."""
    items = ",\n".join(
        f'    {{\n      "title_id": "{tid}",\n      "name": "{name}",\n      "state": "ready",\n      "listed": true,\n'
        f'      "game": "/storage/emulated/0/ROMs/switch/x.nup",\n      "has_companion": true,\n'
        f'      "companion": {{\n        "package": "X",\n        "version": "1.0.2"\n      }}\n    }}'
        for tid, name in entries)
    return f'{{\n  "schema": 1,\n  "written": 1796523048582,\n  "library": [\n{items}\n  ]\n}}\n'


def eden_config(dirs):
    """config.ini with Eden's [UI] game folders: (path, deep_scan) pairs."""
    lines = ["[Data%20Storage]", "gamecard_path=", "", "[UI]", f"Paths\\gamedirs\\size={len(dirs)}"]
    for i, (path, deep) in enumerate(dirs, 1):
        lines += [f'Paths\\gamedirs\\{i}\\path="{path}"', f"Paths\\gamedirs\\{i}\\deep_scan\\default=false",
                  f"Paths\\gamedirs\\{i}\\deep_scan={'true' if deep else 'false'}"]
    lines += ["Paths\\nand_directory=/storage/emulated/0/Android/data/dev.eden.eden_emulator.nightly/files/nand", "",
              "[Android]", "first_open=false", ""]
    return "\r\n".join(lines)


def eden_saves(device, *tids):
    for tid in tids:
        put(device, f"{EDEN}/0000000000000000/{USER1}/{tid}/save", tid)


def switch_names(device):
    return {r["key"]: r["name"] for r in run_games(device) if r["emu"] == "eden_nightly" and r["kind"] == "save"}


def test_switch_names_from_the_native_ports_and_game_files(device):
    example(device, "eden_nightly")
    eden_saves(device, SMASH, BAYO, BAYO2, MK8D, ARCEUS, POKOPIA, NONE)
    # 1. Peanuts and Banana packs, then Peanuts' library.json (an escaped é and quotes).
    put(device, f"{PEANUTS}/packs/{SMASH}/pack.tsv", pack_tsv(SMASH, "Super Smash Bros. Ultimate"))
    put(device, f"{PEANUTS}/packs/{SMASH}/main.orig.bin", "x")
    put(device, f"{BANANA}/packs/{POKOPIA}/pack.tsv", pack_tsv(POKOPIA, "Pokémon Pokopia"))
    put(device, f"{PEANUTS}/ctl/library.json", library_json([
        (SMASH, "Not this one"), (BAYO, 'Bayonetta \\"Climax\\" 100% \\\\ Edition'), (BAYO2, "Bayonetta 2 Pok\\u00e9mon")]))
    # 2. [title id] file names in Eden's game folders: a content:// folder scanned deep, a
    # plain path scanned at the top only, and one outside the allowed places.
    put(device, f"{EDEN_FILES}/config/config.ini", eden_config([
        ("content://com.android.externalstorage.documents/tree/primary%3AROMs%2Fswitch", True),
        ("/storage/emulated/0/Games/nx", False),
        (f"/data/data/com.other.app/files", True),
    ]))
    roms = f"{MEDIA}/ROMs/switch"
    put(device, f"{roms}/Mario Kart 8 Deluxe/Mario Kart 8 Deluxe [0100152000022800][v1507328][US][Up v4.0.1].nsz")
    put(device, f"{roms}/Mario Kart 8 Deluxe/Mario Kart 8 Deluxe.nup")
    put(device, f"{roms}/Super Smash Bros. Ultimate [01006A800016E000][v0].nsp")
    put(device, f"{MEDIA}/Games/nx/Pokémon Legends: Arceus [01001F5010DFA000][v0].nsp")
    put(device, f"{MEDIA}/Games/nx/deeper/Something Else [0100B7C00933A000][v0].nsp")
    put(device, f"/data/data/com.other.app/files/Secret [0100B7C00933A000].nsp")
    names = switch_names(device)
    assert names[SMASH] == "Super Smash Bros. Ultimate"  # the pack wins over library.json and files
    assert names[POKOPIA] == "Pokémon Pokopia"
    assert names[BAYO] == 'Bayonetta "Climax" 100% \\ Edition'
    assert names[BAYO2] == "Bayonetta 2 Pokémon"
    assert names[MK8D] == "Mario Kart 8 Deluxe"  # the update's file names its base game
    assert names[ARCEUS] == "Pokémon Legends: Arceus"
    assert names[NONE] == "-"  # only deeper in a top-only folder, or in another app's folder


def test_switch_base_game_file_wins_over_its_update(device):
    example(device, "eden_nightly")
    eden_saves(device, MK8D)
    put(device, f"{EDEN_FILES}/config/config.ini",
        eden_config([("content://com.android.externalstorage.documents/tree/primary%3AROMs%2Fswitch", True)]))
    put(device, f"{MEDIA}/ROMs/switch/a/MK8 Update [0100152000022800][v1].nsp")
    put(device, f"{MEDIA}/ROMs/switch/b/Mario Kart 8 Deluxe [0100152000022000][v0].nsp")
    put(device, f"{MEDIA}/ROMs/switch/c/DLC Pack [0100152000023001][v0].nsp")
    assert switch_names(device)[MK8D] == "Mario Kart 8 Deluxe"


def test_switch_names_without_the_native_ports_or_game_folders(device):
    example(device, "eden_nightly")
    eden_saves(device, SMASH, NONE)
    assert switch_names(device) == {SMASH: "-", NONE: "-"}
    # The lookup table was made once, read only.
    assert os.listdir(device.dev(f"{ANDROID_DATA}")) == ["dev.eden.eden_emulator.nightly"]


def test_switch_name_lookup_is_cached_per_run(device):
    example(device, "eden_nightly")
    eden_saves(device, SMASH, BAYO, NONE)
    put(device, f"{PEANUTS}/packs/{SMASH}/pack.tsv", pack_tsv(SMASH, "Super Smash Bros. Ultimate"))
    put(device, f"{EDEN_FILES}/config/config.ini",
        eden_config([("content://com.android.externalstorage.documents/tree/primary%3AROMs%2Fswitch", True)]))
    put(device, f"{MEDIA}/ROMs/switch/Bayonetta [010076F0049A2000][v0].nsp")
    device.passthrough("find")
    assert switch_names(device) == {SMASH: "Super Smash Bros. Ultimate", BAYO: "Bayonetta", NONE: "-"}
    # Three titles looked up, the game folder searched once.
    assert len([c for c in device.shim_calls() if c.startswith("find ") and "/ROMs/switch" in c]) == 1


def test_asterwake_names_from_its_own_packs_and_units_stay_apart_from_banana(device):
    """Asterwake (#103) is built on Banana Native: the same title id in both apps is two
    units, one per app, and a game only Asterwake has is named from Asterwake's pack.tsv."""
    dk, mk = "040074A01BF12000", "0400C3F00006E000"
    example(device, "bananative,asterwake")
    for files in (BANANA, ASTER):
        put(device, f"{files}/saves/{dk}/save.bin", "dk")
        put(device, f"{files}/saves/{dk}.work/save.bin", "dk")
        put(device, f"{files}/saves/{dk}.lock", "")
    put(device, f"{ASTER}/packs/{dk}/pack.tsv", pack_tsv(dk, "Donkey Kong Bananza"))
    put(device, f"{ASTER}/readiness-{dk}.txt", "ready")
    put(device, f"{ASTER}/saves/{mk}/save.bin", "mk")
    put(device, f"{BANANA}/packs/{mk}/pack.tsv", pack_tsv(mk, "Mario Kart World"))
    put(device, f"{MEDIA}/ROMs/switch2/{dk}-work/x.bin", "not a save")
    rows = run_games(device)
    banana, aster = units(rows, "bananative"), units(rows, "asterwake")
    assert set(banana) == {(dk, "save")}
    assert set(aster) == {(dk, "save"), (mk, "save")}
    assert banana[dk, "save"]["name"] == aster[dk, "save"]["name"] == "Donkey Kong Bananza"
    assert aster[mk, "save"]["name"] == "Mario Kart World"
    assert banana[dk, "save"]["path"].startswith(f"{BANANA}/saves/")
    assert aster[dk, "save"]["path"].startswith(f"{ASTER}/saves/")


# ---- several emulators, sorting ---------------------------------------------------------------


def test_all_enabled_emulators_in_one_file(device):
    example(device, "retroarch,dolphin,azaharplus")
    retroarch_tree(device)
    dolphin_tree(device)
    azahar_tree(device)
    rows = run_games(device)
    emus = [r["emu"] for r in rows]
    assert emus == sorted(emus, key=["retroarch", "dolphin", "azaharplus"].index)
    for emu in ("retroarch", "dolphin", "azaharplus"):
        keys = [(r["key"], r["kind"]) for r in rows if r["emu"] == emu]
        assert keys == sorted(keys, key=lambda k: (k[0].encode(), k[1])), emu
    assert device.status()["state"].endswith(f"(units: {len(rows)})")


# ---- the pieces on their own ------------------------------------------------------------------


def sh(script, cwd=PACKAGE, **env):
    out = subprocess.run([SHELL, "-c", script], cwd=cwd, capture_output=True, text=True, timeout=30,
                         env={"PATH": os.environ["PATH"], **env})
    assert out.stderr == "", out.stderr
    return out.stdout


@pytest.mark.parametrize("spec,name", [
    ("@dolphin_saves", "dolphin"), ("@azahar_saves", "azahar"), ("@ppsspp_saves", "ppsspp"),
    ("@retroarch_saves", "retroarch"), ("@melonds_saves", "melonds"),
    ("/data/media/0/Android/data/xyz.aethersx2.android/files/memcards", "memcards"),
    ("/data/media/0/Android/data/dev.eden.eden_emulator/files/nand/user/save", "switch"),
    ("@nosuch_saves", ""), ("/sdcard/Fake/saves", ""), ("-", ""),
])
def test_scanner_for_spec(spec, name):
    assert sh(f". ./savescript_resolve.sh; sb_games_for '{spec}'") == (name + "\n" if name else "")


def test_scanner_lines_are_key_kind_path(device):
    dolphin_tree(device)
    out = sh(f". ./savescript_resolve.sh; sb_games_dolphin org.dolphinemu.dolphinemu saves '{DOLPHIN}/Wii'",
             SB_ROOT=device.root)
    lines = out.splitlines()
    for line in lines:
        assert line.count("\t") == 2 or (line.startswith("-/") and "\t" not in line), line
        assert device.root not in line  # device paths
    assert f"SMNE\tsave\t{DOLPHIN}/Wii/title/00010000/534d4e45/data" in lines
    assert f"-{DOLPHIN}/Wii/title/00010001/574a4545/content" in lines
    assert lines[-1] == f"_shared\tshared\t{DOLPHIN}/Wii"


def test_text_decoder(tmp_path):
    f = tmp_path / "t.bin"
    # UTF-16LE: a surrogate pair, a tab and a lone surrogate, then NUL and junk after it.
    f.write_bytes("  A😀\tB".encode("utf-16-le") + b"\x00\xdc" + "%s\\n".encode("utf-16-le") + b"\0\0" + "junk".encode("utf-16-le"))
    out = sh(f"HERE=.; . ./savescript_games.sh; games_text '{f}' 0 64 le")
    assert out == "A😀 B�%s\\n\n"
    f.write_bytes(b"Pok\xe9mon \x99\x01 X\0rest")
    assert sh(f"HERE=.; . ./savescript_games.sh; games_text '{f}' 0 32 latin1") == "Pokémon    X\n"
    assert sh(f"HERE=.; . ./savescript_games.sh; games_text '{f}' 999 32 latin1") == "\n"


def test_sfo_title_reader(tmp_path):
    f = tmp_path / "PARAM.SFO"
    f.write_bytes(param_sfo("Army of TWO™: The 40th Day", "Shanghai Streets - 11"))
    assert sh(f"HERE=.; . ./savescript_games.sh; games_sfo_title '{f}'") == "Army of TWO™: The 40th Day\n"
    f.write_bytes(param_sfo("100% \\o/ -x"))
    assert sh(f"HERE=.; . ./savescript_games.sh; games_sfo_title '{f}'") == "100% \\o/ -x\n"
    f.write_bytes(b"\0PSX" + bytes(60))
    assert sh(f"HERE=.; . ./savescript_games.sh; games_sfo_title '{f}'") == "\n"
