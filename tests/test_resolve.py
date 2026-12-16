"""Tests for savescript_resolve.sh: fake SB_ROOT trees, run under each POSIX shell."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
RESOLVER = REPO / "SAVESCRIPT" / "savescript_resolve.sh"
CONF = REPO / "SAVESCRIPT" / "savescript.conf.example"

SHELLS = [s for s in ("dash", "mksh", "busybox", "sh") if shutil.which(s)]
MEDIA = "/data/media/0"

# URIs as found on the user's Thor (spike findings, 2026-12-09).
GOLD_URI = (
    "content://com.android.externalstorage.documents/tree/primary%3AROMs%2Fpsp%2F"
    "PPSSPP%20Gold%2FPSP/document/primary%3AROMs%2Fpsp%2FPPSSPP%20Gold%2FPSP"
)
DUO_URI = (
    "content://com.android.externalstorage.documents/tree/primary%3AROMs%2Fpsp%2F"
    "PPSSPP%20Gold/document/primary%3AROMs%2Fpsp%2FPPSSPP%20Gold"
)
AZAHAR_URI = "content://com.android.externalstorage.documents/tree/3A0D-5000%3AAyn%20Thor%2FAzahar"
N3DS_URI = "content://com.android.externalstorage.documents/tree/3A0D-5000%3AAyn%20Thor%2Fn3ds"
NDS_URI = "content://com.android.externalstorage.documents/tree/3A0D-5000%3AAyn%20Thor%2Fnds"
NDS_PLAYING_URI = (
    "content://com.android.externalstorage.documents/tree/3A0D-5000%3AAyn%20Thor%2Fnds%2F"
    "Currently%20Playing"
)


@pytest.fixture(params=SHELLS)
def shell(request):
    if request.param == "busybox":
        return ["busybox", "sh"]
    return [request.param]


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "sb root"  # a space in SB_ROOT itself
    r.mkdir()
    return r


def put(root, device_path, text=""):
    p = root / device_path.lstrip("/")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def mkdir(root, device_path):
    (root / device_path.lstrip("/")).mkdir(parents=True, exist_ok=True)


def prefs(root, pkg, body, name=None):
    xml = "<?xml version='1.0' encoding='utf-8' standalone='yes' ?>\n<map>\n" + body + "</map>\n"
    put(root, f"/data/data/{pkg}/shared_prefs/{name or pkg + '_preferences.xml'}", xml)


def run(shell, root, func, pkg, **extra_env):
    cmd = f". ./savescript_resolve.sh; {func} '{pkg}'; echo \"rc=$?\""
    env = {"PATH": os.environ["PATH"], "SB_ROOT": str(root), **extra_env}
    out = subprocess.run(
        shell + ["-c", cmd], cwd=RESOLVER.parent, env=env, capture_output=True, text=True, timeout=30
    )
    assert out.stderr == ""
    lines = out.stdout.splitlines()
    assert lines[-1] == "rc=0"
    return lines[:-1]


def call(shell, *args):
    cmd = ". ./savescript_resolve.sh; " + " ".join("'" + a + "'" for a in args)
    out = subprocess.run(shell + ["-c", cmd], cwd=RESOLVER.parent, capture_output=True, text=True, timeout=30)
    return out.stdout.splitlines()


# ---- helpers ------------------------------------------------------------------


@pytest.mark.parametrize(
    "uri,expected",
    [
        (GOLD_URI, f"{MEDIA}/ROMs/psp/PPSSPP Gold/PSP"),
        (AZAHAR_URI, "/storage/3A0D-5000/Ayn Thor/Azahar"),
        ("content://com.android.externalstorage.documents/tree/primary%3A", MEDIA),
        ("content://com.android.externalstorage.documents/tree/home%3ASaves", f"{MEDIA}/Documents/Saves"),
        (
            "content://com.android.providers.downloads.documents/tree/raw%3A%2Fstorage%2Femulated%2F0%2FDownload",
            f"{MEDIA}/Download",
        ),
        ("content://com.android.externalstorage.documents/tree/primary%3AJ%C3%A9r%C3%B4me", f"{MEDIA}/Jérôme"),
        ("/storage/emulated/0/PSP/", f"{MEDIA}/PSP"),
        ("/sdcard", MEDIA),
    ],
)
def test_saf_path(shell, uri, expected):
    assert call(shell, "sbr_saf_path", uri) == [expected]


@pytest.mark.parametrize(
    "uri",
    [
        "content://com.android.providers.media.documents/tree/msf%3A123",
        "content://com.android.externalstorage.documents/document/primary%3AX",
        "relative/path",
        "",
    ],
)
def test_saf_path_rejects(shell, uri):
    assert call(shell, "sbr_saf_path", uri) == []


def test_pct_decode_keeps_malformed(shell):
    assert call(shell, "sbr_pct_decode", "100%25 a%zz b%2") == ["100% a%zz b%2"]


# ---- PPSSPP ---------------------------------------------------------------------


def test_ppsspp_gold_and_duo_resolve_to_different_folders(shell, root):
    # Real files have no trailing newline.
    put(root, "/data/data/org.ppsspp.ppssppgold/files/memstick_dir.txt", GOLD_URI)
    put(root, "/data/data/org.ppsspp.ppssppduo/files/memstick_dir.txt", DUO_URI + "\r\n")
    gold = run(shell, root, "sb_res_ppsspp_saves", "org.ppsspp.ppssppgold")
    duo = run(shell, root, "sb_res_ppsspp_saves", "org.ppsspp.ppssppduo")
    assert gold == [f"{MEDIA}/ROMs/psp/PPSSPP Gold/PSP/PSP/SAVEDATA"]
    assert duo == [f"{MEDIA}/ROMs/psp/PPSSPP Gold/PSP/SAVEDATA"]
    assert run(shell, root, "sb_res_ppsspp_states", "org.ppsspp.ppssppgold") == [
        f"{MEDIA}/ROMs/psp/PPSSPP Gold/PSP/PSP/PPSSPP_STATE"
    ]
    assert run(shell, root, "sb_res_ppsspp_states", "org.ppsspp.ppssppduo") == [
        f"{MEDIA}/ROMs/psp/PPSSPP Gold/PSP/PPSSPP_STATE"
    ]


def test_ppsspp_sd_card_memstick(shell, root):
    uri = "content://com.android.externalstorage.documents/tree/3A0D-5000%3APSP%20Stuff"
    put(root, "/data/data/org.ppsspp.ppsspp/files/memstick_dir.txt", uri)
    assert run(shell, root, "sb_res_ppsspp_saves", "org.ppsspp.ppsspp") == [
        "/storage/3A0D-5000/PSP Stuff/PSP/SAVEDATA"
    ]


def test_ppsspp_plain_path_memstick(shell, root):
    put(root, "/data/data/org.ppsspp.ppsspp/files/memstick_dir.txt", "/storage/emulated/0\n")
    assert run(shell, root, "sb_res_ppsspp_saves", "org.ppsspp.ppsspp") == [f"{MEDIA}/PSP/SAVEDATA"]


def test_ppsspp_no_file_falls_back_to_legacy(shell, root):
    assert run(shell, root, "sb_res_ppsspp_saves", "org.ppsspp.ppsspp") == [f"{MEDIA}/PSP/SAVEDATA"]


def test_ppsspp_no_file_uses_app_private_folder_when_only_one(shell, root):
    mkdir(root, f"{MEDIA}/Android/data/org.ppsspp.ppsspp/files/PSP/SAVEDATA")
    assert run(shell, root, "sb_res_ppsspp_states", "org.ppsspp.ppsspp") == [
        f"{MEDIA}/Android/data/org.ppsspp.ppsspp/files/PSP/PPSSPP_STATE"
    ]


def test_ppsspp_garbage_memstick_prints_nothing(shell, root):
    put(root, "/data/data/org.ppsspp.ppsspp/files/memstick_dir.txt", "garbage")
    assert run(shell, root, "sb_res_ppsspp_saves", "org.ppsspp.ppsspp") == []


# ---- Azahar / Lime3DS -------------------------------------------------------------


@pytest.mark.parametrize("pkg", ["io.github.azaharplus.android", "org.azahar_emu.azahar"])
def test_azahar_reads_citra_directory_not_first_uri(shell, root, pkg):
    # The games folder URI comes first in the file; only CITRA_DIRECTORY counts.
    prefs(
        root,
        pkg,
        f'    <string name="game_dirs">{N3DS_URI}</string>\n'
        f'    <string name="CITRA_DIRECTORY">{AZAHAR_URI}</string>\n',
    )
    base = "/storage/3A0D-5000/Ayn Thor/Azahar"
    assert run(shell, root, "sb_res_azahar_saves", pkg) == [f"{base}/sdmc", f"{base}/nand"]
    assert run(shell, root, "sb_res_azahar_states", pkg) == [f"{base}/states"]


def test_lime3ds_legacy_key(shell, root):
    prefs(root, "io.github.lime3ds.android", f'<string name="LIME3DS_DIRECTORY">{N3DS_URI}</string>\n')
    assert run(shell, root, "sb_res_azahar_states", "io.github.lime3ds.android") == [
        "/storage/3A0D-5000/Ayn Thor/n3ds/states"
    ]


def test_azahar_prefers_citra_directory_over_lime3ds(shell, root):
    prefs(
        root,
        "io.github.lime3ds.android",
        f'<string name="LIME3DS_DIRECTORY">{N3DS_URI}</string>\n'
        f'<string name="CITRA_DIRECTORY">{AZAHAR_URI}</string>\n',
    )
    assert run(shell, root, "sb_res_azahar_states", "io.github.lime3ds.android") == [
        "/storage/3A0D-5000/Ayn Thor/Azahar/states"
    ]


def test_azahar_key_in_other_prefs_file_and_xml_entities(shell, root):
    uri = "content://com.android.externalstorage.documents/tree/primary%3AA%26B&amp;C"
    prefs(root, "org.azahar_emu.azahar", f'<string name="CITRA_DIRECTORY">{uri}</string>\n', name="other.xml")
    assert run(shell, root, "sb_res_azahar_states", "org.azahar_emu.azahar") == [f"{MEDIA}/A&B&C/states"]


AZ_BASE = "/storage/3A0D-5000/Ayn Thor/Azahar"


def thor_sdmc(root):
    """The top of sdmc as found on the user's Thor, plus luma and a loose file."""
    for d in ("Nintendo 3DS", "CTGP-7savebak", "sm64ds", "luma", "Screenshots", "cheats"):
        mkdir(root, f"{AZ_BASE}/sdmc/{d}")
    for d in ("savefs", "gamefs", "MyStuff", "config"):
        mkdir(root, f"{AZ_BASE}/sdmc/CTGP-7/{d}")
    for d in ("3ds/sm64ds", "3ds/MK64/.mk64-3ds-installer", "3ds/MK64/dump"):
        mkdir(root, f"{AZ_BASE}/sdmc/{d}")
    for f in ("3ds/dspfirm.cdc", "3ds/MK64/eeprom.bin", "3ds/MK64/mk64.z64", "3ds/MK64/mk64.o2r"):
        put(root, f"{AZ_BASE}/sdmc/{f}", "x")
    put(root, f"{AZ_BASE}/sdmc/boot.3dsx", "x")
    prefs(root, "io.github.azaharplus.android", f'<string name="CITRA_DIRECTORY">{AZAHAR_URI}</string>\n')


def test_azahar_leaves_out_mods_and_homebrew(shell, root):
    thor_sdmc(root)
    out = run(shell, root, "sb_res_azahar_saves", "io.github.azaharplus.android")
    assert out[:2] == [f"{AZ_BASE}/sdmc", f"{AZ_BASE}/nand"]
    left_out = ("sm64ds", "luma", "Screenshots", "cheats", "boot.3dsx",
                "CTGP-7/gamefs", "CTGP-7/MyStuff", "CTGP-7/config",
                "3ds/sm64ds", "3ds/dspfirm.cdc", "3ds/MK64/.mk64-3ds-installer", "3ds/MK64/dump",
                "3ds/MK64/mk64.z64", "3ds/MK64/mk64.o2r")
    assert sorted(out[2:]) == sorted(f"-{AZ_BASE}/sdmc/{n}" for n in left_out)


def test_azahar_full_sdmc_leaves_nothing_out(shell, root):
    thor_sdmc(root)
    out = run(shell, root, "sb_res_azahar_saves", "io.github.azaharplus.android", AZAHAR_FULL_SDMC="1")
    assert out == [f"{AZ_BASE}/sdmc", f"{AZ_BASE}/nand"]


def test_azahar_without_prefs_prints_nothing(shell, root):
    assert run(shell, root, "sb_res_azahar_saves", "org.azahar_emu.azahar") == []
    prefs(root, "org.azahar_emu.azahar", '<string name="CITRA_DIRECTORY"></string>\n')
    assert run(shell, root, "sb_res_azahar_states", "org.azahar_emu.azahar") == []


# ---- melonDS ----------------------------------------------------------------------

MELON = "me.magnum.melonds"
MELON_SAVES = f"{MEDIA}/Android/data/{MELON}/files/saves"
ROM_DIRS = f"""    <set name="rom_search_dirs">
        <string>{NDS_URI}</string>
        <string>{NDS_PLAYING_URI}</string>
    </set>
"""


def test_melonds_default(shell, root):
    prefs(root, MELON, ROM_DIRS)
    assert run(shell, root, "sb_res_melonds_saves", MELON) == [MELON_SAVES]
    assert run(shell, root, "sb_res_melonds_states", MELON) == []


def test_melonds_no_prefs(shell, root):
    assert run(shell, root, "sb_res_melonds_saves", MELON) == [MELON_SAVES]


def test_melonds_sram_dir_when_not_next_to_rom(shell, root):
    body = ROM_DIRS + (
        '    <boolean name="use_rom_dir" value="false" />\n'
        f'    <set name="sram_dir">\n        <string>{NDS_PLAYING_URI}</string>\n    </set>\n'
    )
    prefs(root, MELON, body)
    assert run(shell, root, "sb_res_melonds_saves", MELON) == [
        MELON_SAVES,
        "/storage/3A0D-5000/Ayn Thor/nds/Currently Playing",
    ]


def test_melonds_sram_dir_ignored_when_next_to_rom(shell, root):
    body = (
        '    <boolean name="use_rom_dir" value="true" />\n'
        f'    <set name="sram_dir">\n        <string>{NDS_URI}</string>\n    </set>\n'
    )
    prefs(root, MELON, body)
    assert run(shell, root, "sb_res_melonds_saves", MELON) == [MELON_SAVES]


def test_melonds_internal_states(shell, root):
    prefs(root, MELON, '    <string name="save_state_location">internal_dir</string>\n')
    assert run(shell, root, "sb_res_melonds_states", MELON) == [f"{MEDIA}/Android/data/{MELON}/files/savestates"]


# ---- Dolphin ----------------------------------------------------------------------

DOLPHIN = "org.dolphinemu.dolphinemu"


def test_dolphin_android_data(shell, root):
    base = f"{MEDIA}/Android/data/{DOLPHIN}/files"
    mkdir(root, base)
    mkdir(root, f"{MEDIA}/dolphin-emu")
    assert run(shell, root, "sb_res_dolphin_saves", DOLPHIN) == [f"{base}/GC", f"{base}/Wii"]
    assert run(shell, root, "sb_res_dolphin_states", DOLPHIN) == [f"{base}/StateSaves"]


def test_dolphin_legacy(shell, root):
    mkdir(root, f"{MEDIA}/dolphin-emu")
    assert run(shell, root, "sb_res_dolphin_states", DOLPHIN) == [f"{MEDIA}/dolphin-emu/StateSaves"]


# ---- RetroArch --------------------------------------------------------------------

RA = "com.retroarch"
RA_CFG = f"{MEDIA}/Android/data/{RA}/files/retroarch.cfg"


def ra_cfg(root, saves, states, path=RA_CFG):
    put(root, path, f'video_driver = "vulkan"\r\nsavefile_directory = "{saves}"\r\nsavestate_directory = {states}\r\n')


def test_retroarch_configured_dirs_with_spaces(shell, root):
    mkdir(root, f"{MEDIA}/My Saves/ra")
    mkdir(root, "/storage/3A0D-5000/RA States")
    ra_cfg(root, "/storage/emulated/0/My Saves/ra/", '"/storage/3A0D-5000/RA States"')
    assert run(shell, root, "sb_res_retroarch_saves", RA) == [f"{MEDIA}/My Saves/ra"]
    assert run(shell, root, "sb_res_retroarch_states", RA) == ["/storage/3A0D-5000/RA States"]


def test_retroarch_last_value_wins(shell, root):
    mkdir(root, f"{MEDIA}/b")
    put(root, RA_CFG, 'savefile_directory = "/sdcard/a"\nsavefile_directory = "/sdcard/b"\n')
    mkdir(root, f"{MEDIA}/a")
    assert run(shell, root, "sb_res_retroarch_saves", RA) == [f"{MEDIA}/b"]


@pytest.mark.parametrize("value", ['"default"', '""', '":/saves"', '"~/saves"', '"/sdcard/nope"'])
def test_retroarch_fallback_values(shell, root, value):
    mkdir(root, f"{MEDIA}/RetroArch/saves")
    ra_cfg(root, value.strip('"'), value)
    assert run(shell, root, "sb_res_retroarch_saves", RA) == [f"{MEDIA}/RetroArch/saves"]
    # No states folder exists anywhere: the primary default is still printed.
    assert run(shell, root, "sb_res_retroarch_states", RA) == [f"{MEDIA}/RetroArch/states"]


def test_retroarch_defaults_both_locations(shell, root):
    mkdir(root, f"{MEDIA}/RetroArch/saves")
    mkdir(root, f"{MEDIA}/Android/data/{RA}/files/saves")
    assert run(shell, root, "sb_res_retroarch_saves", RA) == [
        f"{MEDIA}/RetroArch/saves",
        f"{MEDIA}/Android/data/{RA}/files/saves",
    ]


def test_retroarch_defaults_app_dir_only(shell, root):
    mkdir(root, f"{MEDIA}/Android/data/{RA}/files/states")
    assert run(shell, root, "sb_res_retroarch_states", RA) == [f"{MEDIA}/Android/data/{RA}/files/states"]


def test_retroarch_cfg_in_retroarch_folder(shell, root):
    mkdir(root, f"{MEDIA}/Games/srm")
    ra_cfg(root, "/sdcard/Games/srm", "default", path=f"{MEDIA}/RetroArch/retroarch.cfg")
    assert run(shell, root, "sb_res_retroarch_saves", RA) == [f"{MEDIA}/Games/srm"]


def test_retroarch_android_data_cfg_wins(shell, root):
    mkdir(root, f"{MEDIA}/one")
    mkdir(root, f"{MEDIA}/two")
    ra_cfg(root, "/sdcard/one", "default")
    ra_cfg(root, "/sdcard/two", "default", path=f"{MEDIA}/RetroArch/retroarch.cfg")
    assert run(shell, root, "sb_res_retroarch_saves", RA) == [f"{MEDIA}/one"]


# ---- config block -------------------------------------------------------------------

ENABLED = (
    "retroarch,ppsspp,ppssppduo,ppsspp_free,dolphin,duckstation,aethersx2,"
    "azahar,azaharplus,melonds,eden,eden_nightly,peanuts,bananative,gamehub_lite,gamenative,droiddeck"
)
OFF_BY_DEFAULT = ("asterwake",)


def conf_lines(commented=False):
    pat = re.compile(r'^(#)?EMU_([A-Za-z0-9_]+)="([^"|]+)\|([^"|]+)\|([^"|]+)"$')
    out = {}
    for line in CONF.read_text().splitlines():
        m = pat.match(line)
        if m and bool(m.group(1)) == commented:
            out[m.group(2)] = m.groups()[2:]
    return out


def test_enabled_ids_have_lines():
    lines = conf_lines()
    assert sorted(lines) == sorted(ENABLED.split(",") + list(OFF_BY_DEFAULT))
    enabled = re.search(r"^ENABLED=(.*)$", CONF.read_text(), re.M).group(1).split(",")
    assert enabled == ENABLED.split(",")


def test_every_spec_is_valid_and_resolvers_exist():
    src = RESOLVER.read_text()
    for emu, (pkg, *specs) in {**conf_lines(), **conf_lines(commented=True)}.items():
        assert re.fullmatch(r"[a-z0-9_.]+", pkg), emu
        for spec in specs:
            if spec.startswith("@"):
                assert re.search(rf"^sb_res_{spec[1:]}\(\)", src, re.M), (emu, spec)
            else:
                assert spec == "-" or spec.startswith("/"), (emu, spec)


def test_unverified_lines_are_commented():
    text = CONF.read_text()
    for emu in ("citron", "sudachi", "yuzu", "dolphinmmjr", "mupen64plusfz"):
        assert f"\n#EMU_{emu}=" in text
    assert text.count("# UNVERIFIED:") == 5


def test_no_bashisms_or_gnu_only_tools():
    src = RESOLVER.read_text()
    for bad in ("[[ ", "local ", "$'", "function ", "sed -i", "sed -E", "sed -r", "readlink -f", "grep -P", "awk"):
        assert bad not in src, bad
