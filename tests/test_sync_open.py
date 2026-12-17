"""Save sync and running apps (#121, A19): only the target can hold a sync, and only while
it is open the way the watcher counts it (at OPEN_ADJ or less) or being restored."""
import os
import re
import time

import pytest

from harness import RUN
from test_sync import (AW_PID, AW_PKG, BN_PID, BN_PKG, DEST, TID, is_open, ledger, linked, nx, play,  # noqa: F401
                       progress, request, start, sync_lines, sync_txt)


def skips(device):
    return re.findall(r" skip sync g1 asterwake open$", device.log(), re.M)


def test_a_running_source_does_not_hold_a_close_sync(linked):
    nx = linked
    play(nx, BN_PKG, "bn2")
    assert nx.run("now", "bananative", "close").returncode == 0
    # Banana Native is back on screen before the sync runs.
    is_open(nx, BN_PKG, BN_PID)
    assert nx.run("sync", "g1", "close").returncode == 0, nx.log()
    assert progress(nx, AW_PKG) == "bn2 progress"
    assert ledger(nx)["STATE"] == ["ok", "-"]
    assert not re.search(r" skip sync ", nx.log())
    assert "am force-stop" not in "\n".join(nx.shim_calls())


def test_a_running_source_does_not_refuse_a_request(nx):
    is_open(nx, BN_PKG, BN_PID)
    r = request(nx, "bananative")
    assert r.returncode == 0, (r.stdout, nx.log(), sync_txt(nx))
    assert progress(nx, AW_PKG) == "bn1 progress"
    assert ["GROUP", "g1", "ok", "-"] in sync_txt(nx)


@pytest.mark.parametrize("adj, copied", [(0, False), (100, False), (101, True), (150, True), (199, True)])
def test_target_counts_as_open_only_at_open_adj(linked, adj, copied):
    nx = linked
    play(nx, BN_PKG, "bn2")
    assert nx.run("now", "bananative", "close").returncode == 0
    nx.running(AW_PKG, AW_PID)
    nx.adj(AW_PID, adj)
    assert nx.run("sync", "g1", "close").returncode == 0, nx.log()
    if copied:
        assert progress(nx, AW_PKG) == "bn2 progress"
        assert ledger(nx)["STATE"] == ["ok", "-"]
        assert skips(nx) == []
    else:
        assert progress(nx, AW_PKG) == "bn1 progress"
        assert ledger(nx)["STATE"] == ["pending", "open", "asterwake"]
        assert len(skips(nx)) == 1
    assert "am force-stop" not in "\n".join(nx.shim_calls())


def test_close_takes_only_retry(linked):
    assert linked.run("sync", "g1", "close", "later").returncode == 2


def test_watcher_retries_once_the_target_leaves_the_foreground(linked):
    nx = linked
    play(nx, BN_PKG, "bn2")
    assert nx.run("now", "bananative", "close").returncode == 0
    is_open(nx, AW_PKG, AW_PID)
    assert nx.run("sync", "g1", "close").returncode == 0
    assert ledger(nx)["STATE"] == ["pending", "open", "asterwake"]
    # The source is open again too: it doesn't matter.
    is_open(nx, BN_PKG, BN_PID)
    start(nx)
    assert nx.wait_log(r" open bananative$") and nx.wait_log(r" open asterwake$"), nx.log()
    time.sleep(0.5)
    assert progress(nx, AW_PKG) == "bn1 progress"
    # Asterwake drops behind another app (still above CLOSE_ADJ's line, so the watcher
    # keeps it open), and the next check retries.
    nx.adj(AW_PID, 150)
    assert nx.wait_log(rf" sync g1 {TID} bananative -> asterwake pre=", count=2), nx.log()
    nx.run("stop")
    assert progress(nx, AW_PKG) == "bn2 progress"
    assert ledger(nx)["STATE"] == ["ok", "-"]
    # Retries while it was in the foreground left no lines.
    assert len(skips(nx)) == 1
    assert "am force-stop" not in "\n".join(nx.shim_calls())


def test_watcher_retries_a_pending_ledger_without_a_target(linked):
    """A ledger from before A19 (or pending busy) names no target: either closed member retries."""
    nx = linked
    play(nx, BN_PKG, "bn2")
    assert nx.run("now", "bananative", "close").returncode == 0
    led = nx.dev(f"{DEST}/_sync/g1.state")
    lines = [line for line in nx.read(led).splitlines() if not line.startswith("STATE")]
    with open(led, "w") as f:
        f.write("\n".join(lines + ["STATE\tpending\topen"]) + "\n")
    is_open(nx, BN_PKG, BN_PID)
    start(nx)
    assert nx.wait_log(rf" sync g1 {TID} bananative -> asterwake pre=", count=2), nx.log()
    nx.run("stop")
    assert progress(nx, AW_PKG) == "bn2 progress"
    assert ledger(nx)["STATE"] == ["ok", "-"]


def test_a_restoring_target_still_holds_the_retry(linked):
    nx = linked
    play(nx, BN_PKG, "bn2")
    assert nx.run("now", "bananative", "close").returncode == 0
    nx.put(f"{RUN}/restoring.asterwake", "")
    assert nx.run("sync", "g1", "close").returncode == 0
    assert ledger(nx)["STATE"] == ["pending", "open", "asterwake"]
    assert nx.run("sync", "g1", "close", "retry").returncode == 0
    assert progress(nx, AW_PKG) == "bn1 progress"
    assert len(skips(nx)) == 1
    os.remove(nx.dev(f"{RUN}/restoring.asterwake"))
    assert nx.run("sync", "g1", "close", "retry").returncode == 0, nx.log()
    assert progress(nx, AW_PKG) == "bn2 progress"
    assert len(sync_lines(nx)) >= 2
