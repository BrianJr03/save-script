"""Import targets whose app isn't installed are refused (#109): Android's pm doesn't list
them, so they have no save folders to restore into and ThorSM shouldn't offer them."""
import os

from test_transfer import (EDEN_CONF, EDEN_PKG, NIGHTLY_PKG, UID_B, ZERO16, OTHER_TID, carry, device_at,
                           eden_a, eden_save, error, export, records, result)  # noqa: F401 (eden_a is a fixture)
from test_transfer_nx2 import AW_PKG, BN_PKG, DK, conf, exported, saves, targets


def banana_b(tmp_path):
    b = device_at(tmp_path, "b", conf(DK))
    for pkg in (BN_PKG, AW_PKG):
        os.makedirs(b.dev(saves(pkg)), exist_ok=True)
    return b


def test_asterwake_not_installed_is_refused(tmp_path):
    sid, path = exported(tmp_path, "bananative", BN_PKG)
    b = banana_b(tmp_path)
    b.uninstalled(AW_PKG)
    f = carry(path, b)
    assert b.run("import", f, "plan").returncode == 0, result(b)
    assert ("asterwake", "refused") in targets(b) and ("bananative", "ok") in targets(b)
    r = b.run("import", f, "plan", "as=asterwake")
    assert r.returncode == 1 and error(b) == "no-target"
    assert records(b, "ERROR")[0][1] == f"asterwake ({AW_PKG}) isn't installed on this device"
    assert ("asterwake", "refused") in targets(b)
    assert b.run("import", f, "as=asterwake").returncode == 1 and error(b) == "no-target"
    assert b.snaps("asterwake") == []
    # The same-app import still goes through.
    assert b.run("import", f).returncode == 0, result(b)
    assert records(b, "NEW") == [["bananative", f"{sid}-imported"]]


def test_source_app_not_installed_offers_the_installed_one(tmp_path):
    sid, path = exported(tmp_path, "bananative", BN_PKG)
    b = banana_b(tmp_path)
    b.uninstalled(BN_PKG)
    f = carry(path, b)
    r = b.run("import", f, "plan")
    assert r.returncode == 1 and error(b) == "needs-as"
    assert records(b, "ERROR")[0][1] == f"bananative ({BN_PKG}) isn't installed here: pick the app to add it to"
    assert targets(b) == [("asterwake", "needs-as"), ("bananative", "refused")]
    assert b.run("import", f).returncode == 1 and b.snaps("bananative") == []
    assert b.run("import", f, "as=asterwake").returncode == 0, result(b)


def test_nothing_installed_is_no_target(tmp_path):
    sid, path = exported(tmp_path, "bananative", BN_PKG)
    b = banana_b(tmp_path)
    b.uninstalled(BN_PKG)
    b.uninstalled(AW_PKG)
    f = carry(path, b)
    r = b.run("import", f, "plan")
    assert r.returncode == 1 and error(b) == "no-target"
    assert records(b, "ERROR")[0][1] == f"bananative ({BN_PKG}) isn't installed on this device: install it, then import again"
    assert targets(b) == [("asterwake", "refused"), ("bananative", "refused")]


def nightly_too(tmp_path):
    b = device_at(tmp_path, "b", EDEN_CONF)
    b.put(f"{eden_save(NIGHTLY_PKG)}/{ZERO16}/{UID_B}/{OTHER_TID}/other.bin", "b's own game")
    b.put(f"{eden_save(EDEN_PKG)}/{ZERO16}/{UID_B}/{OTHER_TID}/other.bin", "b's own game")
    return b


def test_eden_nightly_not_installed_is_refused(eden_a, tmp_path):
    sid, path = export(eden_a, "eden")
    b = nightly_too(tmp_path)
    b.uninstalled(NIGHTLY_PKG)
    f = carry(path, b)
    assert b.run("import", f, "plan").returncode == 0, result(b)
    assert targets(b) == [("eden", "ok"), ("eden_nightly", "refused")]
    r = b.run("import", f, "as=eden_nightly")
    assert r.returncode == 1 and error(b) == "no-target"
    assert records(b, "ERROR")[0][1] == f"eden_nightly ({NIGHTLY_PKG}) isn't installed on this device"
    assert b.snaps("eden_nightly") == []


def test_installed_targets_are_unchanged(eden_a, tmp_path):
    sid, path = export(eden_a, "eden")
    b = nightly_too(tmp_path)
    f = carry(path, b)
    assert b.run("import", f, "plan").returncode == 0, result(b)
    assert targets(b) == [("eden", "ok"), ("eden_nightly", "needs-as")]
    assert b.run("import", f, "as=eden_nightly").returncode == 0, result(b)
    assert records(b, "NEW") == [["eden_nightly", f"{sid}-imported"]]
    assert any(c == f"pm path {NIGHTLY_PKG}" for c in b.shim_calls())


def test_without_pm_every_target_counts_as_installed(tmp_path):
    """not_installed treats a missing pm as installed, as backups do."""
    sid, path = exported(tmp_path, "bananative", BN_PKG)
    b = banana_b(tmp_path)
    os.remove(os.path.join(b.shims, "pm"))
    b.extra_env["PATH"] = b.shims + os.pathsep + "/usr/bin:/bin"
    f = carry(path, b)
    assert b.run("import", f, "plan").returncode == 0, result(b)
    assert targets(b) == [("asterwake", "needs-as"), ("bananative", "ok")]
