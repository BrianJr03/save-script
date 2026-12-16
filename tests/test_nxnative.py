"""Peanuts Native, Banana Native (#60) and Asterwake (#103): saves in Android/data/<pkg>/files/saves, one folder
per title id, with <tid>_device and the .work copies the app swaps in on a commit. The tree
below mirrors the one on the user's Thor."""
import os
import re
import tarfile

import pytest

DEST = "/data/media/0/SaveBackups"
PN_PKG = "dev.nxnative.android.peanuts"
BN_PKG = "dev.bananative.android"
AW_PKG = "dev.asterwake.android"
PN = f"/data/media/0/Android/data/{PN_PKG}/files"
BN = f"/data/media/0/Android/data/{BN_PKG}/files"
AW = f"/data/media/0/Android/data/{AW_PKG}/files"
MK8 = "0100152000022000"
WONDER = "010015100B514000"
MK8_FILES = {
    f"{MK8}/userdata.dat": "mk8 save",
    f"{MK8}/peanuts_extra_cups.bin": "cups",
    f"{MK8}.work/userdata.dat": "mk8 save",
    f"{MK8}.work/peanuts_extra_cups.bin": "cups",
    f"{MK8}_device/rp00930052030f3abe7bb00000.dat": "device save",
    f"{MK8}_device.work/rp00930052030f3abe7bb00000.dat": "device save",
}


def peanuts(device, games, emu="peanuts", pkg=PN_PKG, files=PN):
    device.conf(f'SETTLE=0\nENABLED={emu}\nEMU_{emu}="{pkg}|@nxnative_saves|-"\nGAMES_{emu}="{games}"\n')
    for rel, text in MK8_FILES.items():
        device.put(f"{files}/saves/{rel}", text)
    device.put(f"{files}/saves/{WONDER}/game_data.sav", "wonder save")
    device.put(f"{files}/saves/{WONDER}.work/game_data.sav", "wonder save")
    for tid in (MK8, WONDER):
        device.put(f"{files}/saves/{tid}.lock", "")
    device.put(f"{files}/saves/{MK8}_device.lock", "")
    device.put(f"{files}/packs/{MK8}/pack.tsv", f"format\t1\ntitle_id\t{MK8}\nname\tMario Kart 8 Deluxe\n")
    device.put(f"{files}/packs/{WONDER}/pack.tsv", f"format\t1\ntitle_id\t{WONDER}\nname\tSuper Mario Bros. Wonder\n")
    device.put(f"{files}/packs/{MK8}/main.android.key", "not a save")
    device.put(f"{files}/old-saves/01006A800016E000/save_data/system_data.bin", "old")
    device.put("/data/media/0/ROMs/switch/Mario Kart 8 Deluxe/Mario Kart 8 Deluxe.nup", "NUP\x01 game dump")


def games_lines(device):
    text = open(os.path.join(device.here, "savescript_games.txt")).read()
    return [line.split("\t") for line in text.splitlines()]


@pytest.mark.parametrize("emu,pkg,files", [("peanuts", PN_PKG, PN), ("bananative", BN_PKG, BN),
                                           ("asterwake", AW_PKG, AW)])
def test_listing_has_one_unit_per_game_with_its_name(device, emu, pkg, files):
    peanuts(device, "", emu, pkg, files)
    assert device.run("games", emu).returncode == 0, device.log()
    rows = games_lines(device)
    assert ["EMU", emu, "scanned"] in [r[:3] for r in rows]
    units = [r for r in rows if r[0] == "GAME"]
    assert [(r[2], r[3], r[6], r[7]) for r in units] == [
        (WONDER, "save", f"{files}/saves/{WONDER}", "Super Mario Bros. Wonder"),
        (MK8, "save", f"{files}/saves/{MK8}", "Mario Kart 8 Deluxe"),
    ]
    # Mario Kart's unit counts its save, device save and both .work copies; never a .lock.
    mk8 = next(r for r in units if r[2] == MK8)
    assert int(mk8[4]) == sum(len(t) for t in MK8_FILES.values())
    assert ".lock" not in open(os.path.join(device.here, "savescript_games.txt")).read()


def test_backup_takes_the_game_with_its_device_save_and_work_copies(device):
    peanuts(device, MK8)
    assert device.run("now").returncode == 0, device.log()
    snap = device.snaps("peanuts")[0]
    assert device.archive_names("peanuts", snap) == sorted(f"{PN[1:]}/saves/{rel}" for rel in MK8_FILES)
    assert device.meta("peanuts", snap)[0]["games"] == MK8


def test_nothing_but_saves_is_ever_backed_up(device):
    peanuts(device, f"_shared|{MK8}|{WONDER}")
    assert device.run("now").returncode == 0, device.log()
    names = device.archive_names("peanuts", device.snaps("peanuts")[0])
    assert names and all(n.startswith(f"{PN[1:]}/saves/") for n in names), names
    assert not [n for n in names if n.endswith(".lock")], names
    assert not [n for n in names if "packs" in n or "old-saves" in n or n.endswith(".nup")], names


def test_restore_replaces_an_old_work_copy_with_the_restored_save(device):
    peanuts(device, MK8)
    device.run("now")
    snap = device.snaps("peanuts")[0]
    saves = f"{PN}/saves"
    # Played since: the save, and a newer, uncommitted .work with a file of its own.
    device.put(f"{saves}/{MK8}/userdata.dat", "played")
    device.put(f"{saves}/{MK8}.work/userdata.dat", "newer, uncommitted")
    device.put(f"{saves}/{MK8}.work/stale.tmp", "stale")
    device.put(f"{saves}/{MK8}_device.work/rp00930052030f3abe7bb00000.dat", "newer device")
    assert device.run("restore", "peanuts", snap).returncode == 0, device.log()
    for folder in (f"{saves}/{MK8}", f"{saves}/{MK8}_device"):
        game = device.dev(folder)
        work = device.dev(folder + ".work")
        assert sorted(os.listdir(work)) == sorted(os.listdir(game)), (folder, os.listdir(work))
        for name in os.listdir(game):
            assert open(os.path.join(work, name)).read() == open(os.path.join(game, name)).read(), name
    assert open(device.dev(f"{saves}/{MK8}/userdata.dat")).read() == "mk8 save"
    assert open(device.dev(f"{saves}/{MK8}.work/userdata.dat")).read() == "mk8 save"
    assert re.search(r" work peanuts refreshed 2 \.work folders from the restored saves$", device.log(), re.M)
    assert not [n for n in os.listdir(device.dev(saves)) if ".work." in n], os.listdir(device.dev(saves))
    # The .work from before is in the pre-restore snapshot, which never has a .lock either.
    pre = [s for s in device.snaps("peanuts") if s.endswith("-prerestore")][0]
    with tarfile.open(device.dev(f"{DEST}/peanuts/{pre}.tar.gz")) as t:
        assert t.extractfile(f"{saves[1:]}/{MK8}.work/stale.tmp").read() == b"stale"
        assert not [m for m in t.getnames() if m.endswith(".lock")]
    # The other game, not in the snapshot, and its .work are left alone.
    assert open(device.dev(f"{saves}/{WONDER}.work/game_data.sav")).read() == "wonder save"


def test_other_emulators_keep_their_work_folders(device):
    """Only @nxnative_saves emulators get the .work refresh."""
    saves = "/data/media/0/Other/saves"
    device.conf(f'SETTLE=0\nENABLED=other\nEMU_other="com.example.other|{saves}|-"\nGAMES_other=_shared\n')
    device.put(f"{saves}/{MK8}/a.sav", "a")
    device.put(f"{saves}/{MK8}.work/a.sav", "a")
    device.run("now")
    snap = device.snaps("other")[0]
    device.put(f"{saves}/{MK8}.work/mine.sav", "mine")
    device.put(f"{saves}/{MK8}/a.sav", "changed")
    assert device.run("restore", "other", snap).returncode == 0, device.log()
    # A plain restore: files added since stay; the folder isn't replaced.
    assert open(device.dev(f"{saves}/{MK8}.work/mine.sav")).read() == "mine"
    assert " work other " not in device.log()


def test_example_enables_peanuts_and_banana_but_not_asterwake(device):
    text = open(os.path.join(device.here, "savescript.conf.example")).read()
    enabled = re.search(r"^ENABLED=(.*)$", text, re.M).group(1).split(",")
    assert "peanuts" in enabled and "bananative" in enabled
    assert "asterwake" not in enabled
    assert f'EMU_peanuts="{PN_PKG}|@nxnative_saves|-"' in text
    assert f'EMU_bananative="{BN_PKG}|@nxnative_saves|-"' in text
    assert f'EMU_asterwake="{AW_PKG}|@nxnative_saves|-"' in text
    assert re.search(r"^# new emulators off in 0\.1\.10: asterwake$", text, re.M)
