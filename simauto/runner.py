"""The runner: read a job file, run every scenario, check it, and write the results.

What happens when you run a job, step by step
---------------------------------------------
1. Read the job file (TOML) and check it for mistakes before any simulator is opened:
   unknown names, scenario values outside the min/max you allowed, missing case file.
2. Copy the case file into a new, time-stamped run folder. The original file is never changed.
3. Open the copy in Aspen Plus or HYSYS.
4. Read every input and result address once ("preflight"). A typo in an address stops the job here,
   in seconds, instead of after an hour of runs.
5. Remember the starting value of every input (the base case).
6. For each scenario:
     a. set every declared input: the scenario's value if it gives one, otherwise the base value.
        This means scenarios never inherit leftovers from the scenario before them.
     b. run the simulator with a time limit,
     c. read the results, convert units, compute derived results,
     d. run all checks,
     e. optionally save the solved case as its own file,
     f. write one line to the log and one row to the results table.
7. Optionally search for an input value that hits a target (goal seek), e.g. the reboiler duty that
   gives 90 % capture.
8. Write results.csv, results.xlsx (FAIL rows in red) and summary.html, and close the simulator.
"""

from __future__ import annotations

import csv
import datetime as dt
import html
import os
import shutil
import tomllib

from . import checks as C
from .expressions import evaluate

APPS = {"aspenplus": "simauto.aspen_plus:AspenPlusCase", "hysys": "simauto.hysys:HysysCase"}


class JobError(ValueError):
    """A mistake in the job file, reported before the simulator is opened."""


# ====================================================================== job file
def load_job(path: str) -> dict:
    path = os.path.abspath(path)
    with open(path, "rb") as f:
        job = tomllib.load(f)
    job["_dir"] = os.path.dirname(path)
    job["_file"] = path
    j = job.setdefault("job", {})
    app = j.get("app", "").lower().replace(" ", "")
    if app not in APPS:
        raise JobError(f"[job] app must be one of {list(APPS)}, got {j.get('app')!r}")
    j["app"] = app
    case = os.path.normpath(os.path.join(job["_dir"], j.get("case", "")))
    if not os.path.isfile(case):
        raise JobError(f"[job] case file not found: {case}")
    j["case"] = case
    j.setdefault("name", os.path.splitext(os.path.basename(path))[0])
    j.setdefault("output_dir", "runs")
    j.setdefault("timeout_s", 900)
    j.setdefault("visible", True)
    j.setdefault("save_cases", False)

    job.setdefault("inputs", {})
    job.setdefault("outputs", {})
    job.setdefault("derived", {})
    job.setdefault("checks", [])
    for name, spec in list(job["inputs"].items()) + list(job["outputs"].items()):
        if "path" not in spec:
            raise JobError(f"{name!r} has no path")
    for name, spec in job["derived"].items():
        if isinstance(spec, str):
            job["derived"][name] = {"formula": spec}

    job["_scenarios"] = _scenarios(job)
    _validate_values(job)
    return job


def _scenarios(job) -> list[dict]:
    """Build the scenario list from [[scenario]] tables and/or one [sweep] table."""
    out = []
    for s in job.get("scenario", []):
        out.append({"name": str(s.get("name", f"scenario {len(out) + 1}")), "set": dict(s.get("set", {}))})
    sw = job.get("sweep")
    if sw:
        inp = sw["input"]
        for v in sw["values"]:
            out.append({"name": f"{inp} = {v:g}", "set": {inp: v}})
    if not out and not job.get("goal"):
        out.append({"name": "base case", "set": {}})
    return out


def _validate_values(job):
    """Catch typing mistakes in the job file: unknown input names and values outside min/max."""
    problems = []
    for s in job["_scenarios"]:
        for name, v in s["set"].items():
            spec = job["inputs"].get(name)
            if spec is None:
                problems.append(f"scenario {s['name']!r}: {name!r} is not declared under [inputs]")
                continue
            lo, hi = spec.get("min"), spec.get("max")
            if (lo is not None and v < lo) or (hi is not None and v > hi):
                problems.append(f"scenario {s['name']!r}: {name} = {v} is outside the allowed range [{lo}, {hi}]")
    g = job.get("goal")
    if g:
        if g.get("input") not in job["inputs"]:
            problems.append(f"[goal] input {g.get('input')!r} is not declared under [inputs]")
        if g.get("output") not in set(job["outputs"]) | set(job["derived"]):
            problems.append(f"[goal] output {g.get('output')!r} is not an output or derived result")
    if problems:
        raise JobError("The job file has problems, nothing was run:\n  - " + "\n  - ".join(problems))


# ====================================================================== helpers
def _open(app: str, path: str, visible: bool):
    mod, cls = APPS[app].split(":")
    module = __import__(mod, fromlist=[cls])
    return getattr(module, cls)(path, visible=visible)


class Log:
    def __init__(self, path):
        self.f = open(path, "w", encoding="utf-8")

    def __call__(self, *a):
        s = " ".join(str(x) for x in a)
        print(s, flush=True)
        self.f.write(s + "\n")
        self.f.flush()


# One rule for units, used for inputs and outputs alike:
#
#     value in the job file  =  value in the simulator x scale + offset
#
# Reading applies the rule forwards, writing applies it backwards. Example: HYSYS keeps a duty spec
# in kW and the job file uses MW, so scale = 0.001 (164877 kW x 0.001 = 164.877 MW). Writing 160 MW
# then sends 160 / 0.001 = 160000 kW to HYSYS.

def _scale(spec) -> float:
    """``scale`` may be a number or a short formula string such as "1/3.6e6" (kJ/hr -> MW)."""
    s = spec.get("scale", 1.0)
    return float(evaluate(s, {})) if isinstance(s, str) else float(s)


def _read(case, spec):
    """Read one input or output and convert it to the unit used in the job file.

    ``path`` may be a list, in which case the values are added (handy in Aspen Plus, where the
    total CO2 in a stream is the sum of molecular CO2 and the ions that carry it)."""
    paths = spec["path"] if isinstance(spec["path"], list) else [spec["path"]]
    raw = [case.get(p) for p in paths]
    if all(r is None for r in raw):
        return None
    total = sum(float(r) for r in raw if r is not None)
    return total * _scale(spec) + spec.get("offset", 0.0)


def _to_raw(spec, value):
    """Turn a job-file value into the simulator's own unit (the rule above, backwards)."""
    return (value - spec.get("offset", 0.0)) / _scale(spec)


# ====================================================================== main entry
def run_job(job_path: str, only_preflight: bool = False) -> str:
    job = load_job(job_path)
    j = job["job"]
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    run_dir = os.path.join(job["_dir"], j["output_dir"], f"{stamp} {j['name']}")
    os.makedirs(run_dir, exist_ok=True)
    log = Log(os.path.join(run_dir, "run_log.txt"))
    log(f"Job      : {j['name']}  ({job['_file']})")
    log(f"App      : {j['app']}")
    log(f"Original : {j['case']}  (never modified)")
    work = os.path.join(run_dir, "working copy" + os.path.splitext(j["case"])[1])
    shutil.copy2(j["case"], work)
    shutil.copy2(job["_file"], os.path.join(run_dir, "job used.toml"))  # what exactly was run
    log(f"Copy     : {work}")
    log(f"Scenarios: {len(job['_scenarios'])}" + ("  + goal seek" if job.get("goal") else ""))

    case = _open(j["app"], work, j["visible"])
    rows = []
    try:
        # ---------------------------------------------------------------- preflight
        log("\nPreflight: reading every address once")
        bad, base = [], {}
        for kind in ("inputs", "outputs"):
            for name, spec in job[kind].items():
                paths = spec["path"] if isinstance(spec["path"], list) else [spec["path"]]
                for p in paths:
                    try:
                        v = case.get(p)
                        log(f"  ok  {kind[:-1]:6s} {name:22s} {p}  = {v}  [{case.unit(p)}]")
                    except Exception as e:
                        bad.append(f"{name}: {e}")
                if kind == "inputs" and not isinstance(spec["path"], list):
                    try:
                        base[name] = case.get(spec["path"])
                    except Exception:
                        pass
        if bad:
            log("\nPreflight FAILED, nothing was run:\n  - " + "\n  - ".join(bad))
            raise JobError("preflight failed:\n  - " + "\n  - ".join(bad))
        log("Preflight passed.")
        if only_preflight:
            return run_dir

        # ---------------------------------------------------------------- scenarios
        for i, sc in enumerate(job["_scenarios"], 1):
            rows.append(_run_one(case, job, sc, base, i, run_dir, log))

        # ---------------------------------------------------------------- goal seek
        if job.get("goal"):
            rows += _goal_seek(case, job, base, run_dir, log, start_index=len(rows) + 1)
    finally:
        try:
            case.close()
        except Exception:
            pass

    _write_outputs(job, rows, run_dir, log)
    n_fail = sum(1 for r in rows if r["status"] != "PASS")
    log(f"\nDone: {len(rows) - n_fail} PASS, {n_fail} FAIL.  Results in: {run_dir}")
    return run_dir


def _run_one(case, job, sc, base, index, run_dir, log, extra_set=None) -> dict:
    j = job["job"]
    want = dict(sc["set"])
    if extra_set:
        want.update(extra_set)
    log(f"\n[{index}] {sc['name']}")

    # a. set inputs (scenario value, else the base value)
    applied, notes = {}, []
    if hasattr(case, "hold"):
        case.hold()  # HYSYS: change all inputs first, then solve once
    for name, spec in job["inputs"].items():
        if name in want:
            raw = _to_raw(spec, want[name])
        elif name in base and base[name] is not None:
            raw = base[name]
        else:
            continue
        old, new = case.set(spec["path"], raw)
        applied[name] = (raw, new)
        if name in want:
            notes.append(f"{name} = {want[name]:g} {spec.get('unit', '')}".strip())
            log(f"    set {name}: {old} -> {new} [{case.unit(spec['path'])}]")

    # b. run
    status = case.run(timeout_s=j["timeout_s"])
    log(f"    run: {'converged' if status.ok else 'PROBLEM'} in {status.seconds:.0f} s"
        + ("" if status.ok else "  <- " + "; ".join(status.messages)))

    # c. results
    values = {}
    for name, spec in job["inputs"].items():
        try:
            values[name] = _read(case, spec)
        except Exception:
            values[name] = None
    for name, spec in job["outputs"].items():
        values[name] = _read(case, spec)
    for name, spec in job["derived"].items():
        values[name] = evaluate(spec["formula"], values)

    # d. checks
    results = [C.converged(status), C.inputs_applied(applied),
               C.results_present(values, list(job["outputs"]) + list(job["derived"]))]
    for ch in job["checks"]:
        results.append(C.formula_check(ch.get("name", ch["formula"]), ch["formula"], values))
    ref = job.get("reference", {})
    if sc["name"] in ref.get("values", {}):
        results.append(C.reference_check(values, ref["values"][sc["name"]], ref.get("tolerance_pct", 1.0)))
    for r in results:
        log(f"    {r}")
    ok = all(r.passed for r in results)

    # e. save
    saved = ""
    if j["save_cases"]:
        safe = "".join(ch if ch.isalnum() or ch in " -_.=" else "_" for ch in sc["name"])
        os.makedirs(os.path.join(run_dir, "cases"), exist_ok=True)
        saved = case.save_as(os.path.join(run_dir, "cases", f"{index:02d} {safe}{os.path.splitext(j['case'])[1]}"))

    # f. summary line
    keys = list(job["outputs"]) + list(job["derived"])
    brief = ", ".join(f"{k}={values[k]:.4g}" for k in keys[:6] if isinstance(values.get(k), (int, float)))
    log(f"    => {'PASS' if ok else 'FAIL'}  {brief}")
    return {"index": index, "scenario": sc["name"], "status": "PASS" if ok else "FAIL",
            "seconds": round(status.seconds, 1), "changed": "; ".join(notes), "values": values,
            "checks": results, "saved_case": saved}


def _goal_seek(case, job, base, run_dir, log, start_index) -> list[dict]:
    """Secant search: change one input until one result reaches its target.

    Two starting values are run first. Each new guess draws a straight line through the two most
    recent points and moves to where that line meets the target. Guesses are kept inside the input's
    min/max, and the search stops at max_iter, so it cannot run away."""
    g = job["goal"]
    inp, out, target = g["input"], g["output"], float(g["target"])
    tol, max_iter = float(g.get("tolerance", 0.05)), int(g.get("max_iter", 10))
    spec = job["inputs"][inp]
    lo, hi = spec.get("min", -1e30), spec.get("max", 1e30)
    log(f"\nGoal seek: change {inp} until {out} = {target:g} (within {tol:g})")
    rows, pts = [], []
    x0, x1 = g["start"]
    for k, x in enumerate([x0, x1] + [None] * max_iter):
        if x is None:
            (xa, ya), (xb, yb) = pts[-2], pts[-1]
            if ya is None or yb is None or ya == yb:
                log("    goal seek stopped: result empty or not changing")
                break
            x = xb + (target - yb) * (xb - xa) / (yb - ya)
            x = min(max(x, lo), hi)
        r = _run_one(case, job, {"name": f"goal step {k + 1}: {inp} = {x:.5g}", "set": {inp: x}},
                     base, start_index + k, run_dir, log)
        rows.append(r)
        y = r["values"].get(out)
        pts.append((x, y))
        if y is not None and abs(y - target) <= tol and r["status"] == "PASS":
            r["scenario"] = f"GOAL MET: {inp} = {x:.5g} gives {out} = {y:.4g}"
            log(f"    goal met: {inp} = {x:.6g} {spec.get('unit', '')} gives {out} = {y:.5g}")
            if not job["job"]["save_cases"] and g.get("save_result", True):  # always keep the answer
                os.makedirs(os.path.join(run_dir, "cases"), exist_ok=True)
                r["saved_case"] = case.save_as(os.path.join(run_dir, "cases",
                                               f"goal result{os.path.splitext(job['job']['case'])[1]}"))
            break
    else:
        log("    goal NOT met within max_iter")
    return rows


# ====================================================================== output files
def _units(job):
    u = {}
    for kind in ("inputs", "outputs", "derived"):
        for k, s in job[kind].items():
            u[k] = s.get("unit", "")
    return u


def _write_outputs(job, rows, run_dir, log):
    if not rows:
        return
    units = _units(job)
    names = list(job["inputs"]) + list(job["outputs"]) + list(job["derived"])
    head = ["#", "scenario", "status", "seconds", "changed"] + \
           [f"{n} [{units[n]}]" if units.get(n) else n for n in names] + ["failed checks", "saved case"]
    table = []
    for r in rows:
        failed = "; ".join(f"{c.name}: {c.detail}" for c in r["checks"] if not c.passed)
        table.append([r["index"], r["scenario"], r["status"], r["seconds"], r["changed"]] +
                     [r["values"].get(n) for n in names] + [failed, r["saved_case"]])

    with open(os.path.join(run_dir, "results.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(table)

    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        wb = Workbook()
        ws = wb.active
        ws.title = "results"
        ws.append(head)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F4E79")
        red, green = PatternFill("solid", fgColor="F8CBAD"), PatternFill("solid", fgColor="C6EFCE")
        for row in table:
            ws.append(row)
            ws.cell(ws.max_row, 3).fill = green if row[2] == "PASS" else red
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = min(45, max(10, max(len(str(c.value or "")) for c in col) + 2))
        ws.freeze_panes = "C2"
        wb.save(os.path.join(run_dir, "results.xlsx"))
    except ImportError:
        log("openpyxl not installed, results.xlsx skipped (results.csv has the same data)")

    def fmt(v):
        return f"{v:.4g}" if isinstance(v, float) else html.escape(str(v if v is not None else ""))

    n_fail = sum(r["status"] != "PASS" for r in rows)
    trs = "".join(
        "<tr class='{}'>".format("pass" if t[2] == "PASS" else "fail") + "".join(f"<td>{fmt(v)}</td>" for v in t) + "</tr>"
        for t in table)
    page = f"""<!doctype html><meta charset="utf-8"><title>{html.escape(job['job']['name'])}</title>
<style>body{{font-family:Segoe UI,Arial;margin:24px;color:#252423}} h1{{font-size:20px}}
.kpi{{display:inline-block;padding:10px 16px;margin-right:10px;border-radius:6px;background:#F3F2F1}}
.kpi b{{font-size:22px;display:block}} table{{border-collapse:collapse;font-size:12px;margin-top:16px}}
td,th{{border:1px solid #E1DFDD;padding:4px 8px;text-align:right}} th{{background:#1F4E79;color:#fff}}
td:nth-child(2),td:nth-child(5),td:nth-last-child(-n+2){{text-align:left}}
tr.fail td:nth-child(3){{background:#F8CBAD;font-weight:bold}} tr.pass td:nth-child(3){{background:#C6EFCE}}</style>
<h1>{html.escape(job['job']['name'])}</h1>
<p>App: {job['job']['app']} &middot; Case: {html.escape(job['job']['case'])} &middot; {dt.datetime.now():%Y-%m-%d %H:%M}</p>
<div class="kpi"><b>{len(rows)}</b>runs</div><div class="kpi"><b>{len(rows) - n_fail}</b>pass</div>
<div class="kpi"><b>{n_fail}</b>fail</div>
<table><tr>{''.join(f'<th>{html.escape(h)}</th>' for h in head)}</tr>{trs}</table>
<p>Full detail for every run, including each input change and each check, is in run_log.txt.</p>"""
    with open(os.path.join(run_dir, "summary.html"), "w", encoding="utf-8") as f:
        f.write(page)
