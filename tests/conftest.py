import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from harness import Device  # noqa: E402

# A tiny fake emulator, for these tests only. Real EMU_ lines live in savescript.conf.example.
FAKE_CONF = """DEST=/sdcard/SaveBackups
STATES=0
SETTLE=0
ENABLED=fake
EMU_fake="com.example.fake|/sdcard/Fake/saves|/data/media/0/Fake/states"
GAMES_fake="_shared"
"""


@pytest.fixture
def device(tmp_path):
    d = Device(tmp_path)
    d.conf(FAKE_CONF)
    yield d
    # Never leave a watcher running after a test.
    pid = d.watch_pid()
    if pid:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


@pytest.fixture
def saves(device):
    device.put("/data/media/0/Fake/saves/game one.srm", "save-1")
    device.put("/data/media/0/Fake/saves/sub/game2.srm", "save-2")
    device.put("/data/media/0/Fake/states/game one.state", "state-1")
    device.version("com.example.fake", "1.2.3")
    return device
