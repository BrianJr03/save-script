"""Pre-restore and pre-move snapshots of PC apps (games=*) take every save folder, also one
that holds only empty folders. Seen on the Thor (2026-12-10): GameNative's
Documents/Rockstar Games/GTA IV held only an empty "User Music", so the archive had
folder members there but the manifest no file, and restoring the -premove snapshot failed
with "unsafe snapshot". The layout below is that archive's, with made-up file contents."""
import io
import os
import re
import tarfile

from test_pc import DEST, GN_PKG, XUSER, gamehub, gamenative, gn_c
from test_pc_move import conf, move, snap
from test_pc_restore import get_bytes, put_bytes

GTA4 = "xuser-CUSTOM_GAME_1926969960"
DOCS_GTA4 = f"{gn_c(GTA4)}/{XUSER}/Documents/Rockstar Games/GTA IV"
SLOT = f"{gn_c(GTA4)}/{XUSER}/AppData/Roaming/Goldberg SocialClub Emu Saves/GTA IV/0F74F4C4/SGTA400"
EDEN = f"{gn_c('xuser-CUSTOM_GAME_351584540')}/{XUSER}/AppData/Roaming/eden"
BAL_GN = f"{gn_c('xuser-STEAM_2379780')}/{XUSER}/AppData/Roaming/Balatro"


def layout(device):
    gamehub(device)
    gamenative(device)
    os.makedirs(device.dev(f"{DOCS_GTA4}/User Music"))
    put_bytes(device, SLOT, b"slot")
    put_bytes(device, f"{EDEN}/nand/system/save/8000000000000010/su/avators/profiles.dat", b"p")
    os.makedirs(device.dev(f"{EDEN}/keys"))
    conf(device, "", f"xuser-STEAM_2379780:AppData/Roaming/Balatro")


def test_a_premove_snapshot_with_an_empty_save_folder_restores(device):
    layout(device)
    conf(device, "virtual_containers/7281:AppData/Roaming/Balatro", "xuser-STEAM_2379780:AppData/Roaming/Balatro")
    assert device.run("now").returncode == 0, device.log()
    s = snap(device, "gamehub_lite")
    r = move(device, "gamehub_lite", s, "virtual_containers/7281:AppData/Roaming/Balatro", "gamenative",
             "xuser-STEAM_2379780")
    assert r.returncode == 0, device.log()
    pre = [x for x in device.snaps("gamenative") if x.endswith("-premove")][0]
    with tarfile.open(device.dev(f"{DEST}/gamenative/{pre}.tar.gz")) as t:
        names = t.getnames()
    assert any(n.rstrip("/").endswith("Documents/Rockstar Games/GTA IV/User Music") for n in names), names
    r = device.run("restore", "gamenative", pre)
    assert r.returncode == 0, device.log()
    assert get_bytes(device, f"{BAL_GN}/1/save.jkr") == b"balatro gn"
    assert os.path.isdir(device.dev(f"{DOCS_GTA4}/User Music"))
    assert get_bytes(device, SLOT) == b"slot"


def test_a_prerestore_snapshot_with_an_empty_save_folder_restores(device):
    layout(device)
    assert device.run("now").returncode == 0, device.log()
    s = snap(device, "gamenative")
    put_bytes(device, f"{BAL_GN}/1/save.jkr", b"edited")
    assert device.run("restore", "gamenative", s).returncode == 0, device.log()
    pre = [x for x in device.snaps("gamenative") if x.endswith("-prerestore")][0]
    assert device.run("restore", "gamenative", pre).returncode == 0, device.log()
    assert get_bytes(device, f"{BAL_GN}/1/save.jkr") == b"edited"


def test_an_empty_save_folder_that_is_gone_is_not_made_again(device):
    """Empty folders are skipped: restoring one that is gone now makes nothing."""
    layout(device)
    conf(device, "virtual_containers/7281:AppData/Roaming/Balatro", "xuser-STEAM_2379780:AppData/Roaming/Balatro")
    assert device.run("now").returncode == 0
    s = snap(device, "gamehub_lite")
    assert move(device, "gamehub_lite", s, "virtual_containers/7281:AppData/Roaming/Balatro", "gamenative",
                "xuser-STEAM_2379780").returncode == 0
    pre = [x for x in device.snaps("gamenative") if x.endswith("-premove")][0]
    os.rmdir(device.dev(f"{DOCS_GTA4}/User Music"))
    os.rmdir(device.dev(DOCS_GTA4))
    assert device.run("restore", "gamenative", pre).returncode == 0, device.log()
    assert not os.path.exists(device.dev(DOCS_GTA4))


def forged(device, members, files):
    """A gamenative snapshot: folder members (no data) and files (in the manifest)."""
    d = device.dev(f"{DEST}/gamenative")
    os.makedirs(d, exist_ok=True)
    with tarfile.open(f"{d}/2026-12-10_120000.tar.gz", "w:gz") as t:
        for name in members:
            info = tarfile.TarInfo(name[1:])
            info.type = tarfile.DIRTYPE
            t.addfile(info)
        for name, data in files.items():
            info = tarfile.TarInfo(name[1:])
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    manifest = "".join(f"{len(data)}\t1765000000\t-\t0\t0\t600\t{p[1:]}\n" for p, data in files.items())
    with open(f"{d}/2026-12-10_120000.meta", "w") as f:
        f.write("id=2026-12-10_120000\nemu=gamenative\ntime=1765000000\nformat=tgz\nstates=0\nversion=-\n"
                f"reason=manual\nmanifest:\n{manifest}")


def test_an_empty_folder_outside_the_save_folders_is_dropped_not_made(device):
    layout(device)
    outside = f"{gn_c(GTA4)}/windows/system32/evil"
    forged(device, [outside], {f"{BAL_GN}/1/save.jkr": b"forged"})
    r = device.run("restore", "gamenative", "2026-12-10_120000")
    assert r.returncode == 0, device.log()
    assert get_bytes(device, f"{BAL_GN}/1/save.jkr") == b"forged"
    assert not os.path.exists(device.dev(outside))


def test_a_file_outside_the_save_folders_still_refuses_and_the_log_names_it(device):
    layout(device)
    evil = f"{gn_c(GTA4)}/windows/system32/evil.dll"
    forged(device, [], {f"{BAL_GN}/1/save.jkr": b"forged", evil: b"x"})
    r = device.run("restore", "gamenative", "2026-12-10_120000")
    assert r.returncode == 1
    line = device.log_lines()[-1]
    assert re.search(r" error gamenative unsafe snapshot \(files in no save folder: .*/windows/system32\)$", line), line
    assert get_bytes(device, f"{BAL_GN}/1/save.jkr") == b"balatro gn"


def test_a_folder_outside_with_a_file_inside_still_refuses(device):
    """A file there not named in the manifest: refused by name or by the tree check."""
    layout(device)
    outside = f"{gn_c(GTA4)}/windows"
    d = device.dev(f"{DEST}/gamenative")
    forged(device, [outside], {f"{BAL_GN}/1/save.jkr": b"forged"})
    # Add an unlisted file inside the outside folder.
    path = f"{d}/2026-12-10_120000.tar.gz"
    with tarfile.open(path) as t:
        members = [(m, t.extractfile(m).read() if m.isfile() else None) for m in t.getmembers()]
    with tarfile.open(path, "w:gz") as t:
        for m, data in members:
            t.addfile(m, io.BytesIO(data) if data is not None else None)
        info = tarfile.TarInfo(f"{outside[1:]}/evil.dll")
        info.size = 1
        t.addfile(info, io.BytesIO(b"x"))
    r = device.run("restore", "gamenative", "2026-12-10_120000")
    assert r.returncode == 1
    assert " error gamenative unsafe snapshot (" in device.log_lines()[-1]
    assert not os.path.exists(device.dev(f"{outside}/evil.dll"))
    assert get_bytes(device, f"{BAL_GN}/1/save.jkr") == b"balatro gn"
