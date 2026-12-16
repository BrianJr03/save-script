"""apprestore (#94): put a whole app backup back.

Fakes on top of the harness: a pm that installs (install, install-create/-write/-commit,
grant) and runs $SB_ROOT/../on_install for what Android does on an install (fresh data
folders, a new uid, the new dumpsys), a stat that answers uids and gids from a map (the
tests can't chown), and labels from the ls -Zd shim.
"""
import io
import os
import shutil
import tarfile

import pytest

from test_apps import (DEST, GH, GH_CODE, PERMS, SIG, SWITCH_PORTS, TID, ZA, ZA_CODE, app_device, backups, dump,
                       gamehub, members, progress, request, switch_port, za_files)

NEW_UID = 10170
LABEL = f"u:object_r:app_data_file:s0:c{NEW_UID - 10000},c256,c512,c768"
EXT_LABEL = LABEL.replace("app_data_file", "media_rw_data_file")
ROOTS = ("/data/data", "/data/user_de/0", "/data/media/0/Android/data", "/data/media/0/Android/obb")

PM = r'''t="$SB_ROOT/.."
case $1 in
  path) [ -e "$t/uninstalled/$2" ] && exit 0
    if [ -r "$t/pmpath/$2" ]; then cat "$t/pmpath/$2"; else echo "package:/data/app/$2/base.apk"; fi ;;
  list) cat "$t/pm_list" 2>/dev/null || exit 1 ;;
  install) for a; do last=$a; done
    [ -f "$SB_ROOT$last" ] || { echo "Failure [INSTALL_FAILED_INVALID_URI]"; exit 1; }
    mkdir -p "$t/got"; cp "$SB_ROOT$last" "$t/got/"
    if [ -s "$t/pm_fail" ]; then cat "$t/pm_fail"; exit 1; fi
    sh "$t/on_install"; echo Success ;;
  install-create) echo "Success: created install session [77]" ;;
  install-write) [ -f "$SB_ROOT$6" ] || { echo "Error: cannot open"; exit 1; }
    mkdir -p "$t/got"; cp "$SB_ROOT$6" "$t/got/$5"; echo "Success: streamed $3 bytes" ;;
  install-commit) if [ -s "$t/pm_fail" ]; then cat "$t/pm_fail"; exit 1; fi
    sh "$t/on_install"; echo Success ;;
  grant) if grep -qxF "$3" "$t/grant_fail" 2>/dev/null; then echo "Exception: not changeable"; exit 1; fi ;;
esac
'''

STAT = r'''for a; do last=$a; done
u=; g=
case "$*" in *%u*) set -- "$@"; m=$(awk -F '\t' -v p="$last" '$1 == p { u = $2; g = $3 } END { if (u != "") print u " " g }' "$SB_ROOT/../uidmap" 2>/dev/null)
  u=${m% *}; g=${m#* } ;; esac
if [ -n "$u" ]; then "REAL" "$@" | awk -v u="$u" -v g="$g" '{ $1 = u; if (NF > 1 && g != "") $2 = g; print }'; exit; fi
exec "REAL" "$@"
'''


def fakes(device):
    device.shim("pm", PM)
    device.shim("stat", STAT.replace("REAL", shutil.which("stat")))


def uid_map(device, path, uid, gid=None):
    with open(os.path.join(device.tmp, "uidmap"), "a") as f:
        f.write(f"{device.dev(path)}\t{uid}\t{gid if gid is not None else uid}\n")


def on_install(device, pkg=ZA, uid=NEW_UID, vc=101035, code=ZA_CODE):
    """What Android does when pm installs pkg: fresh data folders owned by uid (cache gid
    uid+10000), dumpsys with the new uid and versionCode, pkg in pm list."""
    device.app_dump(pkg + ".after", dump(pkg, uid, code, vc, "1.0.10", extra=f"    {SIG}\n",
                                        splits="[base, config.arm64_v8a]", user0=PERMS))
    lines = [f'rm -f "$SB_ROOT/../uninstalled/{pkg}"']
    for r in ("/data/data", "/data/user_de/0"):
        d = f"$SB_ROOT{r}/{pkg}"
        lines += [f'mkdir -p "{d}/cache" "{d}/code_cache"',
                  f'printf "%s\\t{uid}\\t{uid}\\n" "{d}" >> "$SB_ROOT/../uidmap"',
                  f'printf "%s\\t{uid}\\t{uid + 10000}\\n" "{d}/cache" "{d}/code_cache" >> "$SB_ROOT/../uidmap"']
    lines += [f'cp "$SB_ROOT/../dumpsys/{pkg}.after.full" "$SB_ROOT/../dumpsys/{pkg}.full"',
              f'grep -q "^package:{pkg} " "$SB_ROOT/../pm_list" || echo "package:{pkg} uid:{uid}" >> "$SB_ROOT/../pm_list"']
    with open(os.path.join(device.tmp, "on_install"), "w") as f:
        f.write("\n".join(lines) + "\n")


def backed_up(device, pkg=ZA, code=ZA_CODE, files=za_files):
    """An app with a backup: returns its id."""
    fakes(device)
    app_device(device, pkg, code)
    files(device)
    request(device, f"APP\t{pkg}\n")
    assert device.run("appbackup", "request").returncode == 0, device.log()
    [bid] = backups(device, pkg)
    device.labels({f"/data/data/{pkg}": LABEL, f"/data/user_de/0/{pkg}": LABEL})
    return bid


def uninstall(device, pkg=ZA):
    for r in ROOTS:
        shutil.rmtree(device.dev(f"{r}/{pkg}"), ignore_errors=True)
    device.uninstalled(pkg)
    device.user_apps(["package:other.app uid:10500"])


def restore(device, bid, pkg=ZA):
    request(device, f"APP\t{pkg}\nID\t{bid}\n")
    return device.run("apprestore", "request")


def calls(device, prefix):
    return [c for c in device.shim_calls() if c.startswith(prefix)]


def dot_dirs(device, pkg=ZA):
    return [f"{r}/{n}" for r in ROOTS if os.path.isdir(device.dev(r))
            for n in os.listdir(device.dev(r)) if n.startswith(f".{pkg}.")]


def test_restore_after_uninstall(device):
    bid = backed_up(device)
    uninstall(device)
    on_install(device)
    r = restore(device, bid)
    assert r.returncode == 0, device.log()
    assert device.status()["state"] == f"apprestore: {ZA} restored from {bid} (pre-restore backup none)"
    run = device.dev("/data/local/tmp/savescript")
    assert calls(device, "pm install")[0] == "pm install-create -r -d -i com.android.vending -S 730"
    writes = calls(device, "pm install-write")
    assert [w.split()[2:6] for w in writes] == [["-S", "700", "77", "base.apk"], ["-S", "30", "77", "split_config.arm64_v8a.apk"]]
    assert all(w.split()[6].startswith("/data/local/tmp/savescript/work.") for w in writes)
    assert calls(device, "pm install-commit") == ["pm install-commit 77"]
    got = os.path.join(device.tmp, "got")
    assert open(f"{got}/base.apk").read() == "b" * 700
    d = f"/data/data/{ZA}"
    assert device.read(device.dev(f"{d}/shared_prefs/prefs.xml")) == "<map/>"
    assert device.read(device.dev(f"{d}/databases/fav.db")) == "db"
    assert device.read(device.dev(f"/data/user_de/0/{ZA}/files/de.txt")) == "de"
    assert device.read(device.dev(f"/data/media/0/Android/data/{ZA}/files/ext.txt")) == "ext"
    assert device.read(device.dev(f"/data/media/0/Android/obb/{ZA}/main.1.obb")) == "obb"
    # The fresh install's empty cache folders, not the old cache.
    assert os.listdir(device.dev(f"{d}/cache")) == [] and os.path.isdir(device.dev(f"{d}/code_cache"))
    host = device.dev
    shims = device.shim_calls()
    for r in ("/data/data", "/data/user_de/0"):
        assert f"chown -hR {NEW_UID}:{NEW_UID} {host(r)}/.{ZA}.restore-{bid}" in shims
        assert f"chown {NEW_UID}:{NEW_UID + 10000} {host(r)}/.{ZA}.restore-{bid}/cache" in shims
        assert f"chcon -hR {LABEL} {host(r)}/.{ZA}.restore-{bid}" in shims
    a = "/data/media/0/Android"
    assert f"chown -hR {NEW_UID}:1078 {host(a)}/data/.{ZA}.restore-{bid}" in shims
    assert f"chown -hR {NEW_UID}:1079 {host(a)}/obb/.{ZA}.restore-{bid}" in shims
    assert f"chcon -hR {EXT_LABEL} {host(a)}/data/.{ZA}.restore-{bid}" in shims
    assert oct(os.stat(host(f"{a}/data/{ZA}")).st_mode & 0o7777) == "0o2770"
    assert calls(device, "pm grant") == [f"pm grant {ZA} android.permission.POST_NOTIFICATIONS",
                                         f"pm grant {ZA} com.example.custom_perm.X"]
    assert dot_dirs(device) == []
    assert backups(device) == [bid]
    p = progress(device)
    assert p[4:8] == ["apprestore", ZA, bid, "done"] and p[8] == p[9]
    assert f"apprestore {ZA} id={bid} pre=none uid={NEW_UID} perms=2/2" in device.log()
    assert [n for n in os.listdir(run) if n.startswith("work.")] == []


def test_restore_over_the_installed_app_backs_it_up_first(device):
    bid = backed_up(device)
    device.conf(open(os.path.join(device.here, "savescript.conf")).read() + "APP_KEEP=1\n")
    uid = os.getuid()
    for r in ("/data/data", "/data/user_de/0"):
        uid_map(device, f"{r}/{ZA}", uid)
    d = f"/data/data/{ZA}"
    device.put(f"{d}/shared_prefs/prefs.xml", "<changed/>")
    device.put(f"{d}/files/new.txt", "new")
    on_install(device, uid=uid)
    device.labels({d: LABEL, f"/data/user_de/0/{ZA}": LABEL, f"/data/media/0/Android/data/{ZA}": EXT_LABEL + "x"})
    # A restore stopped before: its unpack folder goes; a live folder still in place keeps it.
    device.put(f"/data/data/.{ZA}.unpack-2020-01-01_000000/junk", "j")
    device.put(f"/data/data/.{ZA}.old-2020-01-01_000000/old", "o")
    r = restore(device, bid)
    assert r.returncode == 0, device.log()
    [pre] = [b for b in backups(device) if b != bid]
    assert device.status()["state"] == f"apprestore: {ZA} restored from {bid} (pre-restore backup {pre})"
    assert device.read(device.dev(f"{d}/shared_prefs/prefs.xml")) == "<map/>"
    assert not os.path.exists(device.dev(f"{d}/files/new.txt"))
    assert f"data/data/{ZA}/files/new.txt" in members(device, ZA, pre, "data.tar.gz")
    assert dot_dirs(device) == []
    assert f"chcon -hR {EXT_LABEL}x {device.dev('/data/media/0/Android/data')}/.{ZA}.restore-{bid}" in device.shim_calls()
    assert "removed a leftover" in device.log()


def test_prebackup_progress_shows_as_one_phase(device):
    bid = backed_up(device)
    uid_map(device, f"/data/data/{ZA}", os.getuid())
    on_install(device, uid=os.getuid())
    seen = os.path.join(device.tmp, "seen")
    real = shutil.which("mv")
    device.shim("mv", f'case "$*" in *savescript_progress.txt.tmp*) cat "$2" >> "{seen}" ;; esac\nexec "{real}" "$@"\n')
    assert restore(device, bid).returncode == 0, device.log()
    lines = [line.split("\t") for line in open(seen).read().splitlines()]
    assert all(f[4] == "apprestore" and f[6] == bid for f in lines)
    phases = [f[7] for f in lines]
    order = [p for i, p in enumerate(phases) if i == 0 or phases[i - 1] != p]
    assert order == ["check", "copy", "unpack", "prebackup", "install", "data", "ext", "perms", "finish", "done"]
    assert [f[13] for f in lines if f[7] == "prebackup" and len(f) > 13][-1] == "finish"


def test_single_apk_uses_pm_install(device):
    fakes(device)
    app_device(device)
    device.apk_paths(ZA, [f"{ZA_CODE}/base.apk"])
    device.put(f"/data/data/{ZA}/files/a", "a")
    request(device, f"APP\t{ZA}\n")
    assert device.run("appbackup", "request").returncode == 0, device.log()
    [bid] = backups(device)
    device.labels({f"/data/data/{ZA}": LABEL})
    uninstall(device)
    os.makedirs(device.dev("/data/user_de/0"), exist_ok=True)
    on_install(device)
    assert restore(device, bid).returncode == 0, device.log()
    [c] = calls(device, "pm install")
    assert c.startswith("pm install -r -d -i com.android.vending /data/local/tmp/savescript/work.")
    assert c.endswith("/ar/apk/base.apk")
    assert device.read(device.dev(f"/data/data/{ZA}/files/a")) == "a"


def bad_tar(path, entries):
    with tarfile.open(path, "w:gz") as t:
        for name, kind, arg in entries:
            info = tarfile.TarInfo(name)
            if kind == "dir":
                info.type = tarfile.DIRTYPE
                t.addfile(info)
            elif kind == "link":
                info.type = tarfile.SYMTYPE
                info.linkname = arg
                t.addfile(info)
            elif kind == "hard":
                info.type = tarfile.LNKTYPE
                info.linkname = arg
                t.addfile(info)
            elif kind == "fifo":
                info.type = tarfile.FIFOTYPE
                t.addfile(info)
            else:
                data = arg.encode()
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))


def test_unsafe_or_damaged_backups_are_refused(device):
    bid = backed_up(device)
    uninstall(device)
    on_install(device)
    base = device.dev(f"{DEST}/_apps/{ZA}/{bid}")
    keep = {n: open(f"{base}/{n}", "rb").read() for n in ("data.tar.gz", "app.meta", "apk/base.apk")}
    d = f"data/data/{ZA}"
    cases = [
        ("data.tar.gz", [(f"{d}", "dir", ""), ("data/data/other.app/x", "file", "x")], "member outside the app's folders"),
        ("data.tar.gz", [(f"{d}/l", "link", "/data/system"), (f"{d}/l/evil", "file", "x")], "member below a link"),
        ("data.tar.gz", [(f"{d}/a", "file", "a"), (f"{d}/b", "hard", f"{d}/a")], "special file or hard link"),
        ("data.tar.gz", [(f"{d}/p", "fifo", "")], "special file or hard link"),
        ("data.tar.gz", [(f"{d}/../x", "file", "x")], "unsafe member"),
        ("data.tar.gz", [(f"{d}/cache/x", "file", "x")], "unexpected member"),
        ("apk/base.apk", "c" * 700, "base.apk is damaged (its checksum differs from app.meta)"),
        ("apk/base.apk", "c" * 10, "base.apk is damaged (its size differs from app.meta)"),
        ("app.meta", keep["app.meta"].decode().replace(f"package={ZA}", "package=other.app"),
         "unusable backup: app.meta names another app or backup"),
    ]
    for name, content, why in cases:
        for n, b in keep.items():
            with open(f"{base}/{n}", "wb") as f:
                f.write(b)
        if isinstance(content, list):
            bad_tar(f"{base}/{name}", content)
        else:
            with open(f"{base}/{name}", "w") as f:
                f.write(content)
        r = restore(device, bid)
        assert r.returncode == 1, (why, device.log())
        assert why in device.status()["state"] and device.status()["state"].endswith("nothing changed"), why
        assert calls(device, "pm install") == [], why
        assert dot_dirs(device) == [], why
        assert not os.path.exists(device.dev("/data/system/evil"))
    request(device, f"APP\t{ZA}\nID\t2020-01-01_000000\n")
    assert device.run("apprestore", "request").returncode == 2


def test_signature_mismatch_is_refused_before_anything(device):
    bid = backed_up(device)
    device.app_dump(ZA, dump(ZA, 10161, ZA_CODE, 101035, "1.0.10", extra=f"    {SIG.replace('3c9e5a1f', '0bad0bad')}\n",
                             user0=PERMS))
    r = restore(device, bid)
    assert r.returncode == 3
    assert device.status()["state"].startswith("apprestore failed: signature-mismatch: ")
    assert calls(device, "pm install") == [] and calls(device, "am force-stop") == [f"am force-stop {ZA}"]
    assert backups(device) == [bid]


@pytest.mark.parametrize("failure, start, rc", [
    ("Failure [INSTALL_FAILED_VERSION_DOWNGRADE]", "downgrade-refused: ", 3),
    ("Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE: Package x signatures do not match]", "signature-mismatch: ", 3),
    ("Failure [INSTALL_FAILED_INSUFFICIENT_STORAGE]", "pm could not install the backup's APK (INSTALL_FAILED_INSUFFICIENT_STORAGE)", 1),
])
def test_android_refusing_the_apk_changes_nothing(device, failure, start, rc):
    bid = backed_up(device)
    uid_map(device, f"/data/data/{ZA}", os.getuid())
    device.put(f"/data/data/{ZA}/shared_prefs/prefs.xml", "<live/>")
    with open(os.path.join(device.tmp, "pm_fail"), "w") as f:
        f.write(failure + "\n")
    on_install(device, uid=os.getuid())
    assert restore(device, bid).returncode == rc
    assert device.status()["state"].startswith("apprestore failed: " + start), device.status()
    assert device.status()["state"].endswith("nothing changed")
    assert device.read(device.dev(f"/data/data/{ZA}/shared_prefs/prefs.xml")) == "<live/>"
    assert len(backups(device)) == 2 and dot_dirs(device) == []
    assert progress(device)[7] == "failed"


def test_a_failed_swap_puts_every_folder_back(device):
    bid = backed_up(device)
    uid_map(device, f"/data/data/{ZA}", os.getuid())
    on_install(device, uid=os.getuid())
    for p, text in ((f"/data/data/{ZA}/shared_prefs/prefs.xml", "<live/>"), (f"/data/user_de/0/{ZA}/files/de.txt", "live"),
                    (f"/data/media/0/Android/data/{ZA}/files/ext.txt", "live")):
        device.put(p, text)
    real = shutil.which("mv")
    obb = device.dev("/data/media/0/Android/obb")
    device.shim("mv", f'case "$*" in *"/.{ZA}.restore-{bid} {obb}/{ZA}") exit 1 ;; esac\nexec "{real}" "$@"\n')
    r = restore(device, bid)
    assert r.returncode == 1
    assert device.status()["state"].startswith(
        f"apprestore failed: cannot move the restored /data/media/0/Android/obb/{ZA} into place, every folder was put back")
    assert device.read(device.dev(f"/data/data/{ZA}/shared_prefs/prefs.xml")) == "<live/>"
    assert device.read(device.dev(f"/data/user_de/0/{ZA}/files/de.txt")) == "live"
    assert device.read(device.dev(f"/data/media/0/Android/data/{ZA}/files/ext.txt")) == "live"
    assert device.read(device.dev(f"/data/media/0/Android/obb/{ZA}/main.1.obb")) == "obb"
    assert dot_dirs(device) == []


def test_restore_keeps_installed_games_the_backup_left_out(device):
    keep, skip = [], []

    def files(dev):
        k, s = gamehub(dev)
        keep.extend(k)
        skip.extend(s)

    bid = backed_up(device, GH, GH_CODE, files=files)
    uid_map(device, f"/data/data/{GH}", os.getuid())
    on_install(device, GH, uid=os.getuid(), code=GH_CODE)
    device.put(f"/data/data/{GH}/files/settings.json", "changed")
    r = restore(device, bid, GH)
    assert r.returncode == 0, device.log()
    assert device.read(device.dev(f"/data/data/{GH}/files/settings.json")) == "x"
    for f in skip:
        assert os.path.isfile(device.dev("/" + f)), f
    assert "; kept " in device.status()["state"] and dot_dirs(device, GH) == []


def test_restore_keeps_the_live_switch_packs(device):
    pkg = SWITCH_PORTS[1]
    code = f"/data/app/~~S1==/{pkg}-T2=="
    bid = backed_up(device, pkg, code, files=lambda dev: switch_port(dev, pkg))
    skip = [f"data/media/0/Android/data/{pkg}/files/packs/{TID}/{n}" for n in ("pack.tsv", "main.orig.bin")]
    uid_map(device, f"/data/data/{pkg}", os.getuid())
    uid_map(device, f"/data/media/0/Android/data/{pkg}", os.getuid())
    on_install(device, pkg, uid=os.getuid(), code=code)
    device.put(f"/data/media/0/Android/data/{pkg}/files/settings.json", "changed")
    for f in skip:
        device.put("/" + f, "live")
    r = restore(device, bid, pkg)
    assert r.returncode == 0, device.log()
    assert device.read(device.dev(f"/data/media/0/Android/data/{pkg}/files/settings.json")) == "x"
    for f in skip:
        assert device.read(device.dev("/" + f)) == "live", f
    assert dot_dirs(device, pkg) == []


def test_restore_needs_free_space_and_reports_permissions(device):
    bid = backed_up(device)
    uninstall(device)
    on_install(device)
    device.free_kb(1000)
    assert restore(device, bid).returncode == 1
    assert device.status()["state"].startswith("apprestore failed: not enough free space on /data")
    assert calls(device, "pm install") == []
    os.remove(os.path.join(device.shims, "df"))
    with open(os.path.join(device.tmp, "grant_fail"), "w") as f:
        f.write("com.example.custom_perm.X\n")
    assert restore(device, bid).returncode == 0, device.log()
    assert device.status()["state"].endswith("; 1 permissions could not be granted again")
    assert "could not grant com.example.custom_perm.X" in device.log()


def test_restore_prunes_but_keeps_its_source_and_the_backup_before_it(device):
    bid = backed_up(device)
    device.conf(open(os.path.join(device.here, "savescript.conf")).read() + "APP_KEEP=1\n")
    newer = "2099-01-01_000000"
    device.put(f"{DEST}/_apps/{ZA}/{newer}/app.meta", f"id={newer}\ntime=1\n")
    uid_map(device, f"/data/data/{ZA}", os.getuid())
    on_install(device, uid=os.getuid())
    # A failed restore deletes nothing.
    with open(os.path.join(device.tmp, "pm_fail"), "w") as f:
        f.write("Failure [INSTALL_FAILED_INSUFFICIENT_STORAGE]\n")
    assert restore(device, bid).returncode == 1
    assert len(backups(device)) == 3
    os.remove(os.path.join(device.tmp, "pm_fail"))
    assert restore(device, bid).returncode == 0, device.log()
    pre = device.status()["state"].split("pre-restore backup ")[1].rstrip(")")
    # APP_KEEP=1 keeps the newest (2099); the source and this restore's backup are spared;
    # the backup the failed restore took is pruned.
    assert backups(device) == sorted([bid, pre, newer])
    assert f"prune _apps/{ZA} removed=1" in device.log()
