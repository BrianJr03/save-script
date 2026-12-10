"""Allowed save folders (#47): a save or state path must be in internal storage, on an SD
card, or in that emulator's own private folder, after links are resolved. Anything else is
logged as "error <emu> path not allowed <path>" and skipped, for backup and restore."""
import os
import re

import pytest

PKG = "com.example.emu"


def conf(device, path):
    device.conf(f'SETTLE=0\nENABLED=emu\nEMU_emu="{PKG}|{path}|-"\nGAMES_emu=_shared\n')


def refused(device, path):
    return re.search(rf" error emu path not allowed {re.escape(path)}$", device.log(), re.M)


ALLOWED = {
    "sdcard": ("/sdcard/Emu/saves", "/data/media/0/Emu/saves"),
    "internal": ("/data/media/0/Emu/saves", "/data/media/0/Emu/saves"),
    "sd_card": ("/storage/3A0D-5000/Emu/saves", "/storage/3A0D-5000/Emu/saves"),
    "own_private_folder": (f"/data/data/{PKG}/files/saves", f"/data/data/{PKG}/files/saves"),
}


@pytest.mark.parametrize("case", sorted(ALLOWED))
def test_allowed_folders_are_backed_up(device, case):
    path, real = ALLOWED[case]
    device.put(f"{real}/a.sav", "a")
    conf(device, path)
    assert device.run("now").returncode == 0, device.log()
    assert device.archive_names("emu", device.snaps("emu")[0]) == [f"{real[1:]}/a.sav"]
    assert "not allowed" not in device.log()


REFUSED = {
    "other_package": ("/data/data/com.other.app/files", "/data/data/com.other.app/files"),
    "system": ("/data/system", "/data/system"),
    "runtime_folder": ("/data/local/tmp/savescript", "/data/local/tmp/savescript"),
    "other_user": ("/storage/emulated/10/Emu", "/storage/emulated/10/Emu"),
    "dotdot": ("/data/media/0/Emu/../../system", "/data/system"),
    "root_itself": ("/data/media/0", "/data/media/0"),
}


@pytest.mark.parametrize("case", sorted(REFUSED))
def test_other_places_are_refused(device, case):
    path, real = REFUSED[case]
    device.put(f"{real}/secret", "s")
    device.put("/data/media/0/Emu/a.sav", "a")
    conf(device, path)
    device.run("now")
    assert refused(device, path), device.log()
    assert device.snaps("emu") == []
    device.run("report")
    assert f"  saves error path not allowed {path}" in device.report()


@pytest.mark.parametrize("target", ["/data/system", "/data/data/com.other.app/files"])
def test_a_link_out_of_the_allowed_folders_is_refused(device, target):
    device.put(f"{target}/secret", "s")
    os.makedirs(device.dev("/data/media/0/Emu"))
    os.symlink(device.dev(target), device.dev("/data/media/0/Emu/saves"))
    conf(device, "/sdcard/Emu/saves")
    device.run("now")
    assert refused(device, "/sdcard/Emu/saves"), device.log()
    assert device.snaps("emu") == []


def test_a_link_higher_up_out_of_the_allowed_folders_is_refused(device):
    device.put("/data/system/Emu/saves/secret", "s")
    os.symlink(device.dev("/data/system/Emu"), device.dev("/data/media/0/Emu"))
    conf(device, "/sdcard/Emu/saves")
    device.run("now")
    assert refused(device, "/sdcard/Emu/saves"), device.log()
    assert device.snaps("emu") == []


def test_a_dangling_link_is_refused(device):
    os.makedirs(device.dev("/data/media/0/Emu"))
    os.symlink("/nowhere/at/all", device.dev("/data/media/0/Emu/saves"))
    conf(device, "/sdcard/Emu/saves")
    device.run("now")
    assert refused(device, "/sdcard/Emu/saves"), device.log()


def test_a_link_that_stays_inside_is_fine(device):
    device.put("/data/media/0/Real/saves/a.sav", "a")
    os.symlink(device.dev("/data/media/0/Real"), device.dev("/data/media/0/Emu"))
    conf(device, "/sdcard/Emu/saves")
    assert device.run("now").returncode == 0, device.log()
    assert "not allowed" not in device.log() and len(device.snaps("emu")) == 1


def test_restore_never_writes_to_a_folder_not_allowed(device):
    device.put("/data/media/0/Emu/saves/a.sav", "a")
    conf(device, "/sdcard/Emu/saves")
    device.run("now")
    snap = device.snaps("emu")[0]
    # The config is changed to point at a system folder.
    device.put("/data/system/a.sav", "system")
    conf(device, "/data/system")
    r = device.run("restore", "emu", snap)
    assert r.returncode == 1
    assert refused(device, "/data/system"), device.log()
    assert "no save folders configured" in device.status()["state"]
    assert open(device.dev("/data/system/a.sav")).read() == "system"
    assert not [c for c in device.shim_calls() if c.startswith("am ")], "the emulator must not be stopped"
