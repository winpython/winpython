# -*- coding: utf-8 -*-
"""wppm.check(): what installed packages need and do not have."""
import pytest

import wppm
from wppm import piptree

from conftest import write_dist


@pytest.fixture
def target(tmp_path):
    site = tmp_path / "Lib" / "site-packages"
    site.mkdir(parents=True)
    (tmp_path / "python.exe").write_bytes(b"MZ")
    write_dist(site, "app", "1.0", requires=["My_Lib>=2", "gone", 'extra-only; extra == "x"', 'other-os; sys_platform == "nowhere"'])
    write_dist(site, "my-lib", "1.5")
    write_dist(site, "early", "1.0", requires=["beta-lib>=1.0"])
    write_dist(site, "beta-lib", "2.0b1")   # an installed pre-release counts
    return tmp_path


def test_check_sees_missing_and_wrong_version(target):
    assert piptree.PipData(str(target)).check() == [
        {"package": "app", "version": "1.0", "needs": "My_Lib>=2", "has": "1.5"},
        {"package": "app", "version": "1.0", "needs": "gone", "has": None}]


def test_check_prints(target, capsys):
    wppm.check(str(target))
    out = capsys.readouterr().out.splitlines()
    assert [" ".join(line.split()) for line in out] == [
        "app 1.0 needs My_Lib>=2 has 1.5", "app 1.0 needs gone missing",
        "# 4 packages checked: 1 missing, 1 at a version that does not suit"]


@pytest.mark.parametrize("broken", [True, False])
def test_check_exit_code(target, monkeypatch, capsys, broken):
    from wppm import wppm as cli
    site = target / "Lib" / "site-packages"
    if not broken:
        write_dist(site, "gone", "1.0")
        write_dist(site, "my-lib", "2.0")   # the newest one answers
        import shutil
        shutil.rmtree(site / "my_lib-1.5.dist-info")
    monkeypatch.setattr("sys.argv", ["wppm", "-t", str(target), "--check"])
    with pytest.raises(SystemExit) as stop:
        cli.main()
    assert stop.value.code == int(broken)
    assert len(capsys.readouterr().out.splitlines()) == (3 if broken else 1)
