"""Per-game backup: GAMES_<emu> picks the units (from the games scanners) a snapshot takes.
No sleeps: every check is on what one run wrote."""
import os
import re
import tarfile

import pytest

DEST = "/data/media/0/SaveBackups"
RA = "/data/media/0/RetroArch"
FUSION = "mGBA/Metroid Fusion (USA)"
ZELDA = "mGBA/Zelda [!]"
SUPER = "Snes9x/Super Metroid (USA)"
FILES = {
    f"{RA}/saves/{FUSION}.srm": "fusion",
    f"{RA}/saves/{ZELDA}.srm": "zelda",
    f"{RA}/saves/{SUPER}.srm": "super",
    f"{RA}/saves/{SUPER}.rtc": "clock",
    f"{RA}/saves/PPSSPP/SYSTEM/x.bin": "core data",
    f"{RA}/states/{FUSION}.state1": "fusion state",
}


def ra(device, games=None, extra=""):
    """RetroArch (its real resolver and scanner) as the only emulator, with GAMES_ra."""
    line = "" if games is None else f'GAMES_ra="{games}"\n'
    device.conf(f'SETTLE=0\nSTATES=0\nENABLED=ra\nEMU_ra="com.retroarch|@retroarch_saves|@retroarch_states"\n'
                f"{line}{extra}")
    for path, text in FILES.items():
        device.put(path, text)


def names(device, emu, snap):
    """Every file in a snapshot, tar or folder, as device paths."""
    base = device.dev(f"{DEST}/{emu}/{snap}")
    if os.path.isdir(base):
        return sorted("/" + os.path.relpath(os.path.join(d, f), base) for d, _, fs in os.walk(base) for f in fs)
    return ["/" + n for n in device.archive_names(emu, snap)]


def lines(device, pattern):
    return [x for x in device.log_lines() if re.search(pattern, x)]


def new_keys(device, emu="ra"):
    """The keys of the "new <emu> <key>" log lines, in order."""
    return [x.split(" ", 4)[4] for x in lines(device, rf" new {emu} ")]


def seen(device, emu="ra"):
    """.games_seen: the GAMES value it was seeded for, and the keys in it."""
    rows = open(device.dev(f"{DEST}/{emu}/.games_seen")).read().splitlines()
    assert rows[0].startswith("\tGAMES\t"), rows
    return rows[0][len("\tGAMES\t"):], sorted(rows[1:])


def test_unset_games_backs_up_nothing(device):
    ra(device)
    assert device.run("now").returncode == 0, device.log()
    assert device.snaps("ra") == []
    assert len(lines(device, r" skip ra no games chosen$")) == 1
    assert device.status()["state"].startswith("now: 0 backed up, 1 unchanged, 0 missing")
    device.run("report")
    assert "  games (none chosen: nothing is backed up)" in device.report()


def test_empty_games_backs_up_nothing(device):
    ra(device, games="")
    device.run("now")
    assert device.snaps("ra") == [] and lines(device, r" skip ra no games chosen$")


@pytest.mark.parametrize("fmt", ["tgz", "dir"])
def test_only_the_chosen_games_are_backed_up(device, fmt):
    ra(device, games=f"{FUSION}|{SUPER}")
    if fmt == "dir":
        device.no_tar()
    assert device.run("now").returncode == 0, device.log()
    snap = device.snaps("ra")[0]
    assert names(device, "ra", snap) == sorted([f"{RA}/saves/{FUSION}.srm", f"{RA}/saves/{SUPER}.srm",
                                                f"{RA}/saves/{SUPER}.rtc"])
    fields, _ = device.meta("ra", snap)
    assert fields["games"] == f"{FUSION}|{SUPER}" and fields["states"] == "0"
    # The first run after choosing records the games not chosen without a log line.
    assert new_keys(device) == []
    assert seen(device) == (f"{FUSION}|{SUPER}", sorted([FUSION, SUPER, ZELDA, "_shared"]))


@pytest.mark.parametrize("fmt", ["tgz", "dir"])
def test_shared_data_without_the_games_not_chosen(device, fmt):
    # _shared is the whole folder: the games inside it that aren't chosen stay out,
    # including one whose name is a glob ([!]).
    ra(device, games=f"_shared|{FUSION}")
    if fmt == "dir":
        device.no_tar()
    assert device.run("now").returncode == 0, device.log()
    snap = device.snaps("ra")[0]
    assert names(device, "ra", snap) == sorted([f"{RA}/saves/{FUSION}.srm", f"{RA}/saves/PPSSPP/SYSTEM/x.bin"])
    assert device.meta("ra", snap)[0]["games"] == f"_shared|{FUSION}"


def test_games_not_chosen_never_count_as_a_change(device):
    ra(device, games=FUSION)
    device.run("now")
    device.put(f"{RA}/saves/{ZELDA}.srm", "zelda, further")
    device.put(f"{RA}/saves/PPSSPP/SYSTEM/x.bin", "core data, changed")
    device.run("now")
    assert device.log_lines()[-1].endswith(" skip ra unchanged") and len(device.snaps("ra")) == 1
    device.put(f"{RA}/saves/{FUSION}.srm", "fusion, further")
    device.run("now")
    assert re.search(r" backup ra snap=\S+ files=1 changed=1 ", device.log_lines()[-1]), device.log_lines()[-1]


def test_only_a_game_that_shows_up_later_is_new(device):
    ra(device, games=FUSION)
    device.run("now")
    assert new_keys(device) == []
    device.put(f"{RA}/saves/mGBA/Golden Sun.srm", "new game")
    device.run("now")
    assert new_keys(device) == ["mGBA/Golden Sun"]
    device.run("now")
    assert new_keys(device) == ["mGBA/Golden Sun"]
    assert seen(device) == (FUSION, sorted([FUSION, SUPER, ZELDA, "_shared", "mGBA/Golden Sun"]))


def test_a_changed_choice_records_the_games_quietly_again(device):
    ra(device, games=FUSION)
    device.run("now")
    device.put(f"{RA}/saves/mGBA/Golden Sun.srm", "new game")
    # The user changed the choice in ThorSM, where Golden Sun was on the list.
    ra(device, games=f"{FUSION}|{SUPER}")
    device.run("now")
    assert new_keys(device) == []
    assert seen(device)[0] == f"{FUSION}|{SUPER}"
    device.put(f"{RA}/saves/mGBA/Mother 3.srm", "another")
    device.run("now")
    device.run("now")
    assert new_keys(device) == ["mGBA/Mother 3"]


def test_states_come_with_a_chosen_game(device):
    ra(device, games=FUSION, extra="STATES=1\n")
    assert device.run("now").returncode == 0, device.log()
    snap = device.snaps("ra")[0]
    assert names(device, "ra", snap) == sorted([f"{RA}/saves/{FUSION}.srm", f"{RA}/states/{FUSION}.state1"])
    assert device.meta("ra", snap)[0]["states"] == "1"


def test_no_states_flag_when_the_chosen_game_has_none(device):
    ra(device, games=SUPER, extra="STATES=1\n")
    device.run("now")
    assert device.meta("ra", device.snaps("ra")[0])[0]["states"] == "0"


def test_chosen_games_not_there(device):
    ra(device, games="mGBA/Gone")
    device.run("now")
    assert device.snaps("ra") == [] and device.log_lines()[-1].endswith(" skip ra no chosen game found")


def test_restore_puts_back_the_chosen_games_and_keeps_the_rest(device):
    ra(device, games=FUSION)
    device.run("now")
    snap = device.snaps("ra")[0]
    device.put(f"{RA}/saves/{FUSION}.srm", "fusion, later")
    device.put(f"{RA}/saves/{ZELDA}.srm", "zelda, later")
    assert device.run("restore", "ra", snap).returncode == 0, device.log()
    assert open(device.dev(f"{RA}/saves/{FUSION}.srm")).read() == "fusion"
    assert open(device.dev(f"{RA}/saves/{ZELDA}.srm")).read() == "zelda, later"
    # The pre-restore snapshot ignores GAMES: everything, the games not chosen too.
    pre = [s for s in device.snaps("ra") if s.endswith("-prerestore")][0]
    assert device.meta("ra", pre)[0]["games"] == "*"
    with tarfile.open(device.dev(f"{DEST}/ra/{pre}.tar.gz")) as t:
        assert t.extractfile(f"{RA[1:]}/saves/{ZELDA}.srm").read() == b"zelda, later"
        assert t.extractfile(f"{RA[1:]}/saves/{FUSION}.srm").read() == b"fusion, later"


def test_memory_card_units(device):
    cards = "/data/media/0/Android/data/xyz.aethersx2.android/files/memcards"
    device.conf(f'SETTLE=0\nENABLED=ps2\nEMU_ps2="xyz.aethersx2.android|{cards}|-"\nGAMES_ps2="Mcd001.ps2"\n')
    device.put(f"{cards}/Mcd001.ps2", "card one")
    device.put(f"{cards}/Mcd002.ps2", "card two")
    assert device.run("now").returncode == 0, device.log()
    snap = device.snaps("ps2")[0]
    assert names(device, "ps2", snap) == [f"{cards}/Mcd001.ps2"]
    assert new_keys(device, "ps2") == [] and seen(device, "ps2") == ("Mcd001.ps2", ["Mcd001.ps2", "Mcd002.ps2"])  # _shared has no files here
    device.put(f"{cards}/Mcd003.ps2", "card three")
    device.run("now")
    assert new_keys(device, "ps2") == ["Mcd003.ps2"]


def test_the_installed_copy_has_the_games_file(device):
    """The watcher falls back to its own copies when the start folder is gone."""
    ra(device, games=FUSION)
    assert device.run("autostart", "on").returncode == 0, device.log()
    run_dir = device.dev("/data/local/tmp/savescript")
    assert os.path.isfile(os.path.join(run_dir, "savescript_games.sh"))
    assert device.run("now", folder=run_dir).returncode == 0, device.log()
    assert device.meta("ra", device.snaps("ra")[0])[0]["games"] == FUSION


DOL = "/data/media/0/Android/data/org.dolphinemu.dolphinemu/files"
WII = f"{DOL}/Wii/title/00010000"


def dolphin(device, games):
    """Dolphin (its real resolver and scanner): New Super Mario Bros. Wii (534d4e45 = SMNE)
    with a save, and ROLE (524f4c45) installed with an empty data folder, as on the Thor."""
    device.conf(f'SETTLE=0\nSTATES=0\nENABLED=dolphin\n'
                f'EMU_dolphin="org.dolphinemu.dolphinemu|@dolphin_saves|@dolphin_states"\nGAMES_dolphin="{games}"\n')
    device.put(f"{WII}/534d4e45/data/NerSMBW.sav", "nsmb save")
    device.put(f"{WII}/524f4c45/content/title.tmd", "installed")
    os.makedirs(device.dev(f"{WII}/524f4c45/data"), exist_ok=True)
    device.put(f"{DOL}/Wii/shared2/sys/SYSCONF", "sysconf")
    device.put(f"{DOL}/GC/SRAM.raw", "sram")


def test_a_game_with_an_empty_save_folder_is_not_a_game(device):
    dolphin(device, "SMNE|_shared")
    assert device.run("now").returncode == 0, device.log()
    assert seen(device, "dolphin") == ("SMNE|_shared", ["SMNE", "_shared"])
    # Another installed title with no save yet: still nothing new.
    os.makedirs(device.dev(f"{WII}/53335845/data"))
    device.run("now")
    assert new_keys(device, "dolphin") == [] and "S3XE" not in seen(device, "dolphin")[1]
    # Once it saves, it's a game, and new once.
    device.put(f"{WII}/53335845/data/save.bin", "s3xe save")
    device.run("now")
    device.run("now")
    assert new_keys(device, "dolphin") == ["S3XE"]
    # The listing agrees: the same games, ROLE in neither.
    device.run("games", "dolphin")
    listed = {line.split("\t")[2] for line in open(os.path.join(device.here, "savescript_games.txt"))
              if line.startswith("GAME\t")}
    assert listed == set(seen(device, "dolphin")[1]) == {"SMNE", "S3XE", "_shared"}


def test_choosing_a_game_with_no_files_takes_nothing_of_it(device):
    dolphin(device, "ROLE")
    device.run("now")
    assert device.snaps("dolphin") == []
    assert device.log_lines()[-1].endswith(" skip dolphin no chosen game found")
    dolphin(device, "ROLE|SMNE")
    assert device.run("now").returncode == 0, device.log()
    snap = device.snaps("dolphin")[0]
    assert device.meta("dolphin", snap)[0]["games"] == "SMNE"
    assert names(device, "dolphin", snap) == [f"{WII}/534d4e45/data/NerSMBW.sav"]
