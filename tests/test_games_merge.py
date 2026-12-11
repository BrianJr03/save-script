"""games <emu> keeps the other emulators' lines (#83), and every EMU line carries the time of
its emulator's scan."""
import os
import time

import pytest

CONF = """SETTLE=0
ENABLED=alpha,beta
EMU_alpha="com.alpha|/sdcard/Alpha/saves|-"
EMU_beta="com.beta|/sdcard/Beta/saves|-"
EMU_gamma="com.gamma|/sdcard/Gamma/saves|-"
"""


@pytest.fixture
def three(device):
    device.conf(CONF)
    device.put("/data/media/0/Alpha/saves/a.sav", "a" * 10)
    device.put("/data/media/0/Beta/saves/b.sav", "b" * 20)
    device.put("/data/media/0/Gamma/saves/g.sav", "g" * 30)
    return device


def games_file(device):
    return device.read(os.path.join(device.here, "savescript_games.txt"))


def rows(device):
    return [line.split("\t") for line in games_file(device).splitlines()]


def emu_lines(device):
    return {r[1]: r[2:] for r in rows(device) if r[0] == "EMU"}


def game_lines(device, emu):
    return [r for r in rows(device) if r[0] == "GAME" and r[1] == emu]


def write_games(device, text):
    with open(os.path.join(device.here, "savescript_games.txt"), "w") as f:
        f.write(text)


def test_games_all_puts_the_scan_time_on_every_emu_line(three):
    before = int(time.time())
    assert three.run("games", "all").returncode == 0, three.log()
    emus = emu_lines(three)
    assert {e: s[0] for e, s in emus.items()} == {"alpha": "scanned", "beta": "scanned", "gamma": "disabled"}
    for e, s in emus.items():
        assert len(s) == 2 and before <= int(s[1]) <= int(time.time()), (e, s)
    assert [r[0] for r in rows(three)] == ["GAMES", "EMU", "GAME", "EMU", "GAME", "EMU"]


def test_games_one_emulator_keeps_the_others(three):
    assert three.run("games", "all").returncode == 0
    old = rows(three)
    beta_before = [r for r in old if r[0] in ("EMU", "GAME") and r[1] == "beta"]
    three.put("/data/media/0/Alpha/saves/a2.sav", "x" * 5)
    time.sleep(1.1)
    r = three.run("games", "alpha")
    assert r.returncode == 0, three.log()
    new = rows(three)
    assert [x[0] + ":" + x[1] for x in new[1:]] == ["EMU:alpha", "GAME:alpha", "EMU:beta", "GAME:beta", "EMU:gamma"]
    assert game_lines(three, "alpha")[0][4] == "15"
    assert [r for r in new if r[0] in ("EMU", "GAME") and r[1] == "beta"] == beta_before
    assert int(emu_lines(three)["alpha"][1]) > int(emu_lines(three)["beta"][1])
    assert int(new[0][1]) >= int(emu_lines(three)["alpha"][1])
    assert three.status()["state"].endswith("(units: 2)")


def test_a_0_1_6_file_is_merged_and_its_emu_lines_get_its_time(three):
    write_games(three, "GAMES\t1700000000\t0.1.6\r\n"
                       "EMU\tbeta\tscanned\r\n"
                       "GAME\tbeta\t_shared\tshared\t20\t1700000000\t/data/media/0/Beta/saves\t-\r\n"
                       "EMU\talpha\tscanned\r\n"
                       "GAME\talpha\t_shared\tshared\t1\t1700000000\t/data/media/0/Alpha/saves\t-\r\n"
                       "EMU\tgamma\tdisabled\r\n"
                       "junk line\r\nGAME\tbeta\ttoo\tfew\r\n")
    assert three.run("games", "alpha").returncode == 0, three.log()
    new = rows(three)
    assert [x[0] + ":" + x[1] for x in new[1:]] == ["EMU:beta", "GAME:beta", "EMU:alpha", "GAME:alpha", "EMU:gamma"]
    assert emu_lines(three)["beta"] == ["scanned", "1700000000"]
    assert emu_lines(three)["gamma"][0] == "disabled" and emu_lines(three)["gamma"][1] != "1700000000"
    assert game_lines(three, "alpha")[0][4] == "10"
    assert "\r" not in games_file(three)


@pytest.mark.parametrize("old", [None, "", "not a games file\nEMU\tbeta\tscanned\n", "GAMES\tsoon\t0.1.6\n"])
def test_without_a_usable_file_only_that_emulator_is_written(three, old):
    if old is not None:
        write_games(three, old)
    assert three.run("games", "alpha").returncode == 0, three.log()
    assert [x[0] + ":" + x[1] for x in rows(three)[1:]] == ["EMU:alpha", "GAME:alpha"]


def test_an_emulator_that_is_not_enabled_is_not_scanned(three):
    assert three.run("games", "all").returncode == 0
    beta_before = [r for r in rows(three) if r[0] in ("EMU", "GAME") and r[1] == "beta"]
    assert three.run("games", "gamma").returncode == 0, three.log()
    assert emu_lines(three)["gamma"][0] == "disabled"
    assert game_lines(three, "gamma") == []
    assert [r for r in rows(three) if r[0] in ("EMU", "GAME") and r[1] == "beta"] == beta_before
    assert [x[0] + ":" + x[1] for x in rows(three)[1:]] == ["EMU:alpha", "GAME:alpha", "EMU:beta", "GAME:beta", "EMU:gamma"]


def test_an_emulator_turned_off_since_becomes_disabled(three):
    assert three.run("games", "all").returncode == 0
    three.conf(CONF.replace("ENABLED=alpha,beta", "ENABLED=alpha"))
    assert three.run("games", "alpha").returncode == 0, three.log()
    assert emu_lines(three)["beta"][0] == "disabled"
    assert game_lines(three, "beta") == []
    assert [x[0] + ":" + x[1] for x in rows(three)[1:]] == ["EMU:alpha", "GAME:alpha", "EMU:beta", "EMU:gamma"]


def test_emulators_removed_from_or_added_to_the_config(three):
    assert three.run("games", "all").returncode == 0
    three.conf(CONF.replace('EMU_beta="com.beta|/sdcard/Beta/saves|-"\n', "")
               .replace("ENABLED=alpha,beta", "ENABLED=alpha") + 'EMU_delta="com.delta|/sdcard/Delta|-"\n')
    assert three.run("games", "alpha").returncode == 0, three.log()
    assert [x[0] + ":" + x[1] for x in rows(three)[1:]] == ["EMU:alpha", "GAME:alpha", "EMU:gamma", "EMU:delta"]
    assert emu_lines(three)["delta"][0] == "disabled"


def test_a_new_enabled_emulator_goes_before_the_disabled_lines(three):
    three.conf(CONF.replace("ENABLED=alpha,beta", "ENABLED=beta"))
    assert three.run("games", "all").returncode == 0
    three.conf(CONF)
    assert three.run("games", "alpha").returncode == 0, three.log()
    # alpha was a disabled line: it is replaced in place by its scan.
    assert [x[0] + ":" + x[1] for x in rows(three)[1:]] == ["EMU:beta", "GAME:beta", "EMU:alpha", "GAME:alpha", "EMU:gamma"]
    write_games(three, "GAMES\t1700000000\t0.1.7\nEMU\tbeta\tscanned\t1700000000\nEMU\tgamma\tdisabled\t1700000000\n")
    assert three.run("games", "alpha").returncode == 0
    assert [x[0] + ":" + x[1] for x in rows(three)[1:]] == ["EMU:beta", "EMU:alpha", "GAME:alpha", "EMU:gamma"]


def test_an_unknown_emulator_drops_nothing_else(three):
    assert three.run("games", "all").returncode == 0
    before = [r for r in rows(three)[1:] if r[1] != "gamma"]
    assert three.run("games", "nosuch").returncode == 0
    assert [r for r in rows(three)[1:] if r[1] != "gamma"] == before
    assert emu_lines(three)["gamma"][0] == "disabled"
