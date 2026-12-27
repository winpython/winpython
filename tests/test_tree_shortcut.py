# -*- coding: utf-8 -*-
"""wppm.tree(): the one-call tree for notebooks, on the running environment."""
import wppm


def test_tree_of_one_package(capsys):
    wppm.tree("pytest", depth=1)
    out = capsys.readouterr().out
    assert out.startswith("pytest==")
    assert "    pluggy==" in out


def test_tree_json(capsys):
    import json
    wppm.tree("pytest", depth=1, json=True)
    assert json.loads(capsys.readouterr().out)[0]["package"] == "pytest"


def test_review_security_only(monkeypatch, capsys):
    from wppm import audit
    rows = [{"package": "pytest", "version": "1", "id": "GHSA-x", "fixed": "2", "severity": "HIGH", "summary": "s"}]
    monkeypatch.setattr(audit, "audit", lambda pins: rows if len(pins) > 1 or pins[0][0] != "pytest" else [])
    wppm.review(security_only=True)
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "pytest 1 -> 2  HIGH  GHSA-x"
    assert out[-1].endswith("1 advisories in 1 packages")
