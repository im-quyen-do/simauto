"""Command line.

    python -m simauto check  examples\\ccs_aspenplus.toml   test the job file against the case (seconds)
    python -m simauto run    examples\\ccs_aspenplus.toml   run every scenario and write the results

Use ``check`` after every edit of a job file. It opens the case, checks the model, applies the plant
basis and reads every result address once, without running a single scenario.
"""

import sys

from .runner import JobError, run_job


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2 or argv[0] not in ("run", "check"):
        print(__doc__)
        return 2
    try:
        run_job(argv[1], only_preflight=(argv[0] == "check"))
    except JobError as e:
        print(f"\nJOB FILE PROBLEM\n{e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
