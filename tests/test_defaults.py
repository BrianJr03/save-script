"""The shipped defaults (savescript.conf.example + savescript_resolve.sh) driven through
savescript_ctl.sh end to end."""
import os
import re

AZAHAR_PKG = "io.github.azaharplus.android"
AZAHAR_URI = "content://com.android.externalstorage.documents/tree/3A0D-5000%3AAyn%20Thor%2FAzahar"
USER = "/storage/3A0D-5000/Ayn Thor/Azahar"
ID0 = "0" * 32
TITLE = f"{USER}/sdmc/Nintendo 3DS/{ID0}/{'1' * 32}/title/00040000/00055d00"
NAND_TITLE = f"{USER}/nand/{ID0}/title/00040010/00020000"
# Every Azahar unit these trees have: the title, the title its extdata id names, CTGP-7,
# the Mario Kart 64 port and the shared data.
ALL_AZAHAR = "0004000000055d00|00040000000a0000|CTGP-7|MK64|_shared"


def example_conf(device, extra=""):
    """The shipped example, with every Azahar Plus game chosen."""
    text = open(os.path.join(device.here, "savescript.conf.example")).read()
    device.conf(text + f'\nGAMES_azaharplus="{ALL_AZAHAR}"\n' + extra)


def test_azahar_skips_installed_title_content(device):
    example_conf(device)
    device.put(f"/data/data/{AZAHAR_PKG}/shared_prefs/{AZAHAR_PKG}_preferences.xml",
               f'<map>\n    <string name="CITRA_DIRECTORY">{AZAHAR_URI}</string>\n</map>\n')
    device.put(f"{TITLE}/content/00000000.app", "big game")
    device.put(f"{TITLE}/content/00000000.tmd", "tmd")
    device.put(f"{TITLE}/data/00000001/main", "save")
    device.put(f"{USER}/sdmc/Nintendo 3DS/{ID0}/{'1' * 32}/extdata/00000000/00000a00/user", "ext")
    device.put(f"{NAND_TITLE}/content/00000000.app", "system app")
    device.put(f"{USER}/nand/data/{ID0}/sysdata/00010011/00000000", "sys")
    r = device.run("now", "azaharplus")
    assert r.returncode == 0, device.log()
    snap = device.snaps("azaharplus")[0]
    names = device.archive_names("azaharplus", snap)
    assert not [n for n in names if "/content/" in n], names
    assert f"{TITLE}/data/00000001/main"[1:] in names
    assert len(names) == 3, names
    device.put(f"{TITLE}/content/00000000.app", "updated game")
    device.run("now", "azaharplus")
    assert device.log_lines()[-1].endswith("skip azaharplus unchanged")


def azaharplus_prefs(device):
    device.put(f"/data/data/{AZAHAR_PKG}/shared_prefs/{AZAHAR_PKG}_preferences.xml",
               f'<map>\n    <string name="CITRA_DIRECTORY">{AZAHAR_URI}</string>\n</map>\n')
    device.put(f"{TITLE}/data/00000001/main", "save")


def example_text(device):
    return open(os.path.join(device.here, "savescript.conf.example")).read()


def test_example_enables_azaharplus_not_lime3ds(device):
    text = example_text(device)
    enabled = re.search(r"^ENABLED=(.*)$", text, re.M).group(1).split(",")
    assert "azaharplus" in enabled and "lime3ds" not in enabled
    assert re.search(r"^EMU_azaharplus=", text, re.M)
    assert re.search(r"^#EMU_lime3ds=", text, re.M) and re.search(r"^#EXCLUDE_lime3ds=", text, re.M)


def test_azahar_not_installed_is_logged(device):
    example_conf(device)
    azaharplus_prefs(device)
    device.uninstalled("org.azahar_emu.azahar")
    device.run("now")
    log = device.log()
    assert re.search(r" missing azahar not installed$", log, re.M), log
    assert re.search(r" backup azaharplus snap=", log, re.M)
    assert "lime3ds" not in log


def test_lime3ds_turned_on_shares_azaharplus_snapshot(device):
    # The example with the Lime3DS lines uncommented and both ids enabled.
    text = example_text(device).replace("#EMU_lime3ds=", "EMU_lime3ds=").replace("#EXCLUDE_lime3ds=", "EXCLUDE_lime3ds=")
    device.conf(re.sub(r"^ENABLED=.*$", "ENABLED=azaharplus,lime3ds", text, flags=re.M) + "SETTLE=0\n"
                f'GAMES_azaharplus="{ALL_AZAHAR}"\nGAMES_lime3ds="{ALL_AZAHAR}"\n')
    azaharplus_prefs(device)
    lime = "io.github.lime3ds.android"
    device.put(f"/data/data/{lime}/shared_prefs/{lime}_preferences.xml",
               f'<map>\n    <string name="LIME3DS_DIRECTORY">{AZAHAR_URI}</string>\n</map>\n')
    device.run("now")
    assert len(device.snaps("azaharplus")) == 1 and device.snaps("lime3ds") == []
    assert device.log_lines()[-1].endswith(" skip lime3ds same folder as azaharplus")


SDMC = f"{USER}/sdmc"
EXTDATA = f"{SDMC}/Nintendo 3DS/{ID0}/{'1' * 32}/extdata/00000000/00000a00/user"
SYSDATA = f"{USER}/nand/data/{ID0}/sysdata/00010017/00000000/config"


def thor_tree(device):
    """Saves, installed games, CTGP-7 and other mods, homebrew and LayeredFS files."""
    azaharplus_prefs(device)
    device.put(f"{TITLE}/content/00000000.app", "big game")
    device.put(EXTDATA, "ext")
    device.put(f"{SDMC}/CTGP-7/savefs/mod/races.sav", "ctgp save")
    device.put(f"{SDMC}/CTGP-7/gamefs/Course/big.szs", "mod data")
    device.put(f"{SDMC}/CTGP-7savebak/mod/races.sav", "older ctgp save")
    device.put(f"{SDMC}/3ds/MK64/mk64.z64", "rom")
    device.put(f"{SDMC}/3ds/MK64/mk64.o2r", "assets")
    device.put(f"{SDMC}/3ds/MK64/eeprom.bin", "mk64 save")
    device.put(f"{SDMC}/3ds/sm64ds/sm64ds.3dsx", "homebrew")
    device.put(f"{SDMC}/sm64ds/repo/build/x.bin", "repo")
    device.put(f"{SDMC}/luma/titles/00040000000ABC00/romfs/x", "layeredfs")
    device.put(f"{SDMC}/boot.3dsx", "homebrew")
    device.put(SYSDATA, "system save")
    device.put(f"{NAND_TITLE}/content/00000000.app", "system app")


SAVES_ONLY = sorted(p[1:] for p in (
    f"{TITLE}/data/00000001/main", EXTDATA, f"{SDMC}/CTGP-7/savefs/mod/races.sav",
    f"{SDMC}/CTGP-7savebak/mod/races.sav", f"{SDMC}/3ds/MK64/eeprom.bin", SYSDATA))


def test_azahar_backs_up_saves_only(device):
    example_conf(device)
    thor_tree(device)
    assert device.run("now", "azaharplus").returncode == 0, device.log()
    snap = device.snaps("azaharplus")[0]
    assert device.archive_names("azaharplus", snap) == SAVES_ONLY
    assert [row[-1] for row in device.meta("azaharplus", snap)[1]] == SAVES_ONLY
    device.put(f"{SDMC}/sm64ds/repo/build/x.bin", "repo changed")
    device.put(f"{SDMC}/3ds/new.3dsx", "new homebrew")
    device.put(f"{SDMC}/3ds/MK64/mk64.o2r", "assets changed")
    device.run("now", "azaharplus")
    assert device.log_lines()[-1].endswith("skip azaharplus unchanged")
    device.put(f"{SDMC}/3ds/MK64/eeprom.bin", "mk64 save, a new lap record")
    device.run("now", "azaharplus")
    assert re.search(r" backup azaharplus snap=\S+ files=6 changed=1 ", device.log_lines()[-1]), device.log_lines()[-1]
    device.run("report")
    assert f"  saves exclude {SDMC}/3ds/MK64/mk64.z64\n" in device.report()


def test_azahar_full_sdmc_opt_in_and_restore(device):
    example_conf(device, "SETTLE=0\nAZAHAR_FULL_SDMC=1\n")
    thor_tree(device)
    assert device.run("now", "azaharplus").returncode == 0, device.log()
    full = device.snaps("azaharplus")[0]
    names = device.archive_names("azaharplus", full)
    assert f"{SDMC}/3ds/MK64/mk64.z64"[1:] in names and f"{SDMC}/CTGP-7/gamefs/Course/big.szs"[1:] in names
    assert not [n for n in names if "/content/" in n], names
    # Back to the default: a whole-sdmc snapshot (also what 0.1.2 made) still restores.
    example_conf(device, "SETTLE=0\n")
    device.put(f"{SDMC}/CTGP-7/savefs/mod/races.sav", "newer")
    assert device.run("restore", "azaharplus", full).returncode == 0, device.log()
    assert open(device.dev(f"{SDMC}/CTGP-7/savefs/mod/races.sav")).read() == "ctgp save"
