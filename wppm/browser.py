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
    pointless  it would install, for little or nothing: see POINTLESS
No dependency, no JavaScript: one SVG string. Needs network.
"""
import gzip
import json
import math
from datetime import date
from html import escape

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

from . import outdated, piptree, utils

LOCK = "https://cdn.jsdelivr.net/npm/pyodide/pyodide-lock.json"   # of the latest Pyodide release
# there before you install anything, with what they stand on: another version is refused
KERNEL = {"comm", "ipykernel", "ipython", "jedi", "piplite", "pyodide-kernel", "widgetsnbextension"}
# they install, with little or nothing to do in a browser; kept when another package needs them
POINTLESS = {
    "aiofile": "needs threads",
    "aiosqlite": "needs threads",
    "argcomplete": "needs a terminal",
    "azure-cosmos": "its server usually refuses calls from a browser",
    "build": "is for packaging",
    "cython": "needs a C compiler",
    "flit": "is for packaging",
    "foundry-local-sdk": "needs the Foundry Local program",
    "hatchling": "is for packaging",
    "julia": "needs the julia program",
    "mysql-connector-python": "needs a TCP connection",
    "pg8000": "needs a TCP connection",
    "ptpython": "needs a terminal",
    "pybind11": "needs a C++ compiler",
    "pypandoc": "needs the pandoc program",
    "pyperclip": "needs a desktop",
    "pyqtgraph": "needs a desktop",
    "pyserial": "needs hardware",
    "pysocks": "needs a TCP connection",
    "pyusb": "needs hardware",
    "pyvisa": "needs hardware",
    "quart": "is for a server",
    "redis": "needs a TCP connection",
    "requests-ntlm": "needs a TCP connection",
    "sounddevice": "needs hardware",
    "sphinx": "is for building docs",
    "sphinx-rtd-theme": "is for building docs",
    "trio": "needs a system event loop",
    "twine": "is for packaging",
    "waitress": "is a server",
    "wheel": "is for packaging",
    "yt-dlp": "sites usually refuse calls from a browser",
}
COLORS = {"pure": "#5ec8f2", "pyodide": "#ffd75e", "pypi": "#ff9f45", "pointless": "#b48cff", "blocked": "#ff5470", "unknown": "#8b93a7"}
SAYS = {"pure": "pure Python", "pyodide": "ships with Pyodide", "pypi": "WebAssembly wheel on PyPI",
        "pointless": "no use in a browser", "blocked": "no wheel for a browser", "unknown": "no answer from PyPI"}


def _json(url, accept="application/json"):
    import urllib.request
    with utils.urlopen(urllib.request.Request(url, headers={"Accept": accept, "Accept-Encoding": "gzip"})) as answer:
        body = answer.read()   # a browser hands it over already unzipped
    return json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body)


def _python_ok(spec, python):
    try:
        return not spec or SpecifierSet(spec).contains(python)
    except InvalidSpecifier:
        return True


def _version(text):
    try:
        return Version(text)
    except InvalidVersion:
        return None


def route(name, python, abi, plat):
    """How a package reaches the browser from PyPI (pypi, pure, blocked, or unknown), and its versions that can."""
    try:
        files = _json(f"https://pypi.org/simple/{name}/", "application/vnd.pypi.simple.v1+json")["files"]
    except OSError:   # not on PyPI, or no network
        return "unknown", set()
    # one year up to the newest file: a pure wheel of ten years ago says nothing about today's releases
    newest = max((f.get("upload-time") or "" for f in files), default="")
    since = f"{int(newest[:4]) - 1}{newest[4:]}" if newest else ""
    fit = [f for f in files if not f.get("yanked") and _python_ok(f.get("requires-python"), python)
           and outdated.wheel_fits(f["filename"], abi, plat)]
    versions = {_version(f["filename"].split("-")[1]) for f in fit} - {None}
    wheels = [f["filename"] for f in fit if (f.get("upload-time") or "") >= since]
    if any(plat in w for w in wheels):
        return "pypi", versions
    return ("pure" if wheels else "blocked"), versions


def _asked(name, version):
    """The names `version` of a package asks for on PyPI, whatever the markers; none without an answer."""
    try:
        texts = _json(f"https://pypi.org/pypi/{name}/{version}/json")["info"]["requires_dist"] or []
    except OSError:
        return set()
    return {piptree.PipData.split_requirement(text)[0] for text in texts}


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
        self.ships = {}   # name -> version in Pyodide
        builds = {}   # compiled by Pyodide, installed here -> what Pyodide says it needs
        for package in lock["packages"].values():
            key = pip.normalize(package["name"])
            self.ships[key] = package["version"]
            shipped[key] = "pyodide" if "wasm32" in package["file_name"] else "pure"
            if key in pip.distro and shipped[key] == "pyodide":   # its build has its own needs: polars, no polars-runtime
                builds[key] = {pip.normalize(d) for d in package["depends"]}
        # Pyodide forgets some (mypy: pathspec, mypy-extensions), so PyPI is asked about that version too
        ask = [k for k, asked in builds.items() if any(r["req_key"] not in asked for r in pip.distro[k]["requires_dist"])]
        for key, more in zip(ask, utils.parallel_map(lambda k: _asked(k, self.ships[k]), ask, 12)):
            asked = builds[key] | more
            pip.distro[key]["requires_dist"] = [r for r in pip.distro[key]["requires_dist"] if r["req_key"] in asked]

        reach = {k: pip.dependency_closure(k) for k in pip.distro}
        # not the needs of the real ipykernel (tornado, pyzmq): JupyterLite has its own
        self.there = KERNEL.union(*(reach.get(k, ()) for k in ("comm", "ipython", "jedi")))
        keys = sorted(set(self.roots).union(*(reach[r] for r in self.roots)))
        self.reach = {k: reach[k] for k in keys}
        self.names = {k: pip.distro[k]["name"] for k in keys}
        self.version = {k: pip.distro[k]["version"] for k in keys}
        ask = [k for k in keys if k not in shipped]
        self.status = {k: shipped.get(k) for k in keys}
        self._route = lambda k: route(k, python, abi, plat)
        answers = dict(zip(ask, utils.parallel_map(self._route, ask, 12)))
        self.status.update({k: state for k, (state, _) in answers.items()})
        self.versions = {k: versions for k, (_, versions) in answers.items()}   # those a browser can take
        self.status.update({k: "pointless" for k in keys if k in POINTLESS and self.status[k] not in ("blocked", "unknown")})
        self._environment = {**pip.environment, "extra": ""}
        self._requires = {k: pip.distro[k]["requires_raw"] for k in keys}
        self.needs = {k: {r["req_key"] for r in pip.distro[k]["requires_dist"]} & reach[k] for k in keys}
        self.users = {k: sum(k in self.reach[other] for other in keys) for k in keys}
        # unknown stops too: better a package too few than a promise not checked
        self.stopped = {k: sorted(d for d in reach[k] | {k} if self.status[d] in ("blocked", "unknown")
                                  or d == k and self.status[k] == "pointless") for k in keys}

    def count(self, state):
        return sum(s == state for s in self.status.values())

    def _stops(self, key):
        """What keeps `key` out, in words."""
        return POINTLESS[key] if self.status[key] == "pointless" else ", ".join(self.names[b] for b in self.stopped[key])

    @property
    def ready(self):
        return [r for r in self.roots if not self.stopped[r]]

    def __str__(self):
        out = [f"# {len(self.ready)} of your {len(self.roots)} top-level packages could move to JupyterLite (Python {self.python})"]
        out += [f"#   {self.count(s):4d} {SAYS[s]}" for s in COLORS if self.count(s)]
        out += [f"{self.names[r]}  <- {self._stops(r)}" for r in self.roots if self.stopped[r]]
        return "\n".join(out)

    __repr__ = __str__

    def _asks(self, key):
        """What the installed version of `key` asks in a browser: [(name, normalized name, specifier)]."""
        out = []
        for text in self._requires[key]:
            try:
                req = Requirement(text)
            except InvalidRequirement:
                continue
            if not req.marker or req.marker.evaluate(self._environment):
                out.append((req.name, piptree.PipData.normalize(req.name), req.specifier))
        return out

    def requirements(self, only=()):
        """A complete set for JupyterLite's `%pip install --no-deps -r`: `only` these packages, or all top-level ones.

        Complete, because the installer there takes the newest of each dependency as it meets it
        and never goes back: a cap met later stops it. Versions are the installed ones where a browser
        can take them, else the newest that suits the others. Pyodide's packages come at Pyodide's version.
        """
        wanted = [piptree.PipData.normalize(name) for name in only] or self.roots
        if absent := [name for name in wanted if name not in self.names]:
            raise ValueError(f"not installed here: {', '.join(absent)}")
        chosen = set().union(*({r} | self.reach[r] for r in wanted if not self.stopped[r]))
        own = sorted(k for k in chosen if k not in self.ships and k not in self.there)
        asks = {k: self._asks(k) for k in own}
        caps = {}
        for k in own:
            for _, key, spec in asks[k]:
                caps[key] = caps.get(key, SpecifierSet()) & spec
        # Pyodide's version does not do, or not installed here: PyPI may have one
        ask = [k for k in caps if k not in self.there and k not in self.versions
               and not (k in self.ships and caps[k].contains(self.ships[k], prereleases=True))]
        versions_of = {**self.versions, **{k: v for k, (_, v) in zip(ask, utils.parallel_map(self._route, ask, 12))}}
        lines, clash = {}, {}

        def pin(key, versions):
            """The installed version, else the newest one that suits everybody, else none."""
            mine, cap = _version(self.version.get(key, "")), caps.get(key, SpecifierSet())
            return mine if mine in versions else max(cap.filter(versions), default=None)

        for key in set(own) | set(caps):
            name = self.names.get(key, key)
            if key in self.there and key not in self.ships:
                lines[key] = (name, "comes with JupyterLite")
            elif key in self.ships:
                ships, mine = self.ships[key], self.version.get(key)
                lines[key] = (name, f"Pyodide ships {ships}" + (f", you have {mine}" if mine not in (ships, None) else ""))
                short = [(k, spec) for k in own for _, asked, spec in asks[k]
                         if asked == key and not spec.contains(ships, prereleases=True)]
                if short:
                    version = None if key in self.there else pin(key, versions_of[key])
                    if version:
                        lines[key] = (f"{name}=={version}", f"Pyodide ships {ships}, too far for {self.names[short[0][0]]}")
                    else:
                        clash.update({k: f"{self.names[k]} needs {name}{spec}, Pyodide ships {ships}" for k, spec in short})
            else:
                version = pin(key, versions_of[key])
                if version:
                    mine = self.version.get(key)
                    why = "" if version == _version(mine or "") else f"{mine} has no wheel for a browser" if mine else "asked in a browser only"
                    lines[key] = (f"{name}=={version}", why)
                else:
                    clash.update({k: f"no {name} for a browser suits {self.names[k]}" for k in own if any(a == key for _, a, _ in asks[k])})
                    if key in own:
                        clash[key] = "no version for a browser suits the others"

        kept, left = set(), []
        for r in wanted:
            chain = {r} | self.reach[r]
            if self.stopped[r]:
                why = (self._stops(r) if self.status[r] == "pointless" else SAYS[self.status[r]] if r in self.stopped[r]
                       else "stopped by " + self._stops(r))
            elif bad := sorted(chain & set(clash)):
                why = clash[bad[0]]
            else:
                kept |= chain | {key for k in chain & set(own) for _, key, _ in asks[k]}
                continue
            left.append((f"# {self.names[r]}=={self.version[r]}", why))
        for k in kept - set(lines):   # Pyodide's, that only Pyodide's ask for
            lines[k] = (self.names[k], f"Pyodide ships {self.ships[k]}" if k in self.ships else "comes with JupyterLite")
        rows = [lines[k] for k in sorted(kept)]
        width = max((len(spec) for spec, why in rows + left if why), default=0)
        return "\n".join([f"# wppm --lite, {date.today()}, for JupyterLite (Python {self.python}): %pip install --no-deps -r <this file>"]
                         + [f"{spec:{width}}  # {why}" if why else spec for spec, why in rows + left])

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
                tip += "; stopped by " + self._stops(k)
            elif self.status[k] == "pointless":
                tip += ", " + self._stops(k)
            nodes.append(
                f'<g class="n"><title>{escape(tip)}</title><g class="e">{lines}</g>'
                f'<g transform="translate({x:.1f} {y:.1f})"><circle r="{size + 5:.1f}" fill="{color}" opacity=".16"/><circle r="{size:.1f}" fill="{color}"/>{ring}'
                f'<text class="{"r" if root else "q" if quiet else "d"}" transform="rotate({deg + (180 if flip else 0):.1f})" x="{-off if flip else off:.1f}" dy=".35em" text-anchor="{anchor}">{escape(self.names[k])}</text></g></g>')
        legend, x, y = "", -560, 606
        for s in COLORS:
            if self.count(s):
                label = f"{self.count(s)} {SAYS[s]}"
                if x + 14 + len(label) * 8.2 > 590:   # next line
                    x, y = -560, y + 27
                legend += f'<circle cx="{x}" cy="{y}" r="7" fill="{COLORS[s]}"/><text class="l" x="{x + 14}" y="{y + 5}">{label}</text>'
                x += 40 + len(label) * 8.2
        return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="-600 -660 1200 1310" style="width:100%;max-width:1000px;background:#10131f;border-radius:14px" font-family="system-ui,sans-serif">
<style>.wl .e path{{fill:none;stroke-width:1;opacity:.3;transition:opacity .15s}}.wl:hover .e path{{opacity:.05}}.wl .n:hover .e path{{opacity:1;stroke-width:2}}
.wl text{{fill:#eef1f8}}.wl .r{{font-size:15px;font-weight:600}}.wl .d,.wl .q{{font-size:13px;paint-order:stroke;stroke:#10131f;stroke-width:4px;stroke-linejoin:round}}.wl .q{{opacity:0;pointer-events:none}}.wl .n:hover .q{{opacity:1}}.wl .l{{font-size:15px}}.wl .n:hover text{{fill:#fff;font-weight:700}}</style>
<g class="wl"><rect x="-600" y="-660" width="1200" height="1310" fill="#10131f"/>
<text x="-560" y="-606" font-size="30" font-weight="700">{len(self.ready)} of {len(self.roots)} top-level packages could move to JupyterLite</text>
<text x="-560" y="-576" font-size="16" style="fill:#b9c1d6">Rim: what you chose. Centre: what everything stands on. Small dots: pure Python. Dashed red: stopped by a dependency.</text>
{"".join(nodes)}{legend}</g></svg>'''
