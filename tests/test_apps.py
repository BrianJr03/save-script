"""Whole app backups (#88): the app list and the appbackup/apprestore request stubs."""
import os

from test_games import VERSION

ZA = "ru.zdevs.zarchiver"
ZA_CODE = "/data/app/~~Q1w2==/ru.zdevs.zarchiver-A1b2=="
GN = "app.gamenative"
GN_CODE = "/data/app/~~Z9y8==/app.gamenative-C3d4=="
BOOT = "com.termux.boot"
THOR = "jr.brian.thorsm"


def dump(pkg, uid, code, vc, vn, installer="com.android.vending", extra="", splits="[base]", flags="HAS_CODE"):
    """dumpsys package <pkg> as Android 13 prints it (the parts SaveScript reads), with a
    later section that repeats some keys."""
    return (f"Activity Resolver Table:\n  Non-Data Actions:\n      android.intent.action.MAIN:\n\n"
            f"Packages:\n  Package [{pkg}] (1a2b3c):\n    userId={uid}\n{extra}"
            f"    pkg=Package{{4d5e6f {pkg}}}\n    codePath={code}\n    resourcePath={code}\n"
            f"    versionCode={vc} minSdk=21 targetSdk=33\n    versionName={vn}\n    splits={splits}\n"
            f"    apkSigningVersion=2\n    flags=[ {flags} ALLOW_CLEAR_USER_DATA ]\n"
            f"    installerPackageName={installer}\n    User 0: ceDataInode=1234 installed=true\n\n"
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


def test_appbackup_request_is_not_available_yet(device):
    request(device, f"APP\t{ZA}\r\nGAMEFILES\tkeep\r\nOTHER\tignored\r\n")
    r = device.run("appbackup", "request")
    assert r.returncode == 1
    assert device.status()["state"] == f"appbackup: not available yet in SaveScript {VERSION} ({ZA})"
    assert device.log_lines()[-1].endswith(f"appbackup {ZA} not available yet")


def test_apprestore_request_needs_a_backup_id(device):
    request(device, f"APP\t{ZA}\n")
    assert device.run("apprestore", "request").returncode == 2
    assert device.status()["state"] == "apprestore failed: the request names no valid backup id"
    request(device, f"APP\t{ZA}\nID\t2026-12-13_120000\n")
    assert device.run("apprestore", "request").returncode == 1
    assert device.status()["state"].startswith("apprestore: not available yet")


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
