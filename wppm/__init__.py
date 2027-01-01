# -*- coding: utf-8 -*-
"""
WinPython License Agreement (MIT License)
-----------------------------------------

Copyright (c) 2009-2013 Pierre Raybaut
Copyright (c) 2014-2026+  The Winpython development team https://github.com/winpython/

Permission is hereby granted, free of charge, to any person
obtaining a copy of this software and associated documentation
files (the "Software"), to deal in the Software without
restriction, including without limitation the rights to use,
copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the
Software is furnished to do so, subject to the following
conditions:

The above copyright notice and this permission notice shall be
included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES
OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT
HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR
OTHER DEALINGS IN THE SOFTWARE.
"""

__version__ = '18.5.20270101'
__license__ = __doc__
__project_url__ = 'http://winpython.github.io/'


def tree(package=".", extra="", depth=99, up=False, json=False, target=None):
    """Print the dependency tree of `package`, or of the whole environment from its top-level packages.

    One call for a notebook or JupyterLite: `import wppm; wppm.tree()` is `wppm -tl -p`,
    `wppm.tree("pandas", "mysql")` is `wppm -p pandas[mysql] -l99`, up=True is `-r`.
    No subprocess. `target` is another Python, as for piptree.PipData.
    """
    from .piptree import PipData
    pip = PipData(target)
    walk = pip.up if up else pip.down
    print(walk(package, extra, depth, format="json" if json else "text", top_level=package == "."))


def review(security_only=False, days=44, downloads=False, verbose=False, top_level=False, target=None):
    """Print what is worth upgrading in this environment, security first, worst severity first.

    One call for a notebook or JupyterLite: `import wppm; wppm.review()` is `wppm -o`,
    `wppm.review(security_only=True)` is `wppm -sa`. `days` is how long a release
    must have stood, `downloads` adds the ClickPy counts (-dl), `verbose` lists each
    advisory (-sa -v). With security_only, `top_level` is `-sa -tl`: one line per
    package somebody chose, with what it carries; with `verbose`, every branch.
    No subprocess; needs network. `target` is another Python.
    """
    from . import audit, outdated, piptree
    pip = piptree.PipData(target)
    pins = [(key, dist["version"]) for key, dist in pip.distro.items()]
    if security_only:
        rows = audit.audit(pins)
        upgrades = audit.upgrades(rows)
        if top_level:
            forest = audit.exposure(pip.exposed(upgrades), rows, upgrades)
            lines = pip._format_tree(forest, 4, "text").splitlines() if verbose else audit.exposure_lines(forest)
        else:
            lines = audit.report(rows, upgrades, verbose)
        lines.append(f"# {len(pins)} packages checked, {len(rows)} advisories in {len({r['package'] for r in rows})} packages")
    else:
        requires = {(key, dist["version"]): dist["requires_raw"] for key, dist in pip.distro.items()}
        abi = outdated.target_abi(target)
        rows, missing = outdated.outdated(pins, days, abi, requires)
        if downloads:
            outdated.add_downloads(rows)
        lines = outdated.report(rows, days)
        counts = "; ".join(f"{n} {s}" for s in outdated.HEADINGS if (n := sum(r["state"] == s for r in rows)))
        lines.append(f"# {len(pins)} packages checked for {abi}: {counts}" + (f", {missing} not on PyPI" if missing else ""))
    print("\n".join(lines))


def check(target=None):
    """Print what installed packages need and do not have: missing, or at a version that does not suit.

    One call for a notebook or JupyterLite: `import wppm; wppm.check()` is `wppm --check`.
    `wppm.tree(".!", ".")` shows what optional extras miss. No subprocess, no network.
    `target` is another Python.
    """
    from .piptree import PipData
    print(PipData(target).check_report()[0])


def lite(target=None):
    """Which packages of this environment could move to JupyterLite, and what stops the others.

    One call for a notebook or JupyterLite: `import wppm; wppm.lite()` draws the
    environment as a map, `print(wppm.lite())` says it as text. "Could install" is
    not "will run": threads, sockets or subprocess are not there in a browser.
    No subprocess; needs network (PyPI, and Pyodide's package list). `target` is another Python.
    """
    from .browser import Lite
    return Lite(target)
