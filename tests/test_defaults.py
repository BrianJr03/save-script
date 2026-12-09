"""The shipped defaults (savescript.conf.example + savescript_resolve.sh) driven through
savescript_ctl.sh end to end."""
import os

AZAHAR_PKG = "io.github.azaharplus.android"
AZAHAR_URI = "content://com.android.externalstorage.documents/tree/3A0D-5000%3AAyn%20Thor%2FAzahar"
USER = "/storage/3A0D-5000/Ayn Thor/Azahar"
ID0 = "0" * 32
TITLE = f"{USER}/sdmc/Nintendo 3DS/{ID0}/{'1' * 32}/title/00040000/00055d00"
NAND_TITLE = f"{USER}/nand/{ID0}/title/00040010/00020000"


def test_azahar_skips_installed_title_content(device):
    os.remove(os.path.join(device.here, "savescript.conf"))  # the example is used
    device.put(f"/data/data/{AZAHAR_PKG}/shared_prefs/{AZAHAR_PKG}_preferences.xml",
               f'<map>\n    <string name="CITRA_DIRECTORY">{AZAHAR_URI}</string>\n</map>\n')
    device.put(f"{TITLE}/content/00000000.app", "big game")
    device.put(f"{TITLE}/content/00000000.tmd", "tmd")
    device.put(f"{TITLE}/data/00000001/main", "save")
    device.put(f"{USER}/sdmc/Nintendo 3DS/{ID0}/{'1' * 32}/extdata/00000000/00000a00/user", "ext")
    device.put(f"{NAND_TITLE}/content/00000000.app", "system app")
    device.put(f"{USER}/nand/data/{ID0}/sysdata/00010011/00000000", "sys")
    r = device.run("now", "azaharplus")
    assert r.returncode == 0, device.log()
    snap = device.snaps("azaharplus")[0]
    names = device.archive_names("azaharplus", snap)
    assert not [n for n in names if "/content/" in n], names
    assert f"{TITLE}/data/00000001/main"[1:] in names
    assert len(names) == 3, names
    device.put(f"{TITLE}/content/00000000.app", "updated game")
    device.run("now", "azaharplus")
    assert device.log_lines()[-1].endswith("skip azaharplus unchanged")
