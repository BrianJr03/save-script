"""New emulators on upgrade (#64): "start" adds the EMU_ lines a newer savescript.conf.example
has and the user's savescript.conf has never had, enables them once (unless the example adds
them off, #103), and never touches any other line or adds one again."""
import hashlib
import os
import re

from harness import RUN

NEW = ("peanuts", "bananative", "gamehub_lite", "gamenative", "droiddeck")
# Every id a 0.1.3 conf gets, in the example's order: Asterwake (0.1.10) is added off.
ALL = ("peanuts", "bananative", "asterwake", "gamehub_lite", "gamenative", "droiddeck")
OFF = " (off: asterwake)"
ADDED = " config: added " + " ".join(ALL) + OFF


def example(device):
    return open(os.path.join(device.here, "savescript.conf.example"), newline="").read()


def old_conf(device, enabled=None, eol="\n"):
    """A savescript.conf made from an example without Peanuts, Banana (new in 0.1.4), GameHub
    Lite and GameNative (new in 0.1.5), DroidDeck (new in 0.1.6) and Asterwake (new, off, in
    0.1.10): a 0.1.3 one, with the user's own edits."""
    lines = []
    for line in example(device).split("\n"):
        if re.match(r"EMU_(peanuts|bananative|asterwake|gamehub_lite|gamenative|droiddeck)=", line) or \
                line.startswith("# new emulators "):
            continue
        if line.startswith("ENABLED="):
            line = enabled if enabled is not None else line.replace("," + ",".join(NEW), "") + "   # mine"
        lines.append(line)
    text = "\n".join(lines).replace("DEST=/sdcard/SaveBackups", "DEST=/storage/3A0D-5000/SaveBackups")
    text += 'GAMES_dolphin="SMNE|_shared"\n# my own note\n'
    return text.replace("\n", eol)


def write_conf(device, text):
    path = os.path.join(device.here, "savescript.conf")
    with open(path, "w", newline="") as f:
        f.write(text)
    return path


def read_conf(device):
    return open(os.path.join(device.here, "savescript.conf"), newline="").read()


def ex_line(device, emu):
    return next(line for line in example(device).split("\n") if line.startswith(f"EMU_{emu}="))


def added(device):
    return [line for line in device.log_lines() if " config: added " in line]


def start(device, **kw):
    r = device.run("start", **kw)
    assert r.returncode == 0, r.stdout + r.stderr + device.log()


def test_upgrade_adds_and_enables_new_emulators_once(device):
    before = old_conf(device)
    path = write_conf(device, before)
    os.chmod(path, 0o640)
    start(device)
    after = read_conf(device)
    assert added(device)[0].endswith(ADDED)
    # Every line but ENABLED is as it was, and the new lines come after them.
    old_lines = before.split("\n")[:-1]
    new_lines = after.split("\n")
    for i, line in enumerate(old_lines):
        if line.startswith("ENABLED="):
            assert new_lines[i] == line.replace("   # mine", "," + ",".join(NEW) + "   # mine"), new_lines[i]
        else:
            assert new_lines[i] == line, (i, line, new_lines[i])
    tail = new_lines[len(old_lines):]
    assert "# savescript added: " + " ".join(ALL) in tail
    assert "# Turned off (not in ENABLED) until you turn them on: asterwake" in tail
    assert tail[-len(ALL) - 1:] == [ex_line(device, e) for e in ALL] + [""], tail
    assert oct(os.stat(path).st_mode & 0o777) == oct(0o640)
    assert not [f for f in os.listdir(device.here) if ".new." in f]
    # The run folder's copy (what the watcher reads) is the updated one.
    assert open(device.dev(f"{RUN}/savescript.conf"), newline="").read() == after
    # Again: nothing changes and nothing is logged.
    device.run("stop")
    start(device)
    assert read_conf(device) == after and len(added(device)) == 1


def test_a_removed_emulator_stays_removed(device):
    write_conf(device, old_conf(device))
    start(device)
    text = read_conf(device).replace(ex_line(device, "peanuts") + "\n", "")
    write_conf(device, text)
    device.run("stop")
    start(device)
    assert read_conf(device) == text and len(added(device)) == 1


def test_an_emulator_commented_out_by_the_user_is_not_added(device):
    text = old_conf(device) + "#" + ex_line(device, "peanuts") + "\n"
    write_conf(device, text)
    start(device)
    assert added(device)[0].endswith(" config: added bananative asterwake gamehub_lite gamenative droiddeck" + OFF)
    assert "\nEMU_peanuts=" not in read_conf(device)


def test_empty_enabled_means_all_and_stays_empty(device):
    before = old_conf(device, enabled="ENABLED=")
    write_conf(device, before)
    start(device)
    after = read_conf(device)
    assert "\nENABLED=\n" in after and after.startswith(before)
    assert "\nEMU_bananative=" in after and added(device)
    # Empty means all, so Asterwake is on here even though it is added off.
    assert "\nEMU_asterwake=" in after


def test_crlf_conf_gets_crlf_lines(device):
    before = old_conf(device, eol="\r\n")
    write_conf(device, before)
    start(device)
    after = read_conf(device)
    assert after.split("\r\n")[-2] == ex_line(device, NEW[-1])
    assert "\n" not in after.replace("\r\n", "")
    assert sum(1 for a, b in zip(before.split("\r\n"), after.split("\r\n")) if a != b) == 1  # ENABLED only


def test_no_conf_means_no_change(device):
    os.remove(os.path.join(device.here, "savescript.conf"))
    ex = hashlib.sha256(example(device).encode()).hexdigest()
    start(device)
    assert not os.path.exists(os.path.join(device.here, "savescript.conf"))
    assert hashlib.sha256(example(device).encode()).hexdigest() == ex
    assert not added(device)


def test_the_example_itself_is_never_changed(device):
    write_conf(device, old_conf(device))
    ex = example(device)
    start(device)
    assert example(device) == ex
    assert example(device).count("EMU_peanuts=") == 1


def test_start_from_the_run_folder_updates_the_conf_in_here(device):
    """The watcher's way: the run folder's code, with SAVESCRIPT_HERE naming the folder."""
    write_conf(device, old_conf(device))
    os.remove(os.path.join(device.here, "savescript.conf"))
    start(device)  # installs the code into the run folder; no conf, nothing added
    device.run("stop")
    write_conf(device, old_conf(device))
    device.extra_env["SAVESCRIPT_HERE"] = device.here
    start(device, folder=device.dev(RUN))
    assert added(device)[0].endswith(ADDED)
    assert "\nEMU_bananative=" in read_conf(device)
    assert not os.path.exists(device.dev(f"{RUN}/savescript.conf")) or \
        "\nEMU_bananative=" in open(device.dev(f"{RUN}/savescript.conf")).read()


def test_an_emulator_removed_before_the_update_is_not_added(device):
    """Only emulators the example lists as new are added: an older one the user deleted
    (Azahar Plus here) stays deleted."""
    text = "\n".join(line for line in old_conf(device).split("\n")
                     if not re.match(r"(EMU|EXCLUDE)_azaharplus=", line))
    write_conf(device, text)
    start(device)
    assert added(device)[0].endswith(ADDED)
    assert "EMU_azaharplus=" not in read_conf(device)


def test_a_conf_made_from_this_example_keeps_its_deletions(device):
    """A conf copied from this example has the "# new emulators" line itself: an
    emulator its user deleted is never added."""
    text = example(device).replace(ex_line(device, "peanuts") + "\n", "")
    write_conf(device, text)
    start(device)
    assert read_conf(device) == text and not added(device)


def test_new_emulators_of_every_newer_version_are_added(device):
    """Upgrading over several versions: each version's "# new emulators" line counts."""
    write_conf(device, old_conf(device))  # from 0.1.3, before all four
    ex = example(device) + '\n# new emulators in 0.1.6: futureemu\nEMU_futureemu="org.example.future|/sdcard/Future|-"\n'
    with open(os.path.join(device.here, "savescript.conf.example"), "w") as f:
        f.write(ex)
    start(device)
    assert added(device)[0].endswith(" config: added " + " ".join(ALL) + " futureemu" + OFF)
    conf = read_conf(device)
    assert conf.rstrip("\n").endswith('EMU_futureemu="org.example.future|/sdcard/Future|-"')
    assert "," + ",".join(NEW) + ",futureemu" in conf


# ---- emulators added off (#103) ------------------------------------------------------------


def conf_019(device):
    """A savescript.conf made from the 0.1.9 example: everything but Asterwake, with the
    user's own ENABLED."""
    lines = [line for line in example(device).split("\n")
             if not line.startswith("EMU_asterwake=") and not line.startswith("# new emulators off in ")]
    text = "\n".join(lines)
    return re.sub(r"^ENABLED=.*$", "ENABLED=dolphin,bananative", text, flags=re.M)


def test_an_off_emulator_is_added_but_not_enabled(device):
    before = conf_019(device)
    write_conf(device, before)
    start(device)
    after = read_conf(device)
    assert added(device)[0].endswith(" config: added asterwake" + OFF)
    assert after.startswith(before)
    assert re.findall(r"^ENABLED=.*$", after, re.M) == ["ENABLED=dolphin,bananative"]
    tail = after[len(before):].split("\n")
    assert any("turned off (not" in line for line in tail)
    assert not any("turned on but" in line for line in tail)
    assert tail[-3:] == ["# savescript added: asterwake", ex_line(device, "asterwake"), ""], tail
    # Again: nothing changes.
    device.run("stop")
    start(device)
    assert read_conf(device) == after and len(added(device)) == 1


def test_an_off_emulator_the_user_deleted_is_not_added_again(device):
    write_conf(device, conf_019(device))
    start(device)
    text = read_conf(device).replace(ex_line(device, "asterwake") + "\n", "")
    write_conf(device, text)
    device.run("stop")
    start(device)
    assert read_conf(device) == text and len(added(device)) == 1


def test_a_conf_with_the_off_line_keeps_its_deletion(device):
    """A conf copied from this example has the "# new emulators off" line: deleting
    Asterwake's line keeps it deleted."""
    text = example(device).replace(ex_line(device, "asterwake") + "\n", "")
    write_conf(device, text)
    start(device)
    assert read_conf(device) == text and not added(device)


def test_on_and_off_lines_together(device):
    """A newer "# new emulators in" line still enables its ids; the off one never does."""
    write_conf(device, conf_019(device))
    ex = example(device) + '\n# new emulators in 0.1.11: futureemu\nEMU_futureemu="org.example.future|/sdcard/Future|-"\n'
    with open(os.path.join(device.here, "savescript.conf.example"), "w") as f:
        f.write(ex)
    start(device)
    assert added(device)[0].endswith(" config: added asterwake futureemu" + OFF)
    conf = read_conf(device)
    assert re.findall(r"^ENABLED=.*$", conf, re.M) == ["ENABLED=dolphin,bananative,futureemu"]
    assert "\n# Turned off (not in ENABLED) until you turn them on: asterwake\n" in conf
    assert "\nEMU_asterwake=" in conf and conf.rstrip("\n").endswith('EMU_futureemu="org.example.future|/sdcard/Future|-"')
