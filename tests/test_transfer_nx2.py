"""Import between the Switch 2 ports Banana Native and Asterwake (#105). Peanuts Native
(Switch 1) and any other @nxnative_saves app only take their own saves. The files are the
ones both apps keep for DK Bananza on the user's Thor."""
import os
import re
import shutil

import pytest

from test_transfer import carry, device_at, error, export, records, result

BN_PKG = "dev.bananative.android"
AW_PKG = "dev.asterwake.android"
PN_PKG = "dev.nxnative.android.peanuts"
NX_PKG = "dev.example.nxport"
DK = "040074A01BF12000"
DK_FILES = ("config.sav", "caption.sav", "0/progress.sav", "0/emerush.sav")
AW_UID = "10143"
AW_LABEL = "u:object_r:media_rw_data_file:s0:c143,c257,c512,c768"
BN_LABEL = "u:object_r:media_rw_data_file:s0:c140,c257,c512,c768"


def saves(pkg):
    return f"/data/media/0/Android/data/{pkg}/files/saves"


def conf(games):
    lines = ["SETTLE=0", "ENABLED=peanuts,bananative,asterwake,nxport",
             f'EMU_peanuts="{PN_PKG}|@nxnative_saves|-"',
             f'EMU_bananative="{BN_PKG}|@nxnative_saves|-"',
             f'EMU_asterwake="{AW_PKG}|@nxnative_saves|-"',
             f'EMU_nxport="{NX_PKG}|@nxnative_saves|-"']
    lines += [f'GAMES_{e}="{games}"' for e in ("peanuts", "bananative", "asterwake", "nxport")]
    return "\n".join(lines) + "\n"


def dk_save(device, pkg, text):
    for rel in DK_FILES:
        for folder in (DK, DK + ".work"):
            device.put(f"{saves(pkg)}/{folder}/{rel}", f"{text} {rel}")
    device.put(f"{saves(pkg)}/{DK}.lock", "")


def exported(tmp_path, emu, pkg):
    a = device_at(tmp_path, "a", conf(DK))
    dk_save(a, pkg, f"from {emu}")
    assert a.run("now", emu).returncode == 0, a.log()
    return export(a, emu)


@pytest.fixture
def b(tmp_path):
    d = device_at(tmp_path, "b", conf(DK))
    for pkg in (PN_PKG, BN_PKG, AW_PKG, NX_PKG):
        os.makedirs(d.dev(saves(pkg)), exist_ok=True)
    return d


def targets(device):
    return sorted(tuple(t) for t in records(device, "TARGET"))


@pytest.mark.parametrize("src,spkg,dst", [("bananative", BN_PKG, "asterwake"), ("asterwake", AW_PKG, "bananative")])
def test_switch2_ports_map_both_ways(tmp_path, b, src, spkg, dst):
    sid, path = exported(tmp_path, src, spkg)
    f = carry(path, b)
    r = b.run("import", f, "plan")
    assert r.returncode == 0, result(b)
    assert targets(b) == sorted([(dst, "needs-as"), (src, "ok")])
    r = b.run("import", f, "plan", f"as={dst}")
    assert r.returncode == 0, result(b)
    assert targets(b) == sorted([(dst, "ok"), (src, "needs-as")])
    assert b.snaps(dst) == []
    r = b.run("import", f, f"as={dst}")
    assert r.returncode == 0, (b.log(), result(b))
    assert records(b, "NEW") == [[dst, f"{sid}-imported"]]
    dpkg = AW_PKG if dst == "asterwake" else BN_PKG
    names = b.archive_names(dst, f"{sid}-imported")
    assert names == sorted(f"{saves(dpkg)[1:]}/{d}/{rel}" for d in (DK, DK + ".work") for rel in DK_FILES)
    fields = b.meta(dst, f"{sid}-imported")[0]
    assert fields["package"] == dpkg and fields["reason"] == "imported"
    assert re.search(rf"import {src} {sid} -> {dst} {sid}-imported as={dst} profile=- rewrite=1$", b.log(), re.M)


def test_switch2_import_without_the_source_app_needs_as(tmp_path):
    sid, path = exported(tmp_path, "bananative", BN_PKG)
    b = device_at(tmp_path, "b", f'SETTLE=0\nEMU_asterwake="{AW_PKG}|@nxnative_saves|-"\nGAMES_asterwake=""\n')
    os.makedirs(b.dev(saves(AW_PKG)))
    f = carry(path, b)
    assert b.run("import", f, "plan").returncode == 1 and error(b) == "needs-as"
    assert targets(b) == [("asterwake", "needs-as")]
    assert b.run("import", f, "as=asterwake").returncode == 0, result(b)


@pytest.mark.parametrize("src,spkg,dst", [
    ("peanuts", PN_PKG, "bananative"), ("peanuts", PN_PKG, "asterwake"),
    ("bananative", BN_PKG, "peanuts"), ("asterwake", AW_PKG, "peanuts"),
    ("nxport", NX_PKG, "bananative"), ("nxport", NX_PKG, "asterwake"),
    ("bananative", BN_PKG, "nxport"), ("peanuts", PN_PKG, "nxport"),
])
def test_other_native_switch_ports_are_refused(tmp_path, b, src, spkg, dst):
    sid, path = exported(tmp_path, src, spkg)
    f = carry(path, b)
    r = b.run("import", f, "plan", f"as={dst}")
    assert r.returncode == 1 and error(b) == "app-mismatch", result(b)
    assert (dst, "refused") in targets(b)
    assert b.run("import", f, f"as={dst}").returncode == 1 and error(b) == "app-mismatch"
    assert b.snaps(dst) == []
    # Without as=, only the app itself, plus the other Switch 2 port for Banana and Asterwake.
    assert b.run("import", f, "plan").returncode == 0, result(b)
    other = {"bananative": "asterwake", "asterwake": "bananative"}.get(src)
    assert targets(b) == sorted([(src, "ok")] + ([(other, "needs-as")] if other else []))


@pytest.mark.parametrize("emu,pkg", [("peanuts", PN_PKG), ("bananative", BN_PKG), ("asterwake", AW_PKG)])
def test_same_app_import_is_unchanged(tmp_path, b, emu, pkg):
    sid, path = exported(tmp_path, emu, pkg)
    assert b.run("import", carry(path, b)).returncode == 0, result(b)
    assert records(b, "NEW") == [[emu, f"{sid}-imported"]]
    assert re.search(rf"import {emu} {sid} -> {emu} {sid}-imported as=- profile=- rewrite=0$", b.log(), re.M)


def asterwake_owner(device):
    """stat of a folder in Asterwake's saves answers with Asterwake's uid (the test user owns
    every real file), and ls -Z with Asterwake's label."""
    real = shutil.which("stat")
    host = device.dev(saves(AW_PKG))
    device.shim("stat", f'for a; do last=$a; done\n'
                        f'case "$*" in *"%u %g"*) case $last in "{host}"|"{host}"/*)\n'
                        f'  echo "{AW_UID} {AW_UID} 771"; exit 0 ;; esac ;; esac\n'
                        f'exec "{real}" "$@"\n')
    device.labels({saves(AW_PKG): AW_LABEL, f"{saves(AW_PKG)}/{DK}": AW_LABEL,
                   f"{saves(AW_PKG)}/{DK}/0": AW_LABEL, saves(BN_PKG): BN_LABEL})


def test_restored_import_into_asterwake_rebuilds_work_with_its_owner(tmp_path, b):
    sid, path = exported(tmp_path, "bananative", BN_PKG)
    # Asterwake already has its own, older DK Bananza save and a stale .work.
    dk_save(b, AW_PKG, "asterwake's own")
    b.put(f"{saves(AW_PKG)}/{DK}.work/0/stale.tmp", "stale")
    asterwake_owner(b)
    assert b.run("import", carry(path, b), "as=asterwake").returncode == 0, result(b)
    r = b.run("restore", "asterwake", f"{sid}-imported")
    assert r.returncode == 0, b.log()
    game = b.dev(f"{saves(AW_PKG)}/{DK}")
    work = game + ".work"

    def tree(root):
        out = {}
        for d, _, fs in os.walk(root):
            for name in fs:
                p = os.path.join(d, name)
                out[os.path.relpath(p, root)] = open(p).read()
        return out

    assert tree(game) == {rel: f"from bananative {rel}" for rel in DK_FILES}
    assert tree(work) == tree(game)
    assert os.path.exists(b.dev(f"{saves(AW_PKG)}/{DK}.lock"))
    assert re.search(r" work asterwake refreshed 1 \.work folders from the restored saves$", b.log(), re.M)
    calls = b.shim_calls()
    for rel in DK_FILES:
        host = f"{game}/{rel}"
        assert f"chown {AW_UID}:{AW_UID} {host}" in calls, calls
        assert f"chcon {AW_LABEL} {host}" in calls, calls
    # Every owner and label fix is Asterwake's; Banana Native's folders are never touched.
    chowns = [c for c in calls if c.startswith("chown ") and saves(AW_PKG) in c]
    assert chowns and all(c.startswith(f"chown {AW_UID}:{AW_UID} ") for c in chowns), chowns
    assert not [c for c in calls if c.startswith(("chown ", "chcon ")) and BN_PKG in c]
    assert any(re.fullmatch(rf"chcon -R {re.escape(AW_LABEL)} {re.escape(work)}\.restore\.\d+", c) for c in calls), calls
    assert not [n for n in os.listdir(b.dev(saves(AW_PKG))) if ".work." in n]
    # The pre-restore snapshot holds Asterwake's own save and its stale .work.
    pre = [s for s in b.snaps("asterwake") if s.endswith("-prerestore")]
    assert len(pre) == 1
    assert f"{saves(AW_PKG)[1:]}/{DK}.work/0/stale.tmp" in b.archive_names("asterwake", pre[0])



def test_asterwake_never_opened_writes_nothing(tmp_path):
    """Asterwake's EMU_ line ships in every config (off by default), so it is offered even
    where the app was never opened. The import adds the snapshot like a same-app one does;
    restoring it then fails before anything is written into the missing folder."""
    sid, path = exported(tmp_path, "bananative", BN_PKG)
    b = device_at(tmp_path, "b", conf(DK))
    os.makedirs(b.dev(saves(BN_PKG)))
    f = carry(path, b)
    assert b.run("import", f, "plan").returncode == 0, result(b)
    assert ("asterwake", "needs-as") in targets(b)
    assert b.run("import", f, "as=asterwake").returncode == 0, result(b)
    assert b.run("restore", "asterwake", f"{sid}-imported").returncode == 1
    assert b.status()["state"].startswith("restore failed: copy stopped after 0 files")
    assert not os.path.exists(b.dev(saves(AW_PKG)))
