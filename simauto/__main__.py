"""Command line.

    python -m simauto new      hysys "C:\\path\\case.hsc" jobs\\my_job.toml   write a fill-in job file for any case

    python -m simauto run      jobs\\my_job.toml     run every scenario and write the results
    python -m simauto check    jobs\\my_job.toml     only open the case and test every address (fast)
    python -m simauto inspect  hysys  "C:\\path\\case.hsc"       list streams, columns and specs
    python -m simauto inspect  aspenplus "C:\\path\\case.bkp"    list blocks and streams

``check`` is the one to use after editing a job file: it takes seconds and catches typos in names.
``inspect`` helps you write a job file for a new case, because it prints the exact names to use.
"""

import json
import sys

from .runner import APPS, JobError, _open, run_job


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2 or argv[0] not in ("run", "check", "inspect", "new"):
        print(__doc__)
        return 2
    cmd = argv[0]
    try:
        if cmd == "new":
            if len(argv) < 4 or argv[1].lower() not in APPS:
                print('usage: python -m simauto new hysys|aspenplus "<case file>" "<new job file>.toml"')
                return 2
            from .newjob import write_new_job
            p = write_new_job(argv[1].lower(), argv[2], argv[3])
            print(f"Job file written: {p}\nOpen it, follow the 4 steps at the top, then run:"
                  f'\n  python -m simauto check "{p}"')
        elif cmd == "run":
            run_job(argv[1])
        elif cmd == "check":
            run_job(argv[1], only_preflight=True)
        else:
            app = argv[1].lower().replace(" ", "")
            if app not in APPS or len(argv) < 3:
                print("usage: python -m simauto inspect hysys|aspenplus <case file>")
                return 2
            case = _open(app, argv[2], visible=False)
            try:
                print(json.dumps(case.inventory(), indent=2))
            finally:
                case.close()
    except JobError as e:
        print(f"\nJOB FILE PROBLEM\n{e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
