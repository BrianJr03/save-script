"""Moving (copying) one PC game's save from a snapshot into another app or container (#73).
Trees from the Thor probe (test_pc); GTA IV is the hand test of 2026-12-10."""
import os
import re

import pytest

from harness import RUN
from test_pc import GH, GH_PKG, GN_PKG, STEAM_U, XUSER, gamehub, gamenative, gh_c, gn_c, link
from test_pc_restore import BLOB, get_bytes, put_bytes, tree

LABEL = "u:object_r:app_data_file:s0:c124,c256,c512,c768"
GH_LOCAL = "virtual_containers/local_ed496096-b57b-4b7a-bdc6-4fb9733c59a6"
GN_GTA = "xuser-CUSTOM_GAME_1926969960"
GOLD = "AppData/Roaming/Goldberg SocialClub Emu Saves/GTA IV"
GTA_KEY = f"{GH_LOCAL}:{GOLD}"
GTA_SRC = f"{gh_c(GH_LOCAL)}/{STEAM_U}/{GOLD}"
GTA_DST = f"{gn_c(GN_GTA)}/{XUSER}/{GOLD}"
BAL = "AppData/Roaming/Balatro"
BAL_GH = f"{gh_c('virtual_containers/7281')}/{STEAM_U}/{BAL}"
BAL_GN = f"{gn_c('xuser-STEAM_2379780')}/{XUSER}/{BAL}"
SLOTS = ("SGTA400", "SGTA401", "SGTA412", "SGTA414")


def conf(device, gh_games, gn_games=""):
    device.conf(f'SETTLE=0\nENABLED=gamehub_lite,gamenative\n'
                f'EMU_gamehub_lite="{GH_PKG}|@wine_saves|-"\nEMU_gamenative="{GN_PKG}|@wine_saves|-"\n'
                f'GAMES_gamehub_lite="{gh_games}"\nGAMES_gamenative="{gn_games}"\n')


@pytest.fixture
def thor(device):
    gamehub(device)
    gamenative(device)
    for i, slot in enumerate(SLOTS):
        put_bytes(device, f"{GTA_SRC}/0F74F4C4/{slot}", BLOB + bytes([i]))
    put_bytes(device, f"{GTA_SRC}/0F74F4C4/ProfileSettings", b"gh settings")
    # GameNative already ran GTA IV once: its own settings and a file the source lacks.
    put_bytes(device, f"{GTA_DST}/0F74F4C4/ProfileSettings", b"gn settings")
    put_bytes(device, f"{GTA_DST}/0F74F4C4/ControlMap.dat", b"gn controls")
    conf(device, f"{GTA_KEY}|virtual_containers/7281:{BAL}|containers/0:Saved Games/Hollow Knight",
         f"xuser-STEAM_2379780:{BAL}|xuser-STEAM_2379780:Program Files (x86)/Steam/userdata/352814189/2379780")
    r = device.run("now")
    assert r.returncode == 0, device.log()
    return device


def snap(device, emu):
    s = [x for x in device.snaps(emu) if not x.endswith(("-prerestore", "-premove"))]
    assert len(s) == 1, (s, device.log())
    return s[0]


def premove(device, emu):
    return [x for x in device.snaps(emu) if x.endswith("-premove")]


def move(device, *args):
    return device.run("move", *args)


def plan_lines(device):
    text = device.read(os.path.join(device.here, "savescript_move.txt"))
    return [line.split("\t") for line in text.splitlines()]


def records(device, kind):
    return [r[1:] for r in plan_lines(device) if r[0] == kind]


def snapshot_of_files(device):
    """Every file under /data/data, for 'nothing changed' checks."""
    return tree(device, "/data/data")


# ---- GTA IV, the hand test ----

def test_gta_iv_plan_writes_nothing_and_lists_each_file(thor):
    s = snap(thor, "gamehub_lite")
    before = snapshot_of_files(thor)
    r = move(thor, "gamehub_lite", s, GTA_KEY, "gamenative", GN_GTA, "plan")
    assert r.returncode == 0, thor.log()
    assert snapshot_of_files(thor) == before
    assert premove(thor, "gamenative") == []
    assert not any(c.startswith(("am ", "chown ", "chcon ")) for c in thor.shim_calls() if RUN not in c)
    lines = plan_lines(thor)
    assert lines[0][0] == "MOVE" and lines[0][3] == "plan"
    assert lines[1] == ["SRC", "gamehub_lite", s, GTA_KEY]
    assert lines[2] == ["DST", "gamenative", GN_GTA, GTA_DST]
    assert lines[-1][0] == "END" and lines[-1][1] == "5"
    files = {r[1]: r for r in records(thor, "FILE")}
    assert set(files) == {f"0F74F4C4/{x}" for x in SLOTS + ("ProfileSettings",)}
    for slot in SLOTS:
        f = files[f"0F74F4C4/{slot}"]
        assert f[0] == "new" and f[2] == str(len(BLOB) + 1) and f[4:] == ["-", "-", "-"]
    assert lines[-1][2] == str(sum(int(r[2]) for r in files.values()))
    ps = files["0F74F4C4/ProfileSettings"]
    assert ps[0] == "overwrite" and ps[4] == str(len(b"gn settings")) and ps[6] in ("src", "dst", "equal")
    assert [k[0] for k in records(thor, "KEEP")] == ["0F74F4C4/ControlMap.dat"]
    assert ["src", "0F74F4C4", "1"] in records(thor, "CHILD")
    assert ["dst", "0F74F4C4", "1"] in records(thor, "CHILD")
    assert records(thor, "WARN") == [] and records(thor, "REFUSE") == []
    containers = {c[0]: c for c in records(thor, "CONTAINER")}
    assert containers[GN_GTA] == [GN_GTA, "1", "xuser"]
    assert containers["xuser-STEAM_2379780"] == ["xuser-STEAM_2379780", "0", "xuser"]


def test_gta_iv_moves_from_gamehub_to_gamenative(thor):
    s = snap(thor, "gamehub_lite")
    thor.labels({f"{GTA_DST}/0F74F4C4": LABEL})
    r = move(thor, "gamehub_lite", s, GTA_KEY, "gamenative", GN_GTA)
    assert r.returncode == 0, thor.log()
    for slot in SLOTS + ("ProfileSettings",):
        assert get_bytes(thor, f"{GTA_DST}/0F74F4C4/{slot}") == get_bytes(thor, f"{GTA_SRC}/0F74F4C4/{slot}")
    assert get_bytes(thor, f"{GTA_DST}/0F74F4C4/ControlMap.dat") == b"gn controls"
    pre = premove(thor, "gamenative")
    assert len(pre) == 1 and thor.meta("gamenative", pre[0])[0]["reason"] == "premove"
    assert thor.meta("gamenative", pre[0])[0]["games"] == "*"
    assert f"{GTA_DST[1:]}/0F74F4C4/ProfileSettings" in thor.archive_names("gamenative", pre[0])
    assert re.search(rf"move gamehub_lite {re.escape(GTA_KEY)} -> gamenative {GN_GTA} files=5 pre={pre[0]} "
                     r"warn=none$", thor.log(), re.M)
    assert plan_lines(thor)[0][3] == "done" and ["PRE", pre[0]] in plan_lines(thor)
    st = os.stat(thor.dev(f"{GTA_DST}/0F74F4C4"))
    c = thor.shim_calls()
    host = thor.dev(f"{GTA_DST}/0F74F4C4/SGTA400")
    assert f"chown {st.st_uid}:{st.st_gid} {host}" in c and f"chcon {LABEL} {host}" in c
    assert thor.status()["state"].startswith(
        f"move: GTA IV save copied from gamehub_lite to gamenative {GN_GTA} (5 files), pre-move snapshot")
    # The source app was never touched.
    assert "am force-stop gamehub.lite" not in c


# ---- Balatro both ways ----

def test_balatro_gamenative_to_gamehub(thor):
    s = snap(thor, "gamenative")
    put_bytes(thor, f"{BAL_GH}/1/save.jkr", b"old gh")
    r = move(thor, "gamenative", s, f"xuser-STEAM_2379780:{BAL}", "gamehub_lite", "virtual_containers/7281")
    assert r.returncode == 0, thor.log()
    assert get_bytes(thor, f"{BAL_GH}/1/save.jkr") == b"balatro gn"
    assert get_bytes(thor, f"{BAL_GH}/settings.jkr") == b"settings"
    assert premove(thor, "gamehub_lite") and not premove(thor, "gamenative")


def test_balatro_gamehub_to_gamenative_warns_about_steam_cloud(thor):
    s = snap(thor, "gamehub_lite")
    r = move(thor, "gamehub_lite", s, f"virtual_containers/7281:{BAL}", "gamenative", "xuser-STEAM_2379780", "plan")
    assert r.returncode == 0
    assert records(thor, "WARN") == [["steam_cloud", f"xuser-STEAM_2379780:{BAL}"]]
    r = move(thor, "gamehub_lite", s, f"virtual_containers/7281:{BAL}", "gamenative", "xuser-STEAM_2379780")
    assert r.returncode == 0, thor.log()
    assert get_bytes(thor, f"{BAL_GN}/1/save.jkr") == b"balatro gh"
    assert re.search(r"warn=steam_cloud$", thor.log(), re.M)
    assert thor.status()["state"].endswith("; Steam Cloud may overwrite it")


def test_container_to_container_in_one_app(thor):
    s = snap(thor, "gamehub_lite")
    r = move(thor, "gamehub_lite", s, "containers/0:Saved Games/Hollow Knight", "gamehub_lite",
             "virtual_containers/7281")
    assert r.returncode == 0, thor.log()
    dst = f"{gh_c('virtual_containers/7281')}/{STEAM_U}/Saved Games/Hollow Knight/user1.dat"
    assert get_bytes(thor, dst) == b"hk save"


# ---- refusals ----

def refused(device, code, *args):
    before = snapshot_of_files(device)
    r = move(device, *args)
    assert r.returncode != 0
    assert snapshot_of_files(device) == before
    rf = records(device, "REFUSE")
    assert rf and rf[0][0] == code, plan_lines(device)
    return rf[0][1]


def test_a_missing_target_container_is_refused_and_not_made(thor):
    s = snap(thor, "gamehub_lite")
    msg = refused(thor, "no_container", "gamehub_lite", s, GTA_KEY, "gamenative", "xuser-CUSTOM_GAME_42")
    assert msg == "container xuser-CUSTOM_GAME_42 of gamenative is not there"
    assert not os.path.exists(thor.dev(f"/data/data/{GN_PKG}/files/imagefs_shared/home/xuser-CUSTOM_GAME_42"))
    assert premove(thor, "gamenative") == []
    assert "move failed: container xuser-CUSTOM_GAME_42 of gamenative is not there, nothing changed" == \
        thor.status()["state"]


def test_steam_userdata_is_refused(thor):
    s = snap(thor, "gamenative")
    refused(thor, "steam_userdata", "gamenative", s, "xuser-STEAM_2379780:Program Files (x86)/Steam/userdata/352814189/2379780",
            "gamehub_lite", "virtual_containers/7281")


@pytest.mark.parametrize("container", ["../x", "containers/../../x", "a/b", "", "-x", "xuser STEAM"])
def test_a_bad_container_name_is_refused(thor, container):
    s = snap(thor, "gamehub_lite")
    refused(thor, "bad_args", "gamehub_lite", s, GTA_KEY, "gamenative", container)


def test_same_place_is_refused(thor):
    s = snap(thor, "gamehub_lite")
    refused(thor, "same_place", "gamehub_lite", s, GTA_KEY, "gamehub_lite", GH_LOCAL)


def test_a_game_not_in_the_snapshot_is_refused(thor):
    s = snap(thor, "gamehub_lite")
    refused(thor, "no_game", "gamehub_lite", s, f"{GH_LOCAL}:AppData/Roaming/Nope", "gamenative", GN_GTA)


def test_two_wine_users_is_refused(thor):
    s = snap(thor, "gamehub_lite")
    os.makedirs(thor.dev(f"{gn_c(GN_GTA)}/users/other"))
    msg = refused(thor, "wine_user", "gamehub_lite", s, GTA_KEY, "gamenative", GN_GTA)
    assert msg == f"cannot tell the Wine user of {GN_GTA} (other, xuser)"


def test_a_link_on_the_way_is_refused(thor):
    s = snap(thor, "gamehub_lite")
    outside = "/data/system/elsewhere"
    os.makedirs(thor.dev(outside))
    roaming = f"{gn_c(GN_GTA)}/{XUSER}/AppData/Roaming"
    import shutil
    shutil.rmtree(thor.dev(roaming))
    link(thor, roaming, outside)
    refused(thor, "unsafe_target", "gamehub_lite", s, GTA_KEY, "gamenative", GN_GTA)
    assert os.listdir(thor.dev(outside)) == []


def test_refused_while_the_target_app_runs(thor):
    s = snap(thor, "gamehub_lite")
    thor.uid_running(GN_PKG, os.getuid(), [("12005", "wineserver")], stay=True)
    r = move(thor, "gamehub_lite", s, GTA_KEY, "gamenative", GN_GTA, "plan")
    assert ["app_running", "wineserver"] in records(thor, "WARN")
    msg = refused(thor, "running", "gamehub_lite", s, GTA_KEY, "gamenative", GN_GTA)
    assert msg == "app.gamenative did not stop (still running: wineserver)"
    assert premove(thor, "gamenative") == []
    assert "am force-stop app.gamenative" in thor.shim_calls()


# ---- profiles ----

def social_club(device):
    """GameNative's GTA IV with an official Social Club profile instead of Goldberg's."""
    import shutil
    shutil.rmtree(device.dev(f"{GTA_DST}/0F74F4C4"))
    put_bytes(device, f"{GTA_DST}/638303EC/ProfileSettings", b"sc settings")
    put_bytes(device, f"{GTA_DST}/638303EC/SGTA499", b"sc slot")


def test_profile_mismatch_warns_and_copies_as_is(thor):
    s = snap(thor, "gamehub_lite")
    social_club(thor)
    move(thor, "gamehub_lite", s, GTA_KEY, "gamenative", GN_GTA, "plan")
    assert ["profile_mismatch", "0F74F4C4", "638303EC"] in records(thor, "WARN")
    assert ["dst", "638303EC", "1"] in records(thor, "CHILD")
    r = move(thor, "gamehub_lite", s, GTA_KEY, "gamenative", GN_GTA)
    assert r.returncode == 0, thor.log()
    assert os.path.isfile(thor.dev(f"{GTA_DST}/0F74F4C4/SGTA400"))
    assert get_bytes(thor, f"{GTA_DST}/638303EC/SGTA499") == b"sc slot"
    log = thor.log()
    assert "warn gamenative xuser-CUSTOM_GAME_1926969960:" in log and "profile folders differ: 0F74F4C4 vs 638303EC" in log
    assert re.search(r"warn=profile_mismatch$", log, re.M)
    assert thor.status()["state"].endswith("; profile folders differ (0F74F4C4 vs 638303EC)")


def test_profile_mapping_writes_into_the_chosen_target_folder(thor):
    s = snap(thor, "gamehub_lite")
    social_club(thor)
    move(thor, "gamehub_lite", s, GTA_KEY, "gamenative", GN_GTA, "plan", "profile=0F74F4C4:638303EC")
    assert ["0F74F4C4", "638303EC"] in records(thor, "PROFILE")
    assert not any(w[0] == "profile_mismatch" for w in records(thor, "WARN"))
    files = {r[1]: r[0] for r in records(thor, "FILE")}
    assert files["638303EC/SGTA400"] == "new" and files["638303EC/ProfileSettings"] == "overwrite"
    r = move(thor, "gamehub_lite", s, GTA_KEY, "gamenative", GN_GTA, "profile=0F74F4C4:638303EC")
    assert r.returncode == 0, thor.log()
    assert get_bytes(thor, f"{GTA_DST}/638303EC/SGTA400") == get_bytes(thor, f"{GTA_SRC}/0F74F4C4/SGTA400")
    assert get_bytes(thor, f"{GTA_DST}/638303EC/SGTA499") == b"sc slot"
    assert not os.path.exists(thor.dev(f"{GTA_DST}/0F74F4C4"))


@pytest.mark.parametrize("arg", ["profile=0F74F4C4:NOPE1234", "profile=NOPE:638303EC", "profile=0F74F4C4:..",
                                 "profile=0F74F4C4:638303EC/x", "profile=0F74F4C4"])
def test_a_bad_profile_mapping_is_refused(thor, arg):
    s = snap(thor, "gamehub_lite")
    social_club(thor)
    refused(thor, "bad_profile", "gamehub_lite", s, GTA_KEY, "gamenative", GN_GTA, arg)


# ---- the containers list ----

def test_plan_with_no_container_lists_the_containers(thor):
    s = snap(thor, "gamehub_lite")
    r = move(thor, "gamehub_lite", s, f"virtual_containers/7281:{BAL}", "gamenative", "-", "plan")
    assert r.returncode == 0, thor.log()
    containers = {c[0]: c[1:] for c in records(thor, "CONTAINER")}
    assert containers["xuser-STEAM_2379780"] == ["1", "xuser"]
    assert containers[GN_GTA] == ["0", "xuser"]
    assert records(thor, "FILE") == [] and records(thor, "REFUSE") == []


def test_premove_snapshots_are_kept_by_prune_like_prerestore(thor):
    s = snap(thor, "gamehub_lite")
    assert move(thor, "gamehub_lite", s, GTA_KEY, "gamenative", GN_GTA).returncode == 0
    thor.conf(thor.read(os.path.join(thor.here, "savescript.conf")) + "KEEP=1\nKEEP_DAILY=0\n")
    assert thor.run("prune", "gamenative").returncode == 0
    assert premove(thor, "gamenative")


# ---- the request file (ThorSM passes plain ids only) ----

def request(device, text):
    with open(os.path.join(device.here, "savescript_move_request.txt"), "w", newline="") as f:
        f.write(text)


def test_request_file_plan_and_move(thor):
    s = snap(thor, "gamehub_lite")
    social_club(thor)
    request(thor, f"SRC\tgamehub_lite\t{s}\t{GTA_KEY}\r\nDST\tgamenative\t{GN_GTA}\r\n"
                  f"PROFILE\t0F74F4C4\t638303EC\r\n# ignored\n")
    before = snapshot_of_files(thor)
    r = thor.run("move", "request", "plan")
    assert r.returncode == 0, thor.log()
    assert snapshot_of_files(thor) == before
    assert plan_lines(thor)[1] == ["SRC", "gamehub_lite", s, GTA_KEY]
    assert ["0F74F4C4", "638303EC"] in records(thor, "PROFILE")
    r = thor.run("move", "request")
    assert r.returncode == 0, thor.log()
    assert get_bytes(thor, f"{GTA_DST}/638303EC/SGTA400") == get_bytes(thor, f"{GTA_SRC}/0F74F4C4/SGTA400")
    assert plan_lines(thor)[0][3] == "done"


def test_request_file_containers_only(thor):
    s = snap(thor, "gamehub_lite")
    request(thor, f"SRC\tgamehub_lite\t{s}\tvirtual_containers/7281:{BAL}\nDST\tgamenative\t-\n")
    assert thor.run("move", "request", "plan").returncode == 0, thor.log()
    assert {c[0] for c in records(thor, "CONTAINER")} >= {"xuser-STEAM_2379780", GN_GTA}


def test_request_file_missing_or_bad(thor):
    r = thor.run("move", "request")
    assert r.returncode == 2
    assert records(thor, "REFUSE")[0][0] == "bad_args"
    s = snap(thor, "gamehub_lite")
    request(thor, f"SRC\tgamehub_lite\t{s}\t{GTA_KEY}\nDST\tgamenative\t../x\n")
    refused(thor, "bad_args", "request")
    request(thor, f"SRC\tgamehub_lite\t{s}\nDST\tgamenative\t{GN_GTA}\n")
    refused(thor, "bad_args", "request")


# ---- a snapshot made before #72 (folders no longer backed up) ----

def test_copy_from_an_old_snapshot_skips_folders_no_longer_backed_up(device):
    from test_pc_retired import OLD_FILES, ROCKSTAR, SNAP, old_snapshot
    gamehub(device)
    gamenative(device)
    conf(device, "")
    old_snapshot(device, OLD_FILES)
    key = "virtual_containers/2551:AppData/Local/Rockstar Games/GTA IV"
    dst = f"{gn_c(GN_GTA)}/{XUSER}/AppData/Local/Rockstar Games/GTA IV"
    os.makedirs(device.dev(gn_c(GN_GTA) + f"/{XUSER}/AppData/Local"), exist_ok=True)
    r = move(device, "gamehub_lite", SNAP, key, "gamenative", GN_GTA, "plan")
    assert r.returncode == 0, plan_lines(device)
    assert [f[1] for f in records(device, "FILE")] == ["Settings/SETTINGS.CFG"]
    r = move(device, "gamehub_lite", SNAP, key, "gamenative", GN_GTA)
    assert r.returncode == 0, device.log()
    assert get_bytes(device, f"{dst}/Settings/SETTINGS.CFG") == OLD_FILES[f"{ROCKSTAR}/GTA IV/Settings/SETTINGS.CFG"]
    assert not os.path.exists(device.dev(f"{gn_c(GN_GTA)}/{XUSER}/AppData/Local/Rockstar Games/Launcher"))
    assert re.search(r" skip gamehub_lite 5 files no longer backed up \(", device.log(), re.M)
    assert "no longer backed up" not in device.status()["state"]


def test_a_retired_folder_cannot_be_copied(device):
    from test_pc_retired import OLD_FILES, SNAP, old_snapshot
    gamehub(device)
    gamenative(device)
    conf(device, "")
    old_snapshot(device, OLD_FILES)
    refused(device, "no_game", "gamehub_lite", SNAP, "virtual_containers/2551:AppData/Local/Rockstar Games/Launcher",
            "gamenative", GN_GTA)
