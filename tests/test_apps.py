"""Whole app backups: the app list and requests (#88), appbackup (#90). apprestore: test_apprestore.py."""
import os
import shutil
import socket
import subprocess
import tarfile

import pytest

from harness import SHELL
from test_games import VERSION

ZA = "ru.zdevs.zarchiver"
ZA_CODE = "/data/app/~~Q1w2==/ru.zdevs.zarchiver-A1b2=="
GN = "app.gamenative"
GN_CODE = "/data/app/~~Z9y8==/app.gamenative-C3d4=="
BOOT = "com.termux.boot"
THOR = "jr.brian.thorsm"


def dump(pkg, uid, code, vc, vn, installer="com.android.vending", extra="", splits="[base]", flags="HAS_CODE",
         user0=""):
    """dumpsys package <pkg> as Android 13 prints it (the parts SaveScript reads), with a
    later section that repeats some keys."""
    return (f"Activity Resolver Table:\n  Non-Data Actions:\n      android.intent.action.MAIN:\n\n"
            f"Packages:\n  Package [{pkg}] (1a2b3c):\n    userId={uid}\n{extra}"
            f"    pkg=Package{{4d5e6f {pkg}}}\n    codePath={code}\n    resourcePath={code}\n"
            f"    versionCode={vc} minSdk=21 targetSdk=33\n    versionName={vn}\n    splits={splits}\n"
            f"    apkSigningVersion=2\n    flags=[ {flags} ALLOW_CLEAR_USER_DATA ]\n"
            f"    installerPackageName={installer}\n    User 0: ceDataInode=1234 installed=true\n{user0}\n"
            f"Queries:\n  system apps queryable: false\n    versionCode=1 versionName=wrong\n"
            f"    installerPackageName=wrong\n")


DISKSTATS = ("Latency: 2ms [512B Data Write]\nData-Free: 1000K / 2000K total = 50% free\n"
             f'Package Names: ["{ZA}","{GN}","other.app"]\n'
             "App Sizes: [5000000,90000000,1]\nApp Data Sizes: [123456,44000000000,2]\n"
             "Cache Sizes: [4096,1100000000,3]\n")


def setup_apps(device):
    device.user_apps([f"package:{ZA} uid:10161", f"package:{GN} uid:10200", f"package:{BOOT} uid:10153",
                      "package:com.termux uid:10153", f"package:{THOR} uid:10300", "package:bad;name uid:10400"])
    device.app_dump(ZA, dump(ZA, 10161, ZA_CODE, 101035, "1.0.10 beta\tx"))
    device.app_dump(GN, dump(GN, 10200, GN_CODE, 42, "0.9", installer="null",
                             splits="[base, config.arm64_v8a]", flags="DEBUGGABLE HAS_CODE"))
    device.app_dump(BOOT, dump(BOOT, 10153, "/data/app/x/com.termux.boot-1", 7, "0.8",
                               extra="    sharedUser=SharedUserSetting{9f8e com.termux/10153}\n"))
    device.put(f"{ZA_CODE}/base.apk", "z" * 5000)
    device.put(f"{GN_CODE}/base.apk", "g" * 300)
    device.put(f"{GN_CODE}/split_config.arm64_v8a.apk", "s" * 45)
    device.put(f"{GN_CODE}/lib/arm64/libx.so", "not an apk")
    device.diskstats(DISKSTATS)


def apps_file(device):
    return device.read(os.path.join(device.here, "savescript_apps.txt"))


def app_lines(device):
    return {f[1]: f for f in (line.split("\t") for line in apps_file(device).splitlines()[1:])}


def test_applist_writes_every_user_app(device):
    setup_apps(device)
    r = device.run("applist")
    assert r.returncode == 0, device.log()
    lines = apps_file(device).splitlines()
    head = lines[0].split("\t")
    assert head[0] == "APPS" and head[1].isdigit() and head[2] == VERSION
    apps = app_lines(device)
    assert [line.split("\t")[1] for line in lines[1:]] == sorted(apps)
    assert all(len(f) == 10 and f[0] == "APP" for f in apps.values())
    assert apps[ZA] == ["APP", ZA, "10161", "101035", "1.0.10 beta x", "com.android.vending", "5000",
                        "123456", "4096", "-"]
    assert apps[GN] == ["APP", GN, "10200", "42", "0.9", "-", "345", "44000000000", "1100000000",
                        "split,debuggable"]
    assert apps[BOOT][9] == "shared_uid"
    # No dumpsys block and no diskstats entry: "-", and the uid from pm.
    assert apps["com.termux"] == ["APP", "com.termux", "10153", "-", "-", "-", "-", "-", "-", "shared_uid"]
    assert apps[THOR][9] == "thorsm"
    assert "bad;name" not in apps
    assert "applist written to" in device.status()["state"] and "(apps: 5)" in device.status()["state"]
    assert not os.path.exists(os.path.join(device.here, "savescript_apps.txt.tmp"))
    assert "pm list packages -3 -U" in device.shim_calls()


def test_applist_without_diskstats_or_apk_folder(device):
    device.user_apps([f"package:{ZA} uid:10161"])
    device.app_dump(ZA, dump(ZA, 10161, "/data/app/gone", 3, "3"))
    assert device.run("applist").returncode == 0, device.log()
    assert app_lines(device)[ZA][6:] == ["-", "-", "-", "-"]


def test_applist_never_reads_apks_outside_data_app(device):
    device.user_apps([f"package:{ZA} uid:10161"])
    device.app_dump(ZA, dump(ZA, 10161, "/data/media/0/Download", 3, "3"))
    device.put("/data/media/0/Download/some.apk", "x" * 10)
    assert device.run("applist").returncode == 0, device.log()
    assert app_lines(device)[ZA][6] == "-"


def test_applist_fails_when_pm_cannot_list(device):
    r = device.run("applist")
    assert r.returncode == 1
    assert device.status()["state"] == "applist failed: pm could not list the apps"
    assert not os.path.exists(os.path.join(device.here, "savescript_apps.txt"))


def request(device, text):
    with open(os.path.join(device.here, "savescript_app_request.txt"), "w", newline="") as f:
        f.write(text)


def test_apprestore_request_needs_a_backup_id(device):
    request(device, f"APP\t{ZA}\n")
    assert device.run("apprestore", "request").returncode == 2
    assert device.status()["state"] == "apprestore failed: the request names no valid backup id"
    request(device, f"APP\t{ZA}\nID\t2026-12-13_120000\n")
    assert device.run("apprestore", "request").returncode == 2
    assert device.status()["state"] == f"apprestore failed: no backup 2026-12-13_120000 of {ZA}"


def test_app_requests_are_checked(device):
    cases = [
        (f"APP\t{THOR}\n", "appbackup failed: ThorSM can't back up or restore itself"),
        (f"APP\t{THOR}.debug\n", "appbackup failed: ThorSM can't back up or restore itself"),
        ("APP\t../../system\n", "appbackup failed: the request names no valid package"),
        ("APP\t\n", "appbackup failed: the request names no valid package"),
        (f"APP\t{ZA}\nGAMEFILES\tall\n", "appbackup failed: GAMEFILES must be skip or keep"),
    ]
    for text, state in cases:
        request(device, text)
        assert device.run("appbackup", "request").returncode == 2, text
        assert device.status()["state"] == state, text
    os.remove(os.path.join(device.here, "savescript_app_request.txt"))
    assert device.run("appbackup", "request").returncode == 2
    assert device.status()["state"].startswith("appbackup failed: cannot read ")
    assert device.run("appbackup", ZA).returncode == 2
    assert device.status()["state"] == "appbackup failed: use appbackup request"


def test_app_commands_need_the_apps_lib(device):
    os.remove(os.path.join(device.here, "savescript_apps.sh"))
    assert device.run("applist").returncode == 1
    assert device.status()["state"] == f"applist failed: savescript_apps.sh is missing from {device.here}"


# ---- appbackup (#90) ----

DEST = "/data/media/0/SaveBackups"
SIG = "signatures=PackageSignatures{8c1e2d0 version:2, signatures:[3c9e5a1f], past signatures:[]}"
PERMS = ("      gids=[3003]\n      runtime permissions:\n"
         "        android.permission.POST_NOTIFICATIONS: granted=true, flags=[ USER_SET|USER_SENSITIVE_WHEN_GRANTED ]\n"
         "        android.permission.READ_MEDIA_IMAGES: granted=false, flags=[ USER_SET ]\n"
         "        com.example.custom_perm.X: granted=true, flags=[ ]\n"
         "      disabledComponents:\n        x.Y\n"
         "    User 10: ceDataInode=1 installed=true\n      runtime permissions:\n"
         "        android.permission.CAMERA: granted=true, flags=[ ]\n")
GH = "gamehub.lite"
GH_CODE = "/data/app/~~G1==/gamehub.lite-H2=="
VC = f"/data/data/{GH}/files/usr/home/virtual_containers/7281/drive_c"


def app_device(device, pkg=ZA, code=ZA_CODE, extra="", listed=True):
    lines = [f"package:{pkg} uid:10161", "package:other.app uid:10500"] if listed else ["package:other.app uid:10500"]
    device.user_apps(lines)
    device.app_dump(pkg, dump(pkg, 10161, code, 101035, "1.0.10", extra=extra + f"    {SIG}\n",
                              splits="[base, config.arm64_v8a]", user0=PERMS))
    device.apk_paths(pkg, [f"{code}/base.apk", f"{code}/split_config.arm64_v8a.apk"])
    device.put(f"{code}/base.apk", "b" * 700)
    device.put(f"{code}/split_config.arm64_v8a.apk", "s" * 30)


def za_files(device):
    d = f"/data/data/{ZA}"
    for path, text in ((f"{d}/shared_prefs/prefs.xml", "<map/>"), (f"{d}/databases/fav.db", "db"),
                       (f"{d}/cache/big.bin", "c" * 100), (f"{d}/code_cache/x.dex", "dex"),
                       (f"/data/user_de/0/{ZA}/files/de.txt", "de"), (f"/data/user_de/0/{ZA}/cache/c", "c"),
                       (f"/data/media/0/Android/data/{ZA}/files/ext.txt", "ext"),
                       (f"/data/media/0/Android/obb/{ZA}/main.1.obb", "obb")):
        device.put(path, text)
    os.mkfifo(device.dev(f"{d}/databases/pipe"))
    here = os.getcwd()
    os.chdir(device.dev(f"{d}/shared_prefs"))
    try:  # a short relative path: a socket path has a length limit
        socket.socket(socket.AF_UNIX).bind("g.sock")
    finally:
        os.chdir(here)


def backups(device, pkg=ZA):
    d = device.dev(f"{DEST}/_apps/{pkg}")
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def members(device, pkg, bid, name):
    with tarfile.open(device.dev(f"{DEST}/_apps/{pkg}/{bid}/{name}")) as t:
        return sorted(m.name.rstrip("/") for m in t.getmembers() if not m.isdir())


def tar_bytes(device, pkg, bid, name):
    """The sizes of the regular files the tar holds: what the count must match."""
    with tarfile.open(device.dev(f"{DEST}/_apps/{pkg}/{bid}/{name}")) as t:
        return sum(m.size for m in t.getmembers() if m.isfile())


def meta(device, pkg, bid):
    text = device.read(device.dev(f"{DEST}/_apps/{pkg}/{bid}/app.meta"))
    return dict(line.split("=", 1) for line in text.splitlines() if not line.startswith("apk=")), \
        [line[4:].split("\t") for line in text.splitlines() if line.startswith("apk=")]


def progress(device):
    return device.read(os.path.join(device.here, "savescript_progress.txt")).rstrip("\n").split("\t")


def test_appbackup_saves_apks_data_ext_and_permissions(device):
    app_device(device)
    za_files(device)
    request(device, f"APP\t{ZA}\r\nOTHER\tignored\r\n")
    r = device.run("appbackup", "request")
    assert r.returncode == 0, device.log()
    [bid] = backups(device)
    assert device.status()["state"].startswith(f"appbackup: {ZA} backed up ({bid}, ")
    base = device.dev(f"{DEST}/_apps/{ZA}/{bid}")
    assert sorted(os.listdir(base)) == ["apk", "app.meta", "data.tar.gz", "ext.tar.gz", "perms.txt"]
    assert sorted(os.listdir(f"{base}/apk")) == ["base.apk", "split_config.arm64_v8a.apk"]
    d = f"data/data/{ZA}"
    assert members(device, ZA, bid, "data.tar.gz") == [
        f"{d}/databases/fav.db", f"{d}/shared_prefs/prefs.xml", f"data/user_de/0/{ZA}/files/de.txt"]
    assert members(device, ZA, bid, "ext.tar.gz") == [
        f"data/media/0/Android/data/{ZA}/files/ext.txt", f"data/media/0/Android/obb/{ZA}/main.1.obb"]
    assert device.read(f"{base}/perms.txt") == (
        "android.permission.POST_NOTIFICATIONS\tUSER_SET|USER_SENSITIVE_WHEN_GRANTED\ncom.example.custom_perm.X\t-\n")
    m, apks = meta(device, ZA, bid)
    assert m["id"] == bid and m["package"] == ZA and m["versionCode"] == "101035" and m["versionName"] == "1.0.10"
    assert m["installer"] == "com.android.vending" and m["signatures"] == "3c9e5a1f"
    assert m["splits"] == "base.apk,split_config.arm64_v8a.apk" and m["flags"] == "split"
    assert m["gamefiles"] == "skip" and m["ext"] == "1" and m["ctl"] == VERSION and m["uid"] == str(os.getuid())
    assert m["apk_bytes"] == "730" and m["data_bytes"] == str(len("<map/>db") + 2) and m["ext_bytes"] == "6"
    assert int(m["data_bytes"]) == tar_bytes(device, ZA, bid, "data.tar.gz")
    assert int(m["ext_bytes"]) == tar_bytes(device, ZA, bid, "ext.tar.gz")
    assert int(m["bytes"]) > 730
    assert [a[:2] for a in apks] == [["base.apk", "700"], ["split_config.arm64_v8a.apk", "30"]]
    assert all(len(a[2]) in (32, 40) for a in apks)
    p = progress(device)
    assert p[0] == "PROGRESS" and p[4:8] == ["appbackup", ZA, bid, "done"] and p[8] == p[9] == str(730 + 10 + 6)
    assert p[10:13] == ["bytes", "1/1", "0"]
    assert f"am force-stop {ZA}" in device.shim_calls()
    assert f"appbackup {ZA} id={bid}" in device.log_lines()[-1]
    device.run("list")
    lines = device.list_lines()
    assert lines == [f"APP {ZA} {bid} {m['time']} {m['bytes']} 1.0.10 split"]
    assert device.status()["state"].endswith("(snapshots: 0)")


def test_appbackup_without_ext_folders(device):
    app_device(device)
    device.put(f"/data/data/{ZA}/files/a", "a")
    request(device, f"APP\t{ZA}\n")
    assert device.run("appbackup", "request").returncode == 0, device.log()
    [bid] = backups(device)
    assert not os.path.exists(device.dev(f"{DEST}/_apps/{ZA}/{bid}/ext.tar.gz"))
    assert meta(device, ZA, bid)[0]["ext"] == "0"


def gamehub(device):
    app_device(device, GH, GH_CODE)
    d = f"/data/data/{GH}/files"
    keep = [f"{d}/settings.json", f"{d}/Steam/userdata/1/2/remote/save.dat", f"{d}/Steam/config/loginusers.vdf",
            f"{VC}/users/steamuser/AppData/Roaming/Balatro/1/save.jkr", f"{VC}/windows/system32/k.dll",
            f"{VC}/ProgramData/Game/save.sav", f"{VC}/Program Files (x86)/Common Files/a.dll",
            f"{VC}/Program Files (x86)/Steam/userdata/123/456/remote/s.bin", f"{VC}/My Games/x.sav",
            f"/data/data/{GH}/files/usr/home/containers/0/drive_c/Program Files/Windows NT/w.txt"]
    skip = [f"{d}/Steam/steamapps/common/Game/game.exe", f"{d}/Steam/steamapps/downloading/1/x",
            f"{VC}/Program Files (x86)/Some Game/game.exe", f"{VC}/Program Files (x86)/Steam/steamapps/common/G/x",
            f"{VC}/Program Files (x86)/[odd] *game?/x", f"/data/data/{GH}/files/usr/home/containers/0/drive_c/Program Files/G2/y"]
    for f in keep + skip:
        device.put(f, "x")
    return [f[1:] for f in keep], [f[1:] for f in skip]


def test_gamefiles_skip_leaves_game_installs_out(device):
    keep, skip = gamehub(device)
    request(device, f"APP\t{GH}\n")
    assert device.run("appbackup", "request").returncode == 0, device.log()
    [bid] = backups(device, GH)
    assert members(device, GH, bid, "data.tar.gz") == sorted(keep)
    assert meta(device, GH, bid)[0]["data_bytes"] == str(len(keep)) == str(tar_bytes(device, GH, bid, "data.tar.gz"))


def test_gamefiles_keep_backs_up_everything(device):
    keep, skip = gamehub(device)
    request(device, f"APP\t{GH}\nGAMEFILES\tkeep\n")
    assert device.run("appbackup", "request").returncode == 0, device.log()
    [bid] = backups(device, GH)
    assert members(device, GH, bid, "data.tar.gz") == sorted(keep + skip)
    assert meta(device, GH, bid)[0]["gamefiles"] == "keep"


SWITCH_PORTS = ("dev.nxnative.android.peanuts", "dev.bananative.android", "dev.asterwake.android")
TID = "0100A3D008C5C000"


def switch_port(device, pkg):
    """A Switch port: saves and settings kept, the recompiled game packs left out."""
    app_device(device, pkg, f"/data/app/~~S1==/{pkg}-T2==")
    e = f"/data/media/0/Android/data/{pkg}/files"
    keep = [f"{e}/saves/{TID}/save.bin", f"{e}/settings.json", f"/data/data/{pkg}/shared_prefs/p.xml"]
    skip = [f"{e}/packs/{TID}/pack.tsv", f"{e}/packs/{TID}/main.orig.bin"]
    for f in keep + skip:
        device.put(f, "x")
    return [f[1:] for f in keep], [f[1:] for f in skip]


@pytest.mark.parametrize("pkg", SWITCH_PORTS)
def test_gamefiles_skip_leaves_switch_packs_out(device, pkg):
    keep, skip = switch_port(device, pkg)
    request(device, f"APP\t{pkg}\n")
    assert device.run("appbackup", "request").returncode == 0, device.log()
    [bid] = backups(device, pkg)
    got = members(device, pkg, bid, "data.tar.gz") + members(device, pkg, bid, "ext.tar.gz")
    assert sorted(got) == sorted(keep)
    request(device, f"APP\t{pkg}\nGAMEFILES\tkeep\n")
    assert device.run("appbackup", "request").returncode == 0, device.log()
    [new] = [b for b in backups(device, pkg) if b != bid]
    assert sorted(skip) == [m for m in members(device, pkg, new, "ext.tar.gz") if "/packs/" in m]


def test_appbackup_refusals(device):
    app_device(device, extra="    sharedUser=SharedUserSetting{9f8e com.termux/10161}\n")
    device.put(f"/data/data/{ZA}/files/a", "a")
    request(device, f"APP\t{ZA}\n")
    assert device.run("appbackup", "request").returncode == 3
    assert device.status()["state"] == (f"appbackup failed: {ZA} shares its user id with other apps, "
                                        "so it can't be backed up on its own")
    app_device(device, listed=False)
    assert device.run("appbackup", "request").returncode == 3
    assert device.status()["state"] == f"appbackup failed: {ZA} is a system app or isn't installed"
    device.uninstalled(ZA)
    assert device.run("appbackup", "request").returncode == 3
    assert device.status()["state"] == f"appbackup failed: {ZA} is not installed"
    assert progress(device)[7:10] == ["failed", "0", "0"] and progress(device)[12] == "3"
    assert backups(device) == []
    assert not any(c.startswith("am force-stop") for c in device.shim_calls())


def test_appbackup_needs_free_space(device):
    app_device(device)
    device.put(f"/data/data/{ZA}/files/a", "a")
    device.free_kb(1000)
    request(device, f"APP\t{ZA}\n")
    assert device.run("appbackup", "request").returncode == 1
    assert device.status()["state"].startswith("appbackup failed: not enough free space in /sdcard/SaveBackups")
    assert backups(device) == []


def test_failed_backup_leaves_nothing(device):
    app_device(device)
    device.put(f"/data/data/{ZA}/files/a", "a")
    device.tar_create_fails()
    request(device, f"APP\t{ZA}\n")
    assert device.run("appbackup", "request").returncode == 1
    assert device.status()["state"].startswith("appbackup failed: data: tar failed")
    assert backups(device) == []
    assert progress(device)[7] == "failed"


def test_appbackup_keeps_app_keep_backups(device):
    app_device(device)
    device.put(f"/data/data/{ZA}/files/a", "a")
    for i in range(1, 4):
        device.put(f"{DEST}/_apps/{ZA}/2020-01-0{i}_000000/app.meta", f"id=2020-01-0{i}_000000\ntime={i}\n")
    device.put(f"{DEST}/_apps/{ZA}/2020-01-04_000000.part/apk/base.apk", "half")
    device.put(f"{DEST}/_apps/{ZA}/notes/keep.txt", "not a backup")
    request(device, f"APP\t{ZA}\n")
    assert device.run("appbackup", "request").returncode == 0, device.log()
    got = backups(device)
    assert got[:2] == ["2020-01-02_000000", "2020-01-03_000000"] and got[-1] == "notes" and len(got) == 4
    assert f"prune _apps/{ZA} removed=1" in device.log()


def test_prune_and_list_skip_the_apps_folder(device):
    for i in range(12):
        device.put(f"{DEST}/_apps/2020-01-{i + 1:02d}_000000.meta", f"id=x\ntime={i}\nmanifest:\n")
        device.put(f"{DEST}/_apps/2020-01-{i + 1:02d}_000000.tar.gz", "x")
    assert device.run("prune").returncode == 0
    assert len([n for n in os.listdir(device.dev(f"{DEST}/_apps")) if n.endswith(".meta")]) == 12
    device.run("list")
    assert device.list_lines() == []


def test_size_count_survives_a_command_line_limit(device):
    """On the Thor, find -exec stat {} + made batches the kernel refused, and their sizes were
    lost: a 19 GB data folder counted as 6 GB. Here stat refuses a command line over 70000
    bytes the same way; the count must still match what the tar holds."""
    real = shutil.which("stat")
    device.shim("stat", f'n=$(printf "%s " "$@" | wc -c)\n'
                        f'if [ "$n" -gt 70000 ]; then echo "stat: Argument list too long" >&2; exit 126; fi\n'
                        f'exec "{real}" "$@"\n')
    app_device(device, GH, GH_CODE)
    deep = f"{VC}/users/steamuser/AppData/Roaming/" + "/".join(["a_rather_long_folder_name_for_a_game"] * 3)
    for i in range(900):
        device.put(f"{deep}/save_slot_with_a_long_name_{i:04d}.sav", "x" * (i % 7 + 1))
    request(device, f"APP\t{GH}\n")
    assert device.run("appbackup", "request").returncode == 0, device.log()
    [bid] = backups(device, GH)
    assert int(meta(device, GH, bid)[0]["data_bytes"]) == tar_bytes(device, GH, bid, "data.tar.gz") > 0


def test_size_count_fails_when_a_size_is_missing(device):
    real = shutil.which("stat")
    device.shim("stat", f'case "$*" in *lost.bin*) exit 1 ;; esac\nexec "{real}" "$@"\n')
    app_device(device)
    device.put(f"/data/data/{ZA}/files/a", "a")
    device.put(f"/data/data/{ZA}/files/lost.bin", "b")
    request(device, f"APP\t{ZA}\n")
    assert device.run("appbackup", "request").returncode == 1
    assert device.status()["state"] == "appbackup failed: cannot measure the app's data"
    assert backups(device) == []


def test_size_count_past_4_gib(device):
    """Sparse files: 3 x 3 GiB, summed without 32-bit math (mksh's numbers are 32 bits)."""
    for i in range(3):
        with open(device.put(f"/data/data/{ZA}/files/big{i}.img", ""), "wb") as f:
            f.truncate(3 * 2 ** 30)
    w = device.dev("/data/local/tmp/savescript/work.test")
    os.makedirs(w)
    with open(f"{w}/srcs", "w") as f:
        f.write(f"data/data/{ZA}\n")
    open(f"{w}/excl", "w").close()
    script = ('SAVESCRIPT_LIB=1 . ./savescript_ctl.sh; mkdir -p "$R$RUN"; detect_tools; '
              f'W="{w}"; . ./savescript_appbackup.sh; app_src_bytes')
    r = subprocess.run([SHELL, "-c", script], cwd=device.here, env=device.env(), capture_output=True, text=True)
    assert r.stdout.strip() == str(9 * 2 ** 30), r.stderr
