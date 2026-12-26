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
