"""simauto: run Aspen Plus and Aspen HYSYS cases from a settings file instead of by hand.

The package has five parts. Each one is a separate module so you can read them one at a time:

    aspen_plus.py   talks to Aspen Plus through its COM interface (open, set, run, read, save)
    hysys.py        talks to Aspen HYSYS through its COM interface (same jobs, different API)
    expressions.py  evaluates small formulas such as "100 * (co2_in - co2_out) / co2_in" safely
    checks.py       decides whether a run is trustworthy (converged, values in range, balances close)
    runner.py       reads a job file (TOML), runs every scenario, and writes the results and the report

Start with README.md for a walk-through, then read runner.py, which calls everything else.
"""

__version__ = "1.0.0"
