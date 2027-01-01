# wppm — Manage your Python packages

`wppm` is a complement to `pip`, for **any** Python environment (it was born in
[WinPython](https://winpython.github.io/), the portable Windows distribution, but does
not require it). Keep using `pip` to install and remove things — use `wppm` to *see*
what is actually there.

```console
pip install wppm
```

`wppm` needs Python 3.11 or newer.

No Python at hand? [▶ Try wppm in your browser](https://jupyterlite.github.io/demo/repl/index.html?kernel=python&toolbar=1&code=%25pip%20install%20-q%20wppm%0Aimport%20wppm%0Awppm.tree%28%22.%22%2C%22.%22%29),
thanks to [JupyterLite](https://jupyterlite.readthedocs.io/): nothing to install. Here it maps
JupyterLite's own Python, extras included; `==?` marks what is missing.

## Global navigation commands

**What packages are there?** package version and summary

```console
$ wppm -ls
Package            Version        Summary
__________________ ______________ ______________________________________________________________________
build              1.5.0          A simple, correct Python build frontend
certifi            2026.6.17      Python package for providing Mozilla's CA Bundle.
charset-normalizer 3.4.9          The Real First Universal Charset Detector. Open, modern and actively m
...
```

**What did I actually ask for?** Nothing in an environment records which packages you
chose and which merely came along. `-tl` keeps only the entries nothing else pulls in:

```console
$ wppm -tl
build
duckdb
flake8
flit
pandas
pillow
pipdeptree
pytest
PyYAML
wppm
# 32 entries -> 10 kept, 22 already pulled in
```

**What are the dependencies?**

```console
$ wppm -tl -p
build==1.5.0 ,
    colorama==0.4.6 ;os_name==nt
    packaging==26.2 >=24.0
    pyproject-hooks==1.2.0
duckdb==1.5.4
flake8==7.1.1 ,
    mccabe==0.7.0 (<0.8.0,>=0.7.0)
...
```

## Navigation per package(s)

**What does a package need?** `-p` walks downwards, `-l` says how many levels:

```console
$ wppm -p pandas -l2
pandas==3.0.3 ,
    numpy==2.4.6 >=2.3.3;python_version>=3.14
    python-dateutil==2.9.0.post0 >=2.8.2,
        six==1.17.0 >=1.5
    tzdata==2025.3 ;sys_platform==win32
```

**What packages are upgrade constrained?** `-r` walks upwards, and `!` keeps only the packages
that *pin or cap* the one you name, `.` means to look for *every package*:

```console
$ wppm -r  ".!"
charset-normalizer==3.4.9 ,
    requests==2.34.2 [requires: charset-normalizer<4,>=2]
idna==3.18 ,
    requests==2.34.2 [requires: idna<4,>=2.5]
...
```

> Quoting: `!` and `[` are shell metacharacters in POSIX shells, so quote any argument
> containing them (`wppm -r "pluggy!"`). In `cmd.exe` the quotes are optional.


## Package [Extras] analysis

use brackets to specify extra(s) `[extra]`, `[.]` means *every extra*,
and `!` narrows the answer to what is **missing** — `==?` marks a requirement that is
not installed:

**What am I missing, per flit extra?**
```console
$ wppm -p "flit![.]"
flit[doc]==3.12.0 ,
    pygments-github-lexers==? ;extra==doc
    sphinx==? ;extra==doc
    sphinxcontrib-github-alt==? ;extra==doc
flit[test]==3.12.0 ,
    pytest-cov==? ;extra==test
    responses==? ;extra==test
    testpath==? ;extra==test
    tomli==? ;extra==test
```

**Does everything have what it needs?** `--check` also sees a version that does not suit, extras aside:

```console
$ wppm --check
httpx2 2.16.0  needs idna>=3.18  has 3.11
# 214 packages checked: 0 missing, 1 at a version that does not suit
```

**Which package[extra] may want numpy?**

```console
$ wppm -r "numpy[.]"
numpy==2.4.6 ,
    pandas==3.0.3 [requires: numpy>=2.3.3;python_version>=3.14]
numpy[all]==2.4.6 ,
    duckdb[all]==1.5.4 [requires: numpy;extra==all]
```

## Pruning a requirements file

Given a file, `-tl` answers for that file's entries. Plainly, it prints the pruned list
and nothing else — so the output is a reduced requirement file, `-v` will include the
reason for each pruned package:

```console
$ wppm requirements.txt -tl > requirements_new.txt
# 160 entries -> 112 kept, 48 already pulled in
# 8 repeated, collapsed: brotli, openai, pympler, pytest, python-barcode, ...
```

```console
$ wppm requirements.txt -tl -v
# requirements.txt, sorted, 2026-08-13 19:22:43
# 160 entries -> 112 kept, 48 already pulled in
...
#numpy  # <- baresql, clarabel, cvxpy, dask[array,dataframe,diagnostics], datashader, ...
#scikit-learn  # <- imbalanced-learn, mlxtend, prince, skrub, umap-learn
#whatthepatch  # <- spyder
```

## Answers a script can read

`-p`, `-r`, `-tl`, `-ls` and `-md` all accept `-j` / `--json`, so the same answers can
gate a CI job or be diffed between two environments:

```console
$ wppm -p myapp -j | python -c "import sys,json; s=json.load(sys.stdin); [s.extend(n['depends']) for n in s]; sys.exit(1 if any(not n['installed'] for n in s) else 0)"
```

Better still, skip the terminal: the tree engine is a plain importable module — no
subprocess, no parsing of terminal output.

In a notebook or JupyterLite, one call prints the whole environment from its
top-level packages, like `wppm -tl -p`, and another what is worth upgrading:

```python
>>> import wppm
>>> wppm.tree()                         # wppm.tree("pandas"), up=True, json=True
>>> wppm.review()                       # wppm -o; review(security_only=True) is wppm -sa
>>> wppm.check()                        # what is missing, or at a version that does not suit
>>> wppm.lite()                         # what could move to JupyterLite: a map, or text with print()
```

The same engine, step by step:

```python
>>> from wppm import piptree
>>> pip = piptree.PipData()             # or PipData(target=r"D:\WPy64\python")
>>> print(pip.down("pandas", "mysql"))
pandas[mysql]==3.0.3 ,
    numpy==2.4.6 >=2.3.3;python_version>=3.14
    pymysql==? >=1.1.1;extra==mysql
    python-dateutil==2.9.0.post0 >=2.8.2,
        six==1.17.0 >=1.5
    sqlalchemy==? >=2.0.36;extra==mysql
    tzdata==2025.3 ;sys_platform==win32
>>> pip.summary("pandas")
'Powerful data structures for data analysis, time series, and statistics'
```

`down()` and `up()` return indented text by default, or a JSON string with
`format="json"`; both take `top_level=True` to start from the top-level entries.
`top_level()` itself returns plain data — `kept`, and `dropped` mapping each dropped
entry to whatever pulls it in:

```python
>>> pip.top_level()["kept"]
['build', 'duckdb', 'flake8', 'flit', 'pandas', 'pillow', 'pipdeptree', 'pytest', 'PyYAML', 'wppm']
>>> pip.top_level(["pandas", "numpy", "requests[socks]", "pytest"])["dropped"]
{'numpy': ['pandas']}
```

## Comparing two package lists

`-md` writes a package index. `-diff` compares two:

```console
$ wppm -diff WinPythonslim-64bit-3.13.5.0.md WinPythonslim-64bit-3.14.7.0.md
## Changes from WinPythonslim-64bit-3.13.5.0 to WinPythonslim-64bit-3.14.7.0

### Python packages

New packages:
  * aiofile 3.9.0 (Asynchronous file operations.)

Upgraded packages:
  * numpy 2.2.6 → 2.5.2 (Fundamental package for array computing in Python)

Removed packages:
  * astropy 6.1.6 (Astronomy and astrophysics core library)
```

Any two indexes, in any order: two releases a year apart, or two flavors of the same
one. No distribution is involved, so two downloaded files are enough. WinPython
publishes one index per release and flavor, in
[changelogs/](https://github.com/winpython/winpython/tree/master/changelogs).

## Security advisories

`-sa` asks [osv.dev](https://osv.dev) about the installed packages, or about the pins of
a `pylock.toml` or `requirements.txt`. One line per affected package, with the version
that fixes all its known advisories, and the worst severity GitHub gave them
(LOW, MODERATE, HIGH, CRITICAL; `?` until rated):

```console
$ wppm pylock.toml -sa
mako 1.3.12 -> 1.4.2  MODERATE  GHSA-5639-2j2p-m4mx
nbconvert 7.17.1 -> 7.17.2  HIGH  GHSA-pjvx-prjx-h659
```

A flaw matters through the packages you chose. `-tl` reads the advisories from
the top-level packages down, one line each. When a package's requirement still
excludes the fix, it names the first release of that package that allows it
(asked of PyPI):

```console
$ wppm -sa -tl
flit 4.2.0  HIGH  docutils 0.22.4 -> 0.23.1
spyder 6.1.9  HIGH  docutils 0.22.4 -> 0.23.1 needs sphinx 9.2.0
twine 7.0.0  HIGH  docutils 0.22.4 -> 0.23.1
```

`-sa -tl -v` shows every branch down to the flaw. It needs an installed
environment: a requirements file carries no dependency graph.

`-v` adds each advisory's summary, `-j` gives JSON. The exit code is 1 when anything is
found, so it can gate a build. It needs network access.

## Upgrades worth taking

`-o` proposes upgrades, like `pip list -o`, but only ones that would really install, and
not the release of the day. A version is proposed once it has stood 44 days (`-o 60` for
60). It must still have a wheel for the target Python, free-threaded included. No other
package of the set may forbid it. When the newest one is held back, the newest one that
is not is proposed. Security fixes come first, whatever their age.

```console
$ wppm -o -t D:\WPy64-31521b1\python
# ==== SECURITY (2): advisories against the installed version, whatever its age ====
package    current  proposed  age  note
---------  -------  --------  ---  ----
GitPython  3.1.62   3.2.1     53d  7 advisories

# ==== READY (93): newest release that stood 44+ days and installs here ====
package    current  proposed  age  note
---------  -------  --------  ---  ----
numpy      2.5.3    2.5.4     56d  2.5.5 too new: 20d

# ==== HELD (15): newer releases stood 44+ days, none installs here ====
package    current  proposed  age  note
---------  -------  --------  ---  ----
bokeh      3.9.2    3.10.1    54d  capped by panel 1.9.4: <3.10.0,>=3.7.0
jellyfish  0.8.7    1.3.0     51d  no cp315t wheel
```

It works on a `pylock.toml` or `requirements.txt` too: `wppm pylock.toml -o`. `-j` gives
JSON. It reads PyPI and osv.dev, so it needs network access.

`-dl` adds how many times the current and the proposed versions were downloaded last week,
for security and ready proposals.
Downloads show where everyone else already is. Ready proposals split in two: popular, and
not yet popular (downloaded less than half as much as yours). When most users went to yet
another version, the line says so:

```console
# ==== READY, NOT YET POPULAR (23): stood 44+ days and installs here, but downloaded less than 50% as much as yours ====
package     current  proposed  age  current dl/wk  proposed dl/wk  note
----------  -------  --------  ---  -------------  --------------  ----
cachetools  7.1.4    7.2.4     47d           3.8M            713k  8.0.5 too new: 4d, most used 15M
```

The downloads come from [ClickPy](https://clickpy.clickhouse.com), a free service of ClickHouse, a
third party, which reads PyPI's public download logs. Only package names and versions are
sent, and only with `-dl`. If it does not answer, the report comes without them. Its data moves once a day, so
answers are kept for the day in a local file: a second run asks nothing new.

`-rq` takes the proposals. It prints the requirements file again, with the security and
ready upgrades in it. With `-dl`, "not yet popular" ones wait. Every other line stays as
written. If the file pins hashes, the new versions get the hashes of the files that install
here, so it still works with `pip install --require-hashes`. `-v` adds dated comments on
what changed and what waits:

```console
$ wppm requir.txt -o -rq > requir_new.txt
# 469 packages checked for cp315t: 3 security; 102 ready; 15 held; 75 too new; 104 upgrades taken
```

## Could it move to JupyterLite?

`--lite` says which of the packages you chose could move to
[JupyterLite](https://jupyterlite.readthedocs.io/), a Jupyter that runs in the browser, and what
stops the others. Add a file name to get the same answer as a map: `.html` tells more when
hovered, `.svg` is an image, to drop in a GitHub issue for instance.

```console
$ wppm --lite map.html
# 24 of your 27 top-level packages could move to JupyterLite (Python 3.14.2)
#    122 pure Python
#     25 ships with Pyodide
#      2 WebAssembly wheel on PyPI
#      6 no wheel for a browser
notebook  <- pyzmq, tornado, turbohtml
numba  <- llvmlite, numba
ruff  <- ruff
# map drawn in map.html
```

Packages known to have no use in a browser (`pg8000`, `waitress`...) are left out, unless another one
needs them. For the others, "could move" is not "will run": a browser has no threads, sockets or subprocess to offer.
The answer is for the Pyodide kernel only: the xeus-python one has other packages, numba for instance.

Add `-rq` to get a requirements file, for the packages you name or for all of them:

```console
$ wppm plotly openpyxl --lite -rq > requirements_lite.txt
```

Drop it in JupyterLite, then `%pip install --no-deps -r requirements_lite.txt`: dependencies are
already in the file, at versions that go together. They are yours where a browser can take them, and
Pyodide's for what Pyodide ships. What stays behind is in comments, with the reason.
In a notebook: `print(wppm.lite().requirements(["plotly"]))`. Once installed there, `wppm.check()` says
if something is missing.

## Environments you have not installed anything into

`-t` points `wppm` at *another* Python distribution, and `-ws` at a plain directory of
wheels — so you can inspect a portable distribution, or an offline bundle, without
installing it first:

```console
$ wppm -p "pandas[.]" -t D:\WPy64\python
$ wppm -ls -ws .\wheelhouse\included.wheels --json
```

With `-ws` the facts come from the wheelhouse rather than an installation, so a
requirements list can be pruned before anything is built; where several versions of a
package are present, the newest one answers.

Beyond inspection, `wppm` installs from a wheelhouse or a `pylock.toml` (`-i`, `-ws`,
`-wd`), emits a one-document environment manifest — distribution, tools, packages,
wheelhouse — as Markdown or JSON (`-md`, a lightweight SBOM), and does portability
housekeeping: on any Windows Python, `--movable` / `--fix` rewrite the `Scripts\`
launchers and shebangs between relative and absolute paths, so a directory can be moved
(or pinned back down) without breaking its entry points.

When `wppm` runs `pip`, it runs `python -P -m pip`. A stray `pip.py`, or any other
module, in the current folder then cannot take over the install.

`--register` / `--unregister` associate file extensions, icons, context menu and start
menu entries with the target Python. Each distribution gets its own start menu folder,
so registering one never disturbs another — but note that the target is declared under
the `WinPython` PEP-514 vendor key.

`wppm -h` lists every option.

## Links

- Source code: <https://github.com/winpython/winpython>
- Issues and feature requests: <https://github.com/winpython/winpython/issues>
- Discussions: <https://github.com/winpython/winpython/discussions>
- WinPython distribution: <https://winpython.github.io/>
