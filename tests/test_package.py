import os
import re

from harness import PACKAGE

LAUNCHERS = {
    "savescript_run.sh": "start",
    "savescript_stop.sh": "stop",
    "savescript_now.sh": "now",
    "savescript_report.sh": "report",
    "savescript_autostart_on.sh": "autostart on",
    "savescript_autostart_off.sh": "autostart off",
    "savescript_uninstall.sh": "uninstall",
}
FIND = '"$(find /sdcard/Download/ /sdcard/ -maxdepth 3 -name savescript_ctl.sh 2>/dev/null | head -n 1)"'


def test_launchers_are_one_comment_and_one_sh_line():
    for name, args in LAUNCHERS.items():
        text = open(os.path.join(PACKAGE, name), newline="").read()
        assert "\r" not in text, name
        lines = text.splitlines()
        assert len(lines) == 2, name
        assert lines[0].startswith("# SAVESCRIPT: "), name
        assert lines[1] == f"sh {FIND} {args} > /dev/null 2>&1 &", name


def test_conf_example_has_emulator_marker_and_general_keys():
    text = open(os.path.join(PACKAGE, "savescript.conf.example")).read()
    assert "# --- emulators (see docs/emulators.md) ---" in text
    for key in ("DEST", "STATES", "KEEP", "KEEP_DAILY", "APP_KEEP", "INTERVAL", "SETTLE", "OPEN_ADJ", "OPEN_CHECKS",
                "CLOSE_ADJ", "AUTOSTART", "ENABLED", "SYNC", "SYNC_KEEP_DAYS", "SYNC_NOTIFY"):
        assert re.search(rf"^{key}=", text, re.M), key


def test_resolver_ships_in_the_package():
    assert os.path.isfile(os.path.join(PACKAGE, "savescript_resolve.sh"))


def test_restore_lib_ships_in_the_package():
    text = open(os.path.join(PACKAGE, "savescript_restore.sh"), newline="").read()
    assert "\r" not in text
    assert "cmd_restore()" in text and "cmd_prune()" in text


def test_ci_zip_check_lists_every_script():
    ci = open(os.path.join(os.path.dirname(PACKAGE), ".github", "workflows", "ci.yml")).read()
    for f in ("savescript_ctl.sh", "savescript_resolve.sh", "savescript_restore.sh",
              "savescript_service.sh", "savescript_watch.sh", "savescript_games.sh", "savescript_move.sh",
              "savescript_transfer.sh", "savescript_apps.sh", "savescript_appbackup.sh",
              "savescript_apprestore.sh", "savescript_progress.sh", "savescript_title.sh", "savescript_sync.sh", "savescript_notify.sh"):
        assert f in ci, f


def test_progress_lib_ships_in_the_package():
    text = open(os.path.join(PACKAGE, "savescript_progress.sh"), newline="").read()
    assert "\r" not in text
    assert "prog_begin()" in text and "prog_end()" in text


def test_games_lib_ships_in_the_package():
    text = open(os.path.join(PACKAGE, "savescript_games.sh"), newline="").read()
    assert "\r" not in text
    assert "cmd_games()" in text and "games_units()" in text


def test_watcher_and_service_ship_in_the_package():
    for name in ("savescript_watch.sh", "savescript_service.sh"):
        text = open(os.path.join(PACKAGE, name), newline="").read()
        assert "\r" not in text, name
    assert "cmd_start()" in open(os.path.join(PACKAGE, "savescript_service.sh")).read()


def test_launchers_never_match_the_watcher():
    # ThorSM's cmdlineMatch and bootMatch are "savescript_watch".
    for name in LAUNCHERS:
        assert "savescript_watch" not in open(os.path.join(PACKAGE, name)).read(), name


def test_ctl_has_version_and_no_crlf():
    text = open(os.path.join(PACKAGE, "savescript_ctl.sh"), newline="").read()
    assert re.search(r"^VERSION=\d+\.\d+\.\d+$", text, re.M)
    assert "\r" not in text


def test_transfer_lib_ships_in_the_package():
    text = open(os.path.join(PACKAGE, "savescript_transfer.sh"), newline="").read()
    assert "\r" not in text
    assert "cmd_export()" in text and "cmd_import()" in text


def test_apps_lib_ships_in_the_package():
    text = open(os.path.join(PACKAGE, "savescript_apps.sh"), newline="").read()
    assert "\r" not in text
    assert "cmd_applist()" in text and "cmd_appbackup()" in text and "cmd_apprestore()" in text
    text = open(os.path.join(PACKAGE, "savescript_appbackup.sh"), newline="").read()
    assert "\r" not in text
    assert "app_backup()" in text and "APPEXCL=" in text


def test_sync_lib_ships_in_the_package():
    text = open(os.path.join(PACKAGE, "savescript_sync.sh"), newline="").read()
    assert "\r" not in text
    assert "cmd_sync()" in text and "sync_watch_close()" in text
    assert "savescript_sync.sh" in open(os.path.join(PACKAGE, "savescript_service.sh")).read()
    # No default groups: an upgrade adds none.
    conf = open(os.path.join(PACKAGE, "savescript.conf.example")).read()
    assert not re.search(r"^SYNC_[a-z0-9]+=", conf, re.M)


def test_title_lib_ships_in_the_package():
    text = open(os.path.join(PACKAGE, "savescript_title.sh"), newline="").read()
    assert "\r" not in text
    assert "restore_title()" in text and "title_hash()" in text and "tr_nx2()" in text


def test_notify_lib_ships_in_the_package():
    text = open(os.path.join(PACKAGE, "savescript_notify.sh"), newline="").read()
    assert "\r" not in text
    assert "ss_toast()" in text and "sync_notify()" in text and "sync_game_name()" in text
    assert "cmd notification" not in text.split("\n\n", 1)[1]
    service = open(os.path.join(PACKAGE, "savescript_service.sh")).read()
    assert re.search(r"^RUN_FILES=.*savescript_notify\.sh", service, re.M)
