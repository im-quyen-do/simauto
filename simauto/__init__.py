"""simauto: MEA CO2 capture (CCS) studies in Aspen Plus and Aspen HYSYS from one job file.

The job file (examples/ccs_*.toml) lists the model, every plant design value, the study, the results
and the checks. The package has five parts. Each one is a separate module so you can read them one at a time:

    aspen_plus.py   talks to Aspen Plus through its COM interface (open, set, run, read, save)
    hysys.py        talks to Aspen HYSYS through its COM interface (same jobs, different API)
    expressions.py  evaluates small formulas such as "100 * (co2_in - co2_out) / co2_in" safely
    checks.py       decides whether a run is trustworthy (converged, values in range, balances close)
    runner.py       reads a job file (TOML), applies the plant, runs every scenario, writes the results

Start with README.md for a walk-through, then read runner.py, which calls everything else.
"""

__version__ = "2.1.0"

# The rest of the package needs Python 3.11 or newer (it reads job files with tomllib). An older
# Python would stop with a confusing SyntaxError, so check first. This block uses only old syntax
# on purpose, so that even a very old Python can run it and print a clear message.
import sys as _sys

if _sys.version_info < (3, 11):
    _sys.exit(
        "simauto needs Python 3.11 or newer, but this is Python %d.%d (%s).\n"
        "Install Python 3.11 or newer from python.org and run the command with that Python.\n"
        "If several Pythons are installed, type  where python  to see them all, then use the\n"
        "full path of the new one, for example:\n"
        '    "C:\\Program Files\\Python313\\python.exe" -m simauto check examples\\ccs_hysys.toml'
        % (_sys.version_info[0], _sys.version_info[1], _sys.executable)
    )
