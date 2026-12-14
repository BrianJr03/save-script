"""Export a snapshot on one device and import it on another (#78). Two fake devices, A and B."""
import gzip
import io
import os
import shutil
import tarfile

import pytest

from harness import Device
from test_games import VERSION
from test_pc import GH_PKG, STEAM_U, gh_c

DEST = "/data/media/0/SaveBackups"
EXPORT_DIR = "/data/media/0/Download/SaveScript-export"
EDEN_PKG = "dev.eden.eden_emulator"
NIGHTLY_PKG = "dev.eden.eden_emulator.nightly"
ZERO16 = "0000000000000000"
UID_A = "0123456789ABCDEF0011223344556677"
UID_B = "FEDCBA98765432100A0B0C0D0E0F1011"
UID_C = "11111111111111112222222222222222"
TID = "0100F2C0115B6000"
OTHER_TID = "0100000000010000"


def eden_save(pkg):
    return f"/data/media/0/Android/data/{pkg}/files/nand/user/save"


EDEN_LINE = f'EMU_eden="{EDEN_PKG}|{eden_save(EDEN_PKG)}|-"\n'
NIGHTLY_LINE = f'EMU_eden_nightly="{NIGHTLY_PKG}|{eden_save(NIGHTLY_PKG)}|-"\n'
EDEN_CONF = f'SETTLE=0\nENABLED=eden,eden_nightly\n{EDEN_LINE}{NIGHTLY_LINE}GAMES_eden="{TID}"\nGAMES_eden_nightly="{TID}"\n'
NIGHTLY_CONF = f'SETTLE=0\nENABLED=eden_nightly\n{NIGHTLY_LINE}GAMES_eden_nightly="{TID}"\n'
FAKE_CONF = ('DEST=/sdcard/SaveBackups\nSETTLE=0\nENABLED=fake\n'
             'EMU_fake="com.example.fake|/sdcard/Fake/saves|-"\nGAMES_fake="_shared"\n')
GN_PKG = "app.gamenative"
PC_CONF = (f'SETTLE=0\nENABLED=gamehub_lite,gamenative\n'
           f'EMU_gamehub_lite="{GH_PKG}|@wine_saves|-"\nEMU_gamenative="{GN_PKG}|@wine_saves|-"\n'
           f'GAMES_gamehub_lite="virtual_containers/7281:AppData/Roaming/Balatro"\nGAMES_gamenative=""\n')


def profiles_dat(device, pkg, users):
    """yuzu's profiles.dat: 16 header bytes, 8 entries of 0xC8 (uuid, uuid2, time, name at 0x28)."""
    data = bytearray(0x650)
    for i, (uid, name) in enumerate(users):
        p = 16 + i * 200
        hi, lo = int(uid[:16], 16), int(uid[16:], 16)
        data[p:p + 16] = lo.to_bytes(8, "little") + hi.to_bytes(8, "little")
        raw = name.encode()
        data[p + 40:p + 40 + len(raw)] = raw
    host = device.dev(f"/data/media/0/Android/data/{pkg}/files/nand/system/save/8000000000000010/su/avators/profiles.dat")
    os.makedirs(os.path.dirname(host), exist_ok=True)
    with open(host, "wb") as f:
        f.write(bytes(data))


def device_at(tmp_path, name, conf):
    d = Device(tmp_path / name)
    d.conf(conf)
    return d


def only_snap(device, emu):
    s = [x for x in device.snaps(emu) if not x.endswith(("-prerestore", "-premove"))]
    assert len(s) == 1, (s, device.log())
    return s[0]


def result(device):
    text = device.read(os.path.join(device.here, "savescript_transfer.txt"))
    return [line.split("\t") for line in text.splitlines()]


def records(device, kind):
    return [r[1:] for r in result(device) if r[0] == kind]


def error(device):
    e = records(device, "ERROR")
    return e[0][0] if e else None


def export(device, emu):
    sid = only_snap(device, emu)
    r = device.run("export", emu, sid)
    assert r.returncode == 0, (device.log(), result(device))
    name = f"{emu}_{sid}.savescript.tar"
    assert records(device, "FILE") == [[f"/sdcard/Download/SaveScript-export/{name}",
                                        str(os.path.getsize(device.dev(f"{EXPORT_DIR}/{name}")))]]
    return sid, device.dev(f"{EXPORT_DIR}/{name}")


def carry(src_file, device):
    """The user copies the export file into the other device's Download folder."""
    dst = device.dev("/data/media/0/Download/" + os.path.basename(src_file))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy(src_file, dst)
    return "/sdcard/Download/" + os.path.basename(src_file)


def host_of(device, path):
    return device.dev(path.replace("/sdcard", "/data/media/0", 1))


def files_under(device, path):
    out = {}
    root = device.dev(path)
    for d, _, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = fh.read()
    return out


def repack(path, header=None, files_fn=None):
    """Rewrites export file 'path' with another header and/or other members."""
    with tarfile.open(path) as t:
        files = {m.name: t.extractfile(m).read() for m in t.getmembers()}
    if header:
        files["savescript_export.txt"] = header(files["savescript_export.txt"].decode()).encode()
    if files_fn:
        files_fn(files)
    os.remove(path)
    with tarfile.open(path, "w", format=tarfile.USTAR_FORMAT) as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))


# ---- Eden on A, Eden Nightly on B ----

@pytest.fixture
def eden_a(tmp_path):
    a = device_at(tmp_path, "a", EDEN_CONF)
    a.put(f"{eden_save(EDEN_PKG)}/{ZERO16}/{UID_A}/{TID}/save.bin", "smash save A")
    a.put(f"{eden_save(EDEN_PKG)}/{ZERO16}/{UID_A}/{TID}/sub/extra.bin", "extra")
    a.version(EDEN_PKG, "0.0.4")
    assert a.run("now", "eden").returncode == 0, a.log()
    return a


@pytest.fixture
def nightly_b(tmp_path):
    b = device_at(tmp_path, "b", NIGHTLY_CONF)
    b.put(f"{eden_save(NIGHTLY_PKG)}/{ZERO16}/{UID_B}/{OTHER_TID}/other.bin", "b's own game")
    return b


def test_export_file_holds_header_snapshot_and_meta(eden_a):
    sid, path = export(eden_a, "eden")
    with tarfile.open(path) as t:
        assert sorted(t.getnames()) == sorted(["savescript_export.txt", f"{sid}.tar.gz", f"{sid}.meta"])
        hdr = t.extractfile("savescript_export.txt").read().decode().splitlines()
    rows = {line.split("\t")[0]: line.split("\t")[1:] for line in hdr}
    assert rows["EXPORT"][:2] == ["1", VERSION]
    assert rows["EMU"] == ["eden", EDEN_PKG, "0.0.4"]
    assert rows["SNAPSHOT"] == [sid, str(os.path.getsize(eden_a.dev(f"{DEST}/eden/{sid}.tar.gz")))]
    assert rows["SPEC"] == [eden_save(EDEN_PKG), "-"]
    assert result(eden_a)[0][3:] == ["export", "done"]
    assert not [n for n in os.listdir(eden_a.dev(EXPORT_DIR)) if n.startswith(".")]
    # Exporting again overwrites the file.
    assert eden_a.run("export", "eden", sid).returncode == 0
    assert os.listdir(eden_a.dev(EXPORT_DIR)) == [os.path.basename(path)]


def test_eden_to_nightly_rewrites_package_and_profile_then_restores(eden_a, nightly_b):
    sid, path = export(eden_a, "eden")
    f = carry(path, nightly_b)
    r = nightly_b.run("import", f, "as=eden_nightly")
    assert r.returncode == 0, (nightly_b.log(), result(nightly_b))
    nid = f"{sid}-imported"
    lines = result(nightly_b)
    assert lines[0][3:] == ["import", "done"] and lines[1] == ["FILE", f]
    assert records(nightly_b, "NEW") == [["eden_nightly", nid]]
    assert records(nightly_b, "TARGET") == [["eden_nightly", "ok"]]
    assert records(nightly_b, "PROFILE") == [[UID_B, "-"]]
    assert records(nightly_b, "GAME") == [[TID, "-"]]
    assert records(nightly_b, "SRC")[0][:3] == ["eden", EDEN_PKG, sid]
    fields, manifest = nightly_b.meta("eden_nightly", nid)
    assert fields["reason"] == "imported" and fields["emu"] == "eden_nightly" and fields["package"] == NIGHTLY_PKG
    assert fields["id"] == nid and fields["import"] == f"eden {EDEN_PKG} {sid} {VERSION}"
    want = f"{eden_save(NIGHTLY_PKG)[1:]}/{ZERO16}/{UID_B}/{TID}"
    assert sorted(m[6] for m in manifest) == [f"{want}/save.bin", f"{want}/sub/extra.bin"]
    assert nightly_b.archive_names("eden_nightly", nid) == [f"{want}/save.bin", f"{want}/sub/extra.bin"]
    assert fields["bytes"] == str(os.path.getsize(nightly_b.dev(f"{DEST}/eden_nightly/{nid}.tar.gz")))
    # Import never restores.
    assert not os.path.exists(nightly_b.dev(f"/{want}"))
    assert not any(c.startswith(("am ", "chown ")) for c in nightly_b.shim_calls() if not c.startswith("chown 0:0 "))
    r = nightly_b.run("restore", "eden_nightly", nid)
    assert r.returncode == 0, nightly_b.log()
    assert nightly_b.read(nightly_b.dev(f"/{want}/save.bin")) == "smash save A"
    assert nightly_b.read(nightly_b.dev(f"/{want}/sub/extra.bin")) == "extra"
    assert nightly_b.read(nightly_b.dev(f"{eden_save(NIGHTLY_PKG)}/{ZERO16}/{UID_B}/{OTHER_TID}/other.bin")) == "b's own game"
    assert not os.path.exists(nightly_b.dev(f"{eden_save(NIGHTLY_PKG)}/{ZERO16}/{UID_A}"))


def test_without_as_it_asks_for_the_related_app(eden_a, nightly_b):
    sid, path = export(eden_a, "eden")
    f = carry(path, nightly_b)
    r = nightly_b.run("import", f, "plan")
    assert r.returncode == 1
    assert result(nightly_b)[0][4] == "plan" and error(nightly_b) == "needs-as"
    assert records(nightly_b, "TARGET") == [["eden", "refused"], ["eden_nightly", "needs-as"]] or \
        records(nightly_b, "TARGET") == [["eden_nightly", "needs-as"]]
    assert records(nightly_b, "SRC") and records(nightly_b, "GAME") == [[TID, "-"]]
    r = nightly_b.run("import", f)
    assert r.returncode == 1 and result(nightly_b)[0][4] == "failed"
    assert nightly_b.snaps("eden_nightly") == []


def test_several_profiles_plan_lists_them_and_a_run_needs_one(eden_a, nightly_b):
    nightly_b.put(f"{eden_save(NIGHTLY_PKG)}/{ZERO16}/{UID_C}/{OTHER_TID}/x.bin", "c")
    profiles_dat(nightly_b, NIGHTLY_PKG, [(UID_B, "Brian"), (UID_C, "Guest")])
    sid, path = export(eden_a, "eden")
    f = carry(path, nightly_b)
    r = nightly_b.run("import", f, "plan", "as=eden_nightly")
    assert r.returncode == 1
    assert result(nightly_b)[0][4] == "plan" and error(nightly_b) == "needs-profile"
    assert records(nightly_b, "PROFILE") == sorted([[UID_B, "Brian"], [UID_C, "Guest"]])
    assert records(nightly_b, "TARGET") == [["eden_nightly", "ok"]] and records(nightly_b, "GAME") == [[TID, "-"]]
    assert nightly_b.run("import", f, "as=eden_nightly").returncode == 1 and error(nightly_b) == "needs-profile"
    assert nightly_b.run("import", f, "as=eden_nightly", "profile=" + UID_A).returncode == 1
    assert error(nightly_b) == "bad-profile"
    r = nightly_b.run("import", f, "as=eden_nightly", "profile=" + UID_C.lower())
    assert r.returncode == 0, (nightly_b.log(), result(nightly_b))
    _, manifest = nightly_b.meta("eden_nightly", f"{sid}-imported")
    assert manifest and all(f"/{UID_C}/{TID}/" in m[6] for m in manifest)


def test_a_profile_only_in_profiles_dat_counts(eden_a, tmp_path):
    b = device_at(tmp_path, "b", EDEN_CONF)
    profiles_dat(b, EDEN_PKG, [(UID_B, "Zoë")])
    sid, path = export(eden_a, "eden")
    r = b.run("import", carry(path, b))
    assert r.returncode == 0, (b.log(), result(b))
    assert records(b, "PROFILE") == [[UID_B, "Zoë"]]
    _, manifest = b.meta("eden", f"{sid}-imported")
    assert manifest and all(f"/{UID_B}/" in m[6] for m in manifest)


THOR_UID = "08C5103E910BEEBD07E2CF83793323AB"
THOR_STRAY = "BD07E2CF83793323AB00000000000000"


def test_thor_profiles_dat_decodes_and_a_stray_folder_is_ignored(eden_a, tmp_path):
    """The Thor's Eden Nightly (read-only adb check, 2026-12-11): profiles.dat entry 0 is
    ab 23 33 79 83 cf e2 07 bd ee 0b 91 3e 10 c5 08, name "Eden", and the save folder has
    that profile's folder plus a stray one."""
    b = device_at(tmp_path, "b", NIGHTLY_CONF)
    for uid in (THOR_UID, THOR_STRAY):
        b.put(f"{eden_save(NIGHTLY_PKG)}/{ZERO16}/{uid}/{OTHER_TID}/x.bin", "b")
    data = bytearray(0x650)
    data[16:32] = bytes.fromhex("ab23337983cfe207bdee0b913e10c508")
    data[16 + 40:16 + 44] = b"Eden"
    host = b.dev(f"/data/media/0/Android/data/{NIGHTLY_PKG}/files/nand/system/save/8000000000000010/su/avators/profiles.dat")
    os.makedirs(os.path.dirname(host), exist_ok=True)
    with open(host, "wb") as f:
        f.write(bytes(data))
    sid, path = export(eden_a, "eden")
    r = b.run("import", carry(path, b), "as=eden_nightly")
    assert r.returncode == 0, (b.log(), result(b))
    assert records(b, "PROFILE") == [[THOR_UID, "Eden"]]
    _, manifest = b.meta("eden_nightly", f"{sid}-imported")
    assert manifest and all(f"/{THOR_UID}/{TID}/" in m[6] for m in manifest)


def test_no_profile_is_refused(eden_a, tmp_path):
    b = device_at(tmp_path, "b", EDEN_CONF)
    sid, path = export(eden_a, "eden")
    r = b.run("import", carry(path, b))
    assert r.returncode == 1 and error(b) == "no-profile"
    assert b.snaps("eden") == []


def test_same_app_and_profile_keeps_the_archive_as_is(eden_a, tmp_path):
    b = device_at(tmp_path, "b", EDEN_CONF)
    b.put(f"{eden_save(EDEN_PKG)}/{ZERO16}/{UID_A}/{OTHER_TID}/x.bin", "b")
    sid, path = export(eden_a, "eden")
    f = "/storage/emulated/0/Download/" + os.path.basename(carry(path, b))
    r = b.run("import", f)
    assert r.returncode == 0, (b.log(), result(b))
    with open(eden_a.dev(f"{DEST}/eden/{sid}.tar.gz"), "rb") as fa, \
            open(b.dev(f"{DEST}/eden/{sid}-imported.tar.gz"), "rb") as fb:
        assert fa.read() == fb.read()
    assert "rewrite=0" in b.log()


# ---- the plan, ids, refusals ----

@pytest.fixture
def fake_a(tmp_path):
    a = device_at(tmp_path, "a", FAKE_CONF)
    a.put("/data/media/0/Fake/saves/game.srm", "from a")
    assert a.run("now").returncode == 0, a.log()
    return a


@pytest.fixture
def fake_b(tmp_path):
    b = device_at(tmp_path, "b", FAKE_CONF)
    b.put("/data/media/0/Fake/saves/game.srm", "b's live save")
    return b


def test_plan_changes_nothing(fake_a, fake_b):
    sid, path = export(fake_a, "fake")
    f = carry(path, fake_b)
    before = files_under(fake_b, "/data")
    r = fake_b.run("import", f, "plan")
    assert r.returncode == 0, (fake_b.log(), result(fake_b))
    assert result(fake_b)[0][3:] == ["import", "plan"]
    assert records(fake_b, "TARGET") == [["fake", "ok"]]
    assert records(fake_b, "GAME") == [["_shared", "-"]]
    assert records(fake_b, "NEW") == [] and error(fake_b) is None
    after = files_under(fake_b, "/data")
    for k in [k for k in after if "savescript_log" in k]:
        after.pop(k), before.pop(k, None)
    assert after == before
    assert fake_b.snaps("fake") == []


def test_import_never_restores_and_ids_stay_unique(fake_a, fake_b):
    sid, path = export(fake_a, "fake")
    f = carry(path, fake_b)
    assert fake_b.run("import", f).returncode == 0, fake_b.log()
    assert fake_b.read(fake_b.dev("/data/media/0/Fake/saves/game.srm")) == "b's live save"
    assert not any(c.startswith(("am ", "chown ")) for c in fake_b.shim_calls() if not c.startswith("chown 0:0 "))
    # The same file again: already there.
    r = fake_b.run("import", f)
    assert r.returncode == 1 and error(fake_b) == "exists"
    assert records(fake_b, "ERROR")[0][1] == f"already imported as {sid}-imported"
    # Another snapshot with the same id (another device's): -imported2, then -imported3.
    for n in (2, 3):
        m = fake_b.dev(f"{DEST}/fake/{sid}-imported{'' if n == 2 else 2}.meta")
        with open(m, "a") as fh:
            fh.write(f"1\t1\t-\t0\t0\t644\tdata/media/0/Fake/saves/other{n}\n")
        r = fake_b.run("import", f)
        assert r.returncode == 0, (fake_b.log(), result(fake_b))
        assert records(fake_b, "NEW") == [["fake", f"{sid}-imported{n}"]]
        assert fake_b.meta("fake", f"{sid}-imported{n}")[0]["reason"] == "imported"


def test_plan_finds_a_snapshot_already_imported(fake_a, fake_b):
    sid, path = export(fake_a, "fake")
    f = carry(path, fake_b)
    assert fake_b.run("import", f).returncode == 0, fake_b.log()
    before = files_under(fake_b, "/data/media/0")
    r = fake_b.run("import", f, "plan")
    assert r.returncode == 1
    lines = result(fake_b)
    assert lines[0][3:] == ["import", "plan"] and lines[1] == ["FILE", f]
    assert [r[0] for r in lines[2:]] == ["SRC", "TARGET", "GAME", "ERROR"]
    assert records(fake_b, "ERROR") == [["exists", f"already imported as {sid}-imported"]]
    after = files_under(fake_b, "/data/media/0")
    after.pop("savescript_status.txt", None), before.pop("savescript_status.txt", None)
    assert after == before


def test_an_imported_snapshot_exported_again_keeps_one_suffix(fake_a, fake_b, tmp_path):
    sid, path = export(fake_a, "fake")
    assert fake_b.run("import", carry(path, fake_b)).returncode == 0
    r = fake_b.run("export", "fake", f"{sid}-imported")
    assert r.returncode == 0, result(fake_b)
    c = device_at(tmp_path, "c", FAKE_CONF)
    r = c.run("import", carry(fake_b.dev(f"{EXPORT_DIR}/fake_{sid}-imported.savescript.tar"), c))
    assert r.returncode == 0, (c.log(), result(c))
    assert records(c, "NEW") == [["fake", f"{sid}-imported"]]


def test_imported_snapshot_restores_and_prune_keeps_it(fake_a, fake_b):
    sid, path = export(fake_a, "fake")
    assert fake_b.run("import", carry(path, fake_b)).returncode == 0
    r = fake_b.run("restore", "fake", f"{sid}-imported")
    assert r.returncode == 0, fake_b.log()
    assert fake_b.read(fake_b.dev("/data/media/0/Fake/saves/game.srm")) == "from a"
    assert len([s for s in fake_b.snaps("fake") if s.endswith("-prerestore")]) == 1
    fake_b.conf(FAKE_CONF + "KEEP=0\nKEEP_DAILY=0\n")
    assert fake_b.run("prune").returncode == 0
    assert f"{sid}-imported" in fake_b.snaps("fake")


def test_unrelated_app_is_refused(fake_a, tmp_path):
    b = device_at(tmp_path, "b", FAKE_CONF + EDEN_LINE)
    sid, path = export(fake_a, "fake")
    f = carry(path, b)
    r = b.run("import", f, "plan", "as=eden")
    assert r.returncode == 1 and error(b) == "app-mismatch"
    assert ["eden", "refused"] in records(b, "TARGET") and ["fake", "needs-as"] in records(b, "TARGET")
    assert records(b, "SRC") and records(b, "GAME") == [["_shared", "-"]]
    assert b.run("import", f, "as=nothere").returncode == 1 and error(b) == "no-target"
    assert b.snaps("eden") == []


def test_paths_that_differ_here_are_refused(fake_a, tmp_path):
    b = device_at(tmp_path, "b", FAKE_CONF.replace("/sdcard/Fake/saves", "/sdcard/Other/saves"))
    sid, path = export(fake_a, "fake")
    r = b.run("import", carry(path, b))
    assert r.returncode == 1 and error(b) == "paths-differ"
    assert b.snaps("fake") == []


def test_newer_format_and_bad_header_are_refused(fake_a, fake_b):
    sid, path = export(fake_a, "fake")
    f = carry(path, fake_b)
    repack(host_of(fake_b, f), header=lambda h: h.replace("EXPORT\t1\t", "EXPORT\t2\t"))
    assert fake_b.run("import", f).returncode == 1 and error(fake_b) == "newer-format"
    repack(host_of(fake_b, f), header=lambda h: h.replace("EXPORT\t2\t", "EXPORT\tx\t"))
    assert fake_b.run("import", f).returncode == 1 and error(fake_b) == "bad-header"
    assert fake_b.snaps("fake") == []


def test_tampered_or_odd_files_are_refused(fake_a, fake_b):
    sid, path = export(fake_a, "fake")
    f = carry(path, fake_b)
    original = open(host_of(fake_b, f), "rb").read()

    def swap(files):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as t:
            data = b"evil!!"
            info = tarfile.TarInfo("data/media/0/Fake/saves/game.srm")
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
        files[f"{sid}.tar.gz"] = gzip.compress(buf.getvalue())
        files["savescript_export.txt"] = "".join(
            f"SNAPSHOT\t{sid}\t{len(files[f'{sid}.tar.gz'])}\n" if line.startswith("SNAPSHOT") else line + "\n"
            for line in files["savescript_export.txt"].decode().splitlines()).encode()
    repack(host_of(fake_b, f), files_fn=swap)
    assert fake_b.run("import", f).returncode == 1 and error(fake_b) == "damaged", result(fake_b)

    with open(host_of(fake_b, f), "wb") as fh:
        fh.write(original)
    repack(host_of(fake_b, f), files_fn=lambda files: files.update({"extra.sh": b"echo hi"}))
    assert fake_b.run("import", f).returncode == 1 and error(fake_b) == "bad-file"

    with open(host_of(fake_b, f), "wb") as fh:
        fh.write(original)
    repack(host_of(fake_b, f), files_fn=lambda files: files.update({f"{sid}.tar.gz": files[f"{sid}.tar.gz"][:-5]}))
    assert fake_b.run("import", f).returncode == 1 and error(fake_b) == "bad-file"
    assert fake_b.snaps("fake") == []


def test_file_outside_shared_storage_or_missing(fake_b):
    fake_b.put("/data/local/tmp/x.savescript.tar", "x")
    assert fake_b.run("import", "/data/local/tmp/x.savescript.tar").returncode == 1 and error(fake_b) == "bad-file"
    assert records(fake_b, "FILE") == [["/data/local/tmp/x.savescript.tar"]]
    assert fake_b.run("import", "/sdcard/Download/none.savescript.tar").returncode == 1 and error(fake_b) == "not-found"
    fake_b.put("/data/media/0/Download/x.txt", "x")
    assert fake_b.run("import", "/sdcard/Download/x.txt").returncode == 1 and error(fake_b) == "bad-file"
    assert fake_b.run("import").returncode == 2 and error(fake_b) == "bad-args"


def test_request_files_and_no_space(fake_a, fake_b):
    sid = only_snap(fake_a, "fake")
    with open(os.path.join(fake_a.here, "savescript_export_request.txt"), "w") as fh:
        fh.write(f"SRC\tfake\t{sid}\r\n")
    assert fake_a.run("export", "request").returncode == 0, fake_a.log()
    f = carry(fake_a.dev(f"{EXPORT_DIR}/fake_{sid}.savescript.tar"), fake_b)
    with open(os.path.join(fake_b.here, "savescript_import_request.txt"), "w") as rq:
        rq.write(f"FILE\t{f}\r\nAS\tfake\r\nNEWTHING\tx\r\n")
    assert fake_b.run("import", "request", "plan").returncode == 0, result(fake_b)
    assert result(fake_b)[0][4] == "plan" and records(fake_b, "FILE") == [[f]]
    fake_b.shim("df", 'echo "Filesystem 1K-blocks Used Available Use% Mounted on"; echo "/dev/x 100 99 1 99% /data"\n')
    assert fake_b.run("import", "request").returncode == 1 and error(fake_b) == "no-space"
    assert fake_b.snaps("fake") == []
    fake_a.shim("df", 'echo "Filesystem 1K-blocks Used Available Use% Mounted on"; echo "/dev/x 100 99 1 99% /data"\n')
    assert fake_a.run("export", "fake", sid).returncode == 1 and error(fake_a) == "no-space"
    assert fake_a.run("export", "fake", "nope").returncode == 1 and error(fake_a) == "not-found"


BIG = 3000000000


def big_wc(device, size):
    """A wc -c that reports BIG bytes for any input of exactly size bytes (a snapshot over 2 GB)."""
    real = shutil.which("wc")
    device.shim("wc", f'[ "$*" = -c ] || exec "{real}" "$@"\n'
                      f'n=$("{real}" -c | tr -d " ")\n'
                      f'[ "$n" = {size} ] && n={BIG}\n'
                      f'echo "$n"\n')


def test_room_check_over_2gb(fake_a, fake_b):
    # mksh has 32-bit integers: the room check must not overflow on a size over 2 GB (#99).
    sid = only_snap(fake_a, "fake")
    size = os.path.getsize(fake_a.dev(f"{DEST}/fake/{sid}.tar.gz"))
    big_wc(fake_a, size)
    need_kb = BIG // 1024 + 256
    fake_a.free_kb(need_kb - 1000)
    assert fake_a.run("export", "fake", sid).returncode == 1 and error(fake_a) == "no-space"
    fake_a.free_kb(need_kb + 1000)
    assert fake_a.run("export", "fake", sid).returncode == 0, result(fake_a)
    assert records(fake_a, "FILE")
    f = carry(fake_a.dev(f"{EXPORT_DIR}/fake_{sid}.savescript.tar"), fake_b)
    big_wc(fake_b, size)
    fake_b.free_kb(2 * need_kb - 1000)
    assert fake_b.run("import", f).returncode == 1 and error(fake_b) == "no-space"
    assert fake_b.snaps("fake") == []
    fake_b.free_kb(2 * need_kb + 1000)
    assert fake_b.run("import", f).returncode == 0, result(fake_b)
    assert len(fake_b.snaps("fake")) == 1


# ---- PC ----

@pytest.fixture
def pc_a(tmp_path):
    a = device_at(tmp_path, "a", PC_CONF)
    a.put(f"{gh_c('virtual_containers/7281')}/{STEAM_U}/AppData/Roaming/Balatro/1/save.jkr", "balatro a")
    assert a.run("now").returncode == 0, a.log()
    return a


def test_pc_import_and_restore_needs_move_without_the_container(pc_a, tmp_path):
    b = device_at(tmp_path, "b", PC_CONF)
    os.makedirs(b.dev(f"{gh_c('containers/0')}/{STEAM_U}"))
    sid, path = export(pc_a, "gamehub_lite")
    f = carry(path, b)
    r = b.run("import", f, "as=gamenative")
    assert r.returncode == 1 and error(b) == "app-mismatch"
    r = b.run("import", f)
    assert r.returncode == 0, (b.log(), result(b))
    assert records(b, "GAME") == [["virtual_containers/7281:AppData/Roaming/Balatro", "Balatro"]]
    assert b.meta("gamehub_lite", f"{sid}-imported")[0]["reason"] == "imported"
    r = b.run("restore", "gamehub_lite", f"{sid}-imported")
    assert r.returncode == 1
    assert b.status()["state"] == ("restore failed: needs-move: the container of "
                                   "virtual_containers/7281:AppData/Roaming/Balatro is gone "
                                   "(virtual_containers/7281), nothing changed")
    assert "error gamehub_lite needs-move: the container of" in b.log()


def test_pc_import_restores_when_the_container_is_there(pc_a, tmp_path):
    b = device_at(tmp_path, "b", PC_CONF)
    os.makedirs(b.dev(f"{gh_c('virtual_containers/7281')}/{STEAM_U}"))
    sid, path = export(pc_a, "gamehub_lite")
    assert b.run("import", carry(path, b)).returncode == 0, result(b)
    r = b.run("restore", "gamehub_lite", f"{sid}-imported")
    assert r.returncode == 0, b.log()
    assert b.read(b.dev(f"{gh_c('virtual_containers/7281')}/{STEAM_U}/AppData/Roaming/Balatro/1/save.jkr")) == "balatro a"
