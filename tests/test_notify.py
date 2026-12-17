"""Sync notifications (#113): savescript_notify.sh posts through cmd notification."""
import os
import subprocess

from harness import RUN, SHELL

TAB = "\t"


def notify(device, script):
    """Runs script with savescript_ctl.sh's functions loaded (as the watcher does)."""
    os.makedirs(device.dev(RUN), exist_ok=True)
    body = f'SAVESCRIPT_LIB=1; . ./savescript_ctl.sh; load_conf; {script}; echo "rc=$?"'
    return subprocess.run([SHELL, "-c", body, "./savescript_ctl.sh"], cwd=device.here, env=device.env(),
                          capture_output=True, text=True, timeout=60)


def games(device, lines):
    with open(os.path.join(device.here, "savescript_games.txt"), "w") as f:
        f.write("GAMES\t1700000000\t0.1.11\n")
        f.writelines(TAB.join(line) + "\n" for line in lines)


def test_posts_tag_title_and_text(device):
    r = notify(device, "ss_notify savescript_sync_g1 'Syncing Mario' \"Wait before opening Banana Native\"")
    assert r.stdout.strip() == "rc=0", r.stderr
    assert device.cmd_calls() == ["notification post -S bigtext -t Syncing Mario -- savescript_sync_g1 Wait before opening Banana Native"]
    assert "warn notify" not in device.log()


def test_no_title_leaves_out_the_title_flag(device):
    r = notify(device, "ss_notify t1 '' 'Done'")
    assert r.stdout.strip() == "rc=0"
    assert device.cmd_calls() == ["notification post -S bigtext -- t1 Done"]


def test_sync_notify_0_posts_nothing(device):
    device.conf(open(os.path.join(device.here, "savescript.conf")).read() + "SYNC_NOTIFY=0\n")
    r = notify(device, "ss_notify t1 Title Text; sync_notify start g1 bananative asterwake 0100ABCD12345000")
    assert r.stdout.strip() == "rc=0"
    assert device.cmd_calls() == []


def test_failing_cmd_never_fails_the_caller_and_warns_once(device):
    device.cmd_fails()
    r = notify(device, "ss_notify t1 Title Text && ss_notify t2 Title Text && echo after")
    assert r.stdout.split() == ["after", "rc=0"]
    assert len(device.cmd_calls()) == 2
    warns = [line for line in device.log_lines() if "warn notify" in line]
    assert len(warns) == 1 and warns[0].endswith("warn notify t1 rc=255 Error occurred. Check logcat for details.")


def test_missing_cmd_never_fails_the_caller(device):
    os.remove(os.path.join(device.shims, "cmd"))
    body = 'PATH=/nonexistent; ss_notify t1 Title Text'
    r = notify(device, body)
    assert r.stdout.strip() == "rc=0"
    assert [line for line in device.log_lines() if "warn notify" in line][0].endswith("warn notify t1 no cmd")


def test_bad_tag_posts_nothing(device):
    r = notify(device, "ss_notify 'a b' Title Text")
    assert r.stdout.strip() == "rc=0"
    assert device.cmd_calls() == []


def test_cancel_returns_0(device):
    r = notify(device, "ss_notify_cancel t1")
    assert r.stdout.strip() == "rc=0"


def test_game_name_from_the_games_file_else_the_key(device):
    games(device, [
        ("EMU", "bananative", "scanned", "1700000000"),
        ("GAME", "bananative", "0100ABCD12345000", "save", "10", "1700000000", "/x", "Super Game"),
        ("GAME", "bananative", "0100EEEE00000000", "save", "10", "1700000000", "/y", "-"),
    ])
    r = notify(device, "sync_game_name bananative 0100ABCD12345000; sync_game_name bananative 0100EEEE00000000; "
                       "sync_game_name asterwake 0100ABCD12345000")
    assert r.stdout.splitlines() == ["Super Game", "0100EEEE00000000", "0100ABCD12345000", "rc=0"]


def test_sync_notify_messages(device):
    games(device, [("GAME", "asterwake", "0100ABCD12345000", "save", "10", "1700000000", "/x", "Super Game")])
    r = notify(device, "sync_notify start g1 bananative asterwake 0100ABCD12345000; "
                       "sync_notify pending g1 bananative asterwake 0100ABCD12345000; "
                       "sync_notify done g1 bananative asterwake 0100ABCD12345000; "
                       "sync_notify conflict g2 asterwake bananative 0100FFFF00000000")
    assert r.stdout.strip() == "rc=0"
    assert device.cmd_calls() == [
        "notification post -S bigtext -t Syncing Super Game -- savescript_sync_g1 Wait before opening Asterwake",
        "notification post -S bigtext -t Super Game -- savescript_sync_g1 Close Asterwake to get your latest save",
        "notification post -S bigtext -- savescript_sync_g1 Super Game is ready in Asterwake",
        "notification post -S bigtext -- savescript_sync_g2 0100FFFF00000000 has different progress in both apps. Choose in ThorSM.",
    ]


def test_sync_notify_shrink(device):
    games(device, [("GAME", "asterwake", "0100ABCD12345000", "save", "10", "1700000000", "/x", "Super Game")])
    r = notify(device, "sync_notify shrink g1 asterwake bananative 0100ABCD12345000")
    assert r.stdout.strip() == "rc=0"
    assert device.cmd_calls() == [
        "notification post -S bigtext -- savescript_sync_g1 Super Game in Asterwake looks smaller than in Banana Native,"
        " so nothing was copied. Choose in ThorSM.",
    ]


def test_sync_notify_error_replaces_on_the_same_tag(device):
    games(device, [("GAME", "bananative", "0100ABCD12345000", "save", "10", "1700000000", "/x", "Super Game")])
    r = notify(device, "sync_notify start g1 bananative asterwake 0100ABCD12345000; "
                       "sync_notify error g1 bananative asterwake 0100ABCD12345000")
    assert r.stdout.strip() == "rc=0"
    assert device.cmd_calls() == [
        "notification post -S bigtext -t Syncing Super Game -- savescript_sync_g1 Wait before opening Asterwake",
        "notification post -S bigtext -- savescript_sync_g1 Super Game didn't sync. Open ThorSM to try again.",
    ]
