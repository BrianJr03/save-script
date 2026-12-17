"""Sync messages (#113, #123): savescript_notify.sh sends ThorSM a broadcast that it shows
as a toast, to each installed ThorSM package."""
import os
import subprocess

from harness import RUN, SHELL

TAB = "\t"
ACTION = "jr.brian.thorsm.action.SCRIPT_TOAST"
REL = "jr.brian.thorsm"
DBG = "jr.brian.thorsm.debug"
KEY = "0100ABCD12345000"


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


def toast(pkg, text):
    return f"broadcast -a {ACTION} -p {pkg} -f 0x20 --es text {text}"


def toasts(device):
    return [c for c in device.am_calls() if c.startswith("broadcast")]


def only_release(device):
    device.uninstalled(DBG)


def am_args(device):
    """An am that records each call's arguments one per line, a call ending with ===."""
    out = os.path.join(device.tmp, "am_args")
    device.shim("am", f'for a in "$@"; do printf "%s\\n" "$a" >> "{out}"; done; echo === >> "{out}"\n')
    return out


def test_toast_goes_to_each_installed_thorsm(device):
    r = notify(device, "ss_toast 'Mario Kart World is ready in Banana Native'")
    assert r.stdout.strip() == "rc=0", r.stderr
    assert toasts(device) == [toast(REL, "Mario Kart World is ready in Banana Native"),
                              toast(DBG, "Mario Kart World is ready in Banana Native")]
    assert "warn notify" not in device.log()
    assert device.cmd_calls() == []


def test_only_the_installed_package_gets_it(device):
    only_release(device)
    notify(device, "ss_toast Done")
    assert toasts(device) == [toast(REL, "Done")]
    device.uninstalled(REL)
    open(device.shimlog, "w").close()
    r = notify(device, "ss_toast Done")
    assert r.stdout.strip() == "rc=0"
    assert toasts(device) == []
    assert "warn notify" not in device.log()


def test_installed_packages_are_looked_up_once_per_run(device):
    notify(device, "ss_toast One; ss_toast Two")
    assert len([c for c in device.shim_calls() if c.startswith("pm path jr.brian.thorsm")]) == 2
    assert len(toasts(device)) == 4


def test_text_is_one_argument_and_never_evaluated(device):
    only_release(device)
    out = am_args(device)
    name = "Zelda: \"Tears\" $(touch pwned) `touch pwned2` *  'x'; rm"
    games(device, [("GAME", "bananative", KEY, "save", "10", "1700000000", "/x", name)])
    r = notify(device, f"sync_notify done g1 bananative asterwake {KEY}")
    assert r.stdout.strip() == "rc=0", r.stderr
    args = device.read(out).split("\n")[:-1]
    assert args == ["broadcast", "-a", ACTION, "-p", REL, "-f", "0x20", "--es", "text",
                    f"{name} is ready in Asterwake", "==="]
    assert not os.path.exists(os.path.join(device.here, "pwned"))
    assert not os.path.exists(os.path.join(device.here, "pwned2"))


def test_line_breaks_become_spaces(device):
    only_release(device)
    out = am_args(device)
    notify(device, "ss_toast \"$(printf 'one\\ntwo\\tthree')\"")
    assert device.read(out).split("\n")[9] == "one two three"


def test_sync_notify_0_sends_nothing(device):
    device.conf(open(os.path.join(device.here, "savescript.conf")).read() + "SYNC_NOTIFY=0\n")
    r = notify(device, f"ss_toast Text; sync_notify start g1 bananative asterwake {KEY}")
    assert r.stdout.strip() == "rc=0"
    assert device.am_calls() == []
    assert not [c for c in device.shim_calls() if c.startswith("pm ")]


def test_failing_am_never_fails_the_caller_and_warns_once(device):
    device.am_fails()
    r = notify(device, "ss_toast One && ss_toast Two && echo after")
    assert r.stdout.split() == ["after", "rc=0"]
    assert len(toasts(device)) == 4
    warns = [line for line in device.log_lines() if "warn notify" in line]
    assert len(warns) == 1 and warns[0].endswith(f"warn notify {REL} rc=255 Error: broadcast failed"), warns


def test_missing_am_never_fails_the_caller(device):
    r = notify(device, "PATH=/nonexistent; ss_toast Text")
    assert r.stdout.strip() == "rc=0"
    assert [line for line in device.log_lines() if "warn notify" in line][0].endswith("warn notify no am")


def test_empty_text_sends_nothing(device):
    r = notify(device, "ss_toast ''")
    assert r.stdout.strip() == "rc=0"
    assert device.am_calls() == []


def test_game_name_from_the_games_file_else_the_key(device):
    games(device, [
        ("EMU", "bananative", "scanned", "1700000000"),
        ("GAME", "bananative", KEY, "save", "10", "1700000000", "/x", "Super Game"),
        ("GAME", "bananative", "0100EEEE00000000", "save", "10", "1700000000", "/y", "-"),
    ])
    r = notify(device, f"sync_game_name bananative {KEY}; sync_game_name bananative 0100EEEE00000000; "
                       f"sync_game_name asterwake {KEY}")
    assert r.stdout.splitlines() == ["Super Game", "0100EEEE00000000", KEY, "rc=0"]


def test_sync_notify_messages(device):
    only_release(device)
    games(device, [("GAME", "asterwake", KEY, "save", "10", "1700000000", "/x", "Super Game")])
    r = notify(device, f"sync_notify start g1 bananative asterwake {KEY}; "
                       f"sync_notify pending g1 bananative asterwake {KEY}; "
                       f"sync_notify done g1 bananative asterwake {KEY}; "
                       "sync_notify conflict g2 asterwake bananative 0100FFFF00000000; "
                       f"sync_notify shrink g1 asterwake bananative {KEY}; "
                       f"sync_notify error g1 bananative asterwake {KEY}")
    assert r.stdout.strip() == "rc=0"
    assert toasts(device) == [
        toast(REL, "Syncing Super Game. Wait before opening Asterwake"),
        toast(REL, "Super Game. Close Asterwake to get your latest save"),
        toast(REL, "Super Game is ready in Asterwake"),
        toast(REL, "0100FFFF00000000 has different progress in both apps. Choose in ThorSM."),
        toast(REL, "Super Game in Asterwake looks smaller than in Banana Native, so nothing was copied. Choose in ThorSM."),
        toast(REL, "Super Game didn't sync. Open ThorSM to try again."),
    ]
