# -*- coding: utf-8 -*-
"""Could this environment live in a browser? The answer behind wppm.lite().

Not named lite.py: importing a submodule of that name would replace the
wppm.lite function by the module.

What somebody chose is on the rim, what it stands on is toward the centre.
Colour says how each package reaches JupyterLite (Pyodide kernel):
    pure     a py3-none-any wheel: it installs, whether it runs is not promised
    pyodide  compiled, shipped with Pyodide (often at another version)
    pypi     compiled, PyPI has a WebAssembly wheel for this Pyodide (PEP 783)
    blocked  no wheel a browser can take
No dependency, no JavaScript: one SVG string. Needs network.
"""
import json
import math
from html import escape

from packaging.specifiers import InvalidSpecifier, SpecifierSet

from . import outdated, piptree, utils

LOCK = "https://cdn.jsdelivr.net/npm/pyodide/pyodide-lock.json"   # of the latest Pyodide release
COLORS = {"pure": "#5ec8f2", "pyodide": "#ffd75e", "pypi": "#ff9f45", "blocked": "#ff5470", "unknown": "#8b93a7"}
SAYS = {"pure": "pure Python", "pyodide": "ships with Pyodide", "pypi": "WebAssembly wheel on PyPI",
        "blocked": "no wheel for a browser", "unknown": "no answer from PyPI"}


def _json(url, accept="application/json"):
    import urllib.request
    with utils.urlopen(urllib.request.Request(url, headers={"Accept": accept})) as answer:
        return json.loads(answer.read())


def _python_ok(spec, python):
    try:
        return not spec or SpecifierSet(spec).contains(python)
    except InvalidSpecifier:
        return True


def route(name, python, abi, plat):
    """How a package Pyodide does not ship reaches the browser: pypi, pure, blocked, or unknown."""
    try:
        files = _json(f"https://pypi.org/simple/{name}/", "application/vnd.pypi.simple.v1+json")["files"]
    except OSError:   # not on PyPI, or no network
        return "unknown"
    # one year up to the newest file: a pure wheel of ten years ago says nothing about today's releases
    newest = max((f.get("upload-time") or "" for f in files), default="")
    since = f"{int(newest[:4]) - 1}{newest[4:]}" if newest else ""
    wheels = [f["filename"] for f in files if not f.get("yanked") and (f.get("upload-time") or "") >= since
              and _python_ok(f.get("requires-python"), python) and outdated.wheel_fits(f["filename"], abi, plat)]
    if any(plat in w for w in wheels):
        return "pypi"
    return "pure" if wheels else "blocked"


class Lite:
    """The answer: text when printed, a map when a notebook displays it."""

    def __init__(self, target=None):
        pip = piptree.PipData(target)
        lock = _json(LOCK)
        python = lock["info"]["python"]
        minor = ".".join(python.split(".")[:2])
        abi, plat = "cp" + minor.replace(".", ""), f'pyemscripten_{lock["info"]["abi_version"]}_wasm32'
        self.python = python
        self.roots = [pip.split_requirement(text)[0] for text in pip.top_level()["kept"]]

        # from here on, dependencies are those of a browser, not of this machine
        pip.environment.update(sys_platform="emscripten", platform_system="Emscripten", os_name="posix",
                               platform_machine="wasm32", python_version=minor, python_full_version=python)
        pip._marker_evals.clear()
        shipped = {}
        for package in lock["packages"].values():
            key = pip.normalize(package["name"])
            shipped[key] = "pyodide" if "wasm32" in package["file_name"] else "pure"
            if key in pip.distro and shipped[key] == "pyodide":   # its build has its own needs: polars, no polars-runtime
                asked = {pip.normalize(d) for d in package["depends"]}
                pip.distro[key]["requires_dist"] = [r for r in pip.distro[key]["requires_dist"] if r["req_key"] in asked]

        reach = {k: pip.dependency_closure(k) for k in pip.distro}
        keys = sorted(set(self.roots).union(*(reach[r] for r in self.roots)))
        self.reach = {k: reach[k] for k in keys}
        self.names = {k: pip.distro[k]["name"] for k in keys}
        self.version = {k: pip.distro[k]["version"] for k in keys}
        ask = [k for k in keys if k not in shipped]
        self.status = {k: shipped.get(k) for k in keys}
        self.status.update(zip(ask, utils.parallel_map(lambda k: route(k, python, abi, plat), ask, 12)))
        self.needs = {k: {r["req_key"] for r in pip.distro[k]["requires_dist"]} & reach[k] for k in keys}
        self.users = {k: sum(k in self.reach[other] for other in keys) for k in keys}
        # unknown stops too: better a package too few than a promise not checked
        self.stopped = {k: sorted(d for d in reach[k] | {k} if self.status[d] in ("blocked", "unknown")) for k in keys}

    def count(self, state):
        return sum(s == state for s in self.status.values())

    @property
    def ready(self):
        return [r for r in self.roots if not self.stopped[r]]

    def __str__(self):
        out = [f"# {len(self.ready)} of your {len(self.roots)} top-level packages could install in JupyterLite (Python {self.python})"]
        out += [f"#   {self.count(s):4d} {SAYS[s]}" for s in COLORS if self.count(s)]
        out += [f"{self.names[r]}  <- {', '.join(self.names[b] for b in self.stopped[r])}" for r in self.roots if self.stopped[r]]
        return "\n".join(out)

    __repr__ = __str__

    def image(self):
        """The map as an .svg file: a GitHub issue shows it, without what hovering tells."""
        return self._repr_html_().replace("<svg ", '<svg width="1200" height="1310" ', 1)

    def page(self):
        """The map as a file of its own, for `wppm --lite map.html`."""
        return ('<!DOCTYPE html><html lang="en"><meta charset="utf-8"><title>wppm --lite</title>'
                f'<body style="margin:0;background:#10131f;text-align:center">{self._repr_html_()}</body></html>')

    # ---- drawing -------------------------------------------------------
    def _rim(self):
        """Top-level packages in an order that keeps those sharing dependencies side by side."""
        left = sorted(self.roots, key=lambda r: -len(self.reach[r]))
        order = left[:1]
        del left[:1]
        while left:
            last = self.reach[order[-1]]
            best = max(left, key=lambda r: (len(last & self.reach[r]) / (len(last | self.reach[r]) or 1), len(self.reach[r])))
            left.remove(best)
            order.append(best)
        return order

    def _layout(self):
        place = {}
        rim = self._rim()
        for i, r in enumerate(rim):
            place[r] = (2 * math.pi * i / len(rim) - math.pi / 2, 420)
        inner = [k for k in self.names if k not in place]
        bands = [(290, [k for k in inner if self.users[k] <= 2]), (185, [k for k in inner if 3 <= self.users[k] <= 7]),
                 (88, [k for k in inner if self.users[k] > 7])]
        for radius, keys in bands:
            if not keys:
                continue
            want = {}
            for k in keys:
                at = [place[r][0] for r in rim if k in self.reach[r]] or [0]
                want[k] = math.atan2(sum(map(math.sin, at)), sum(map(math.cos, at))) % (2 * math.pi)
            keys = sorted(keys, key=want.get)
            gap = min((24 if radius < 100 else 17) / radius, 2 * math.pi / len(keys))
            for _ in range(400):   # push neighbours apart until each label has its room
                moved = False
                for i, k in enumerate(keys):
                    n = keys[(i + 1) % len(keys)]
                    d = want[n] - want[k] + (2 * math.pi if i == len(keys) - 1 else 0)
                    if n != k and d < gap - 1e-4:
                        want[k] -= (gap - d) / 2
                        want[n] += (gap - d) / 2
                        moved = True
                if not moved:
                    break
            place.update({k: (want[k], radius) for k in keys})
        return place

    def _repr_html_(self):
        place = self._layout()
        xy = {k: (r * math.cos(a), r * math.sin(a)) for k, (a, r) in place.items()}
        nodes = []
        for k in sorted(self.names, key=lambda k: -place[k][1]):
            (x, y), (a, r) = xy[k], place[k]
            color = COLORS[self.status[k]]
            lines = "".join(
                f'<path d="M{x:.0f} {y:.0f}Q{(x + xy[d][0]) * .3:.0f} {(y + xy[d][1]) * .3:.0f} {xy[d][0]:.0f} {xy[d][1]:.0f}" stroke="{COLORS[self.status[d]]}"/>'
                for d in sorted(self.needs[k]))
            root = r == 420
            quiet = not root and self.status[k] == "pure"   # nothing to report: a small dot, named on hover
            size = 7 if root else (3 if quiet else 5) + min(5, math.sqrt(self.users[k]))
            deg = math.degrees(a) % 360
            flip = 90 < deg < 270
            off = (size + 5) * (1 if root else -1)
            anchor = "start" if root != flip else "end"
            ring = f'<circle r="{size + 4:.1f}" fill="none" stroke="{COLORS["blocked"]}" stroke-dasharray="2 3"/>' if root and self.stopped[k] and k not in self.stopped[k] else ""
            tip = f"{self.names[k]} {self.version[k]}: {SAYS[self.status[k]]}"
            if self.stopped[k] and k not in self.stopped[k]:
                tip += "; stopped by " + ", ".join(self.names[b] for b in self.stopped[k])
            nodes.append(
                f'<g class="n"><title>{escape(tip)}</title><g class="e">{lines}</g>'
                f'<g transform="translate({x:.1f} {y:.1f})"><circle r="{size + 5:.1f}" fill="{color}" opacity=".16"/><circle r="{size:.1f}" fill="{color}"/>{ring}'
                f'<text class="{"r" if root else "q" if quiet else "d"}" transform="rotate({deg + (180 if flip else 0):.1f})" x="{-off if flip else off:.1f}" dy=".35em" text-anchor="{anchor}">{escape(self.names[k])}</text></g></g>')
        legend, x = "", -505
        for s in COLORS:
            if self.count(s):
                label = f"{self.count(s)} {SAYS[s]}"
                legend += f'<circle cx="{x}" cy="606" r="7" fill="{COLORS[s]}"/><text class="l" x="{x + 14}" y="611">{label}</text>'
                x += 60 + len(label) * 8.2
        return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="-600 -660 1200 1310" style="width:100%;max-width:1000px;background:#10131f;border-radius:14px" font-family="system-ui,sans-serif">
<style>.wl .e path{{fill:none;stroke-width:1;opacity:.3;transition:opacity .15s}}.wl:hover .e path{{opacity:.05}}.wl .n:hover .e path{{opacity:1;stroke-width:2}}
.wl text{{fill:#eef1f8}}.wl .r{{font-size:15px;font-weight:600}}.wl .d,.wl .q{{font-size:13px;paint-order:stroke;stroke:#10131f;stroke-width:4px;stroke-linejoin:round}}.wl .q{{opacity:0;pointer-events:none}}.wl .n:hover .q{{opacity:1}}.wl .l{{font-size:15px}}.wl .n:hover text{{fill:#fff;font-weight:700}}</style>
<g class="wl"><rect x="-600" y="-660" width="1200" height="1310" fill="#10131f"/>
<text x="-560" y="-606" font-size="30" font-weight="700">{len(self.ready)} of {len(self.roots)} top-level packages could install in JupyterLite</text>
<text x="-560" y="-576" font-size="16" style="fill:#b9c1d6">Rim: what you chose. Centre: what everything stands on. Small dots: pure Python. Dashed red: stopped by a dependency.</text>
{"".join(nodes)}{legend}</g></svg>'''
