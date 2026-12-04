"""The runner: read a CCS job file, run every scenario, check it, and write the results.

What happens when you run a job, step by step
---------------------------------------------
1. Read the job file (TOML) and check it before any simulator opens: every plant value has a
   WHERE entry, scenario values are inside their min/max, the case file exists.
2. Copy the case into a new, time-stamped run folder. The original file is never changed.
3. Open the copy in Aspen Plus or HYSYS.
4. MODEL check: read the property package and components. If they differ from the file, stop.
5. PLANT basis: write every SET value into the case, and compare every CHECK value with the case.
   A CHECK value that differs stops the job, with a message saying where to fix it.
6. Read every result address once. A typo stops the job here, in seconds.
7. For each scenario:
     a. write every SET value again: the scenario's number if it names one, otherwise the plant
        value. Scenarios therefore never inherit leftovers from the scenario before them,
     b. run the simulator with a time limit. If Aspen Plus reports a problem, run once more from a
        clean start (Reinit),
     c. HOLD: if the job file holds a result at a target (like a design spec in Aspen Plus, e.g.
        solvent at 30 wt% MEA), adjust the named plant value and run again until the target is met,
     d. read the results, convert units, work out the formulas,
     e. run all checks, and compare with published benchmarks (a NOTE, never a FAIL),
     f. write one block to the log and one row to the results table.
8. Optionally search for the plant value that hits a target (goal seek), e.g. the reboiler duty
   that gives 90 % capture. A goal may change other plant values first ("with"), e.g. a higher
   stripper pressure.
9. Write results.csv, results.xlsx and summary.html (each with the model and plant basis on top),
   and close the simulator.
"""

from __future__ import annotations

import csv
import datetime as dt
import html
import os
import re
import shutil
import tomllib

from . import checks as C
from .expressions import evaluate

APPS = {"aspenplus": "simauto.aspen_plus:AspenPlusCase", "hysys": "simauto.hysys:HysysCase"}


class JobError(ValueError):
    """A mistake in the job file or a case that does not match it, reported before any run."""


# ====================================================================== job file
def load_job(path: str) -> dict:
    path = os.path.abspath(path)
    with open(path, "rb") as f:
        job = tomllib.load(f)
    job["_dir"], job["_file"] = os.path.dirname(path), path
    problems = []

    j = job.setdefault("job", {})
    app = str(j.get("app", "")).lower().replace(" ", "")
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

    job.setdefault("model", {})
    plant, where = job.setdefault("plant", {}), job.setdefault("where", {})
    for name in plant:
        if name not in where:
            problems.append(f"plant value {name!r} has no [where.{name}] entry in section 5")
    for name, spec in where.items():
        if name not in plant:
            problems.append(f"[where.{name}] has no line in [plant]")
        if "path" not in spec:
            problems.append(f"[where.{name}] has no path")
        spec.setdefault("how", "set")
        if spec["how"] not in ("set", "check"):
            problems.append(f"[where.{name}] how must be \"set\" or \"check\", not {spec['how']!r}")

    results = job.setdefault("results", {})
    for name, spec in results.items():
        if ("path" in spec) == ("formula" in spec):
            problems.append(f"[results.{name}] needs either a path or a formula (not both)")
    job.setdefault("checks", [])
    job.setdefault("benchmark", [])
    job.setdefault("hold", [])
    g = job.get("goal")
    job["goal"] = [g] if isinstance(g, dict) else list(g or [])

    job["_scenarios"] = _scenarios(job)
    problems += _check_values(job)
    if problems:
        raise JobError("The job file has problems, nothing was run:\n  - " + "\n  - ".join(problems))
    return job


def _scenarios(job) -> list[dict]:
    """Build the scenario list from [[scenario]] tables and/or one [sweep] table."""
    out = []
    for s in job.get("scenario", []):
        out.append({"name": str(s.get("name", f"scenario {len(out) + 1}")), "set": dict(s.get("set", {}))})
    sw = job.get("sweep")
    if sw:
        name = sw.get("value", "")
        for v in sw.get("values", []):
            out.append({"name": f"{name} = {v:g}", "set": {name: v}})
    if not out and not job["goal"]:
        out.append({"name": "base case", "set": {}})
    return out


def _check_values(job) -> list[str]:
    """Catch typing mistakes: unknown names, values outside min/max, scenarios that try to change
    a value the tool can only check."""
    problems, where = [], job["where"]
    asked = [(f"scenario {s['name']!r}", k, v) for s in job["_scenarios"] for k, v in s["set"].items()]
    asked += [("[plant]", k, v) for k, v in job["plant"].items() if k in where and where[k]["how"] == "set"]
    for who, name, v in asked:
        spec = where.get(name)
        if spec is None:
            problems.append(f"{who}: {name!r} is not a plant value (section 2)")
            continue
        if who != "[plant]" and spec["how"] == "check":
            problems.append(f"{who}: {name!r} is checked, not set, in this program; change it in the case")
            continue
        lo, hi = spec.get("min"), spec.get("max")
        if isinstance(v, (int, float)) and ((lo is not None and v < lo) or (hi is not None and v > hi)):
            problems.append(f"{who}: {name} = {v} is outside the allowed range [{lo}, {hi}]")
    for kind, items in (("goal", job["goal"]), ("hold", job["hold"])):
        for g in items:
            if g.get("change") not in where or where[g.get("change")]["how"] != "set":
                problems.append(f"[{kind}] change = {g.get('change')!r} must be a SET plant value")
            if g.get("until") not in job["results"]:
                problems.append(f"[{kind}] until = {g.get('until')!r} is not a result in section 4")
    for g in job["goal"]:
        for name, v in g.get("with", {}).items():
            spec = where.get(name)
            if spec is None or spec["how"] != "set":
                problems.append(f"[goal] with: {name!r} must be a SET plant value")
            elif isinstance(v, (int, float)) and not (spec.get("min", -1e30) <= v <= spec.get("max", 1e30)):
                problems.append(f"[goal] with: {name} = {v} is outside the allowed range")
    return problems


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


# One rule for units, used everywhere:
#
#     value in the job file  =  value in the simulator x scale
#
# Reading applies the rule forwards, writing applies it backwards. Example: HYSYS keeps the duty
# spec in kW and the job file uses MW, so scale = 0.001. Writing 160 MW sends 160 / 0.001 = 160000 kW.
# Text values (such as an Aspen Plus option "TEMP") are written as they are.

def _scale(spec) -> float:
    """``scale`` may be a number or a short formula string such as "1/3.6e6" (kJ/hr -> MW)."""
    s = spec.get("scale", 1.0)
    return float(evaluate(s, {})) if isinstance(s, str) else float(s)


def _paths(spec) -> list:
    return spec["path"] if isinstance(spec["path"], list) else [spec["path"]]


def _read_result(case, spec):
    """Read a result in job-file units. A list of paths is added up (total CO2 = CO2 + its ions)."""
    raw = []
    for p in _paths(spec):
        try:
            raw.append(case.get(p))
        except KeyError:  # after a failed run Aspen Plus may drop result nodes: report empty, not crash
            raw.append(None)
    if all(r is None for r in raw):
        return None
    return sum(float(r) for r in raw if r is not None) * _scale(spec)


def _read_plant(case, spec):
    """Read a plant value in job-file units. A list of paths holds the same value: read the first.
    HYSYS column specifications are read as their goal, the value that was asked for."""
    raw = getattr(case, "get_input", case.get)(_paths(spec)[0])
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw) * _scale(spec)
    return raw


def _to_raw(spec, value):
    return value / _scale(spec) if isinstance(value, (int, float)) else value


def _same(want, got, rel=1e-6) -> bool:
    if isinstance(want, str) or isinstance(got, str) or got is None:
        return (want or None) == (got or None)  # "" and None both mean "empty"
    return abs(got - want) <= rel * max(1.0, abs(want))


def _unit_problem(case, name, spec) -> str:
    """The job file can state the unit the case must use (case_unit). Aspen Plus stores values in the
    unit set of the file, so a case saved with another unit set would silently shift every number.
    Checked once, before any run. Returns "" when fine."""
    want = spec.get("case_unit")
    if want is None:
        return ""
    got = case.unit(_paths(spec)[0])
    if str(got).strip().lower() == str(want).strip().lower():
        return ""
    return f"{name}: the case stores this value in {got!r}, the job file assumes {want!r}. Fix the scale or the unit set"


def _fmt(v) -> str:
    if v is None:
        return "(empty)"
    if isinstance(v, str):
        return f'"{v}"'
    return f"{v:.6g}"


def _unit(job, name) -> str:
    if name in job["plant"]:
        return job["plant_units"].get(name, "")
    return job["results"].get(name, {}).get("unit", "")


def _plant_units(job_file) -> dict:
    """Units of plant values come from the comment after each line in [plant] (e.g. '# t/h')."""
    units, inside = {}, False
    with open(job_file, encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if s.startswith("["):
                inside = s == "[plant]"
                continue
            if inside and "=" in s and not s.startswith("#"):
                name, rest = (x.strip() for x in s.split("=", 1))
                unit = ""
                if "#" in rest and not rest.startswith(('"', "'")):  # text values have no unit
                    unit = re.split(r",|  |\. ", rest.split("#", 1)[1].strip())[0].strip()
                units[name] = unit
    return units


# ====================================================================== main entry
def run_job(job_path: str, only_preflight: bool = False) -> str:
    job = load_job(job_path)
    job["plant_units"] = _plant_units(job["_file"])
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
    shutil.copy2(job["_file"], os.path.join(run_dir, "job used.toml"))  # exactly what was run
    log(f"Copy     : {work}")
    log(f"Scenarios: {len(job['_scenarios'])}" + (f"  + {len(job['goal'])} goal search(es)" if job["goal"] else ""))

    case = _open(j["app"], work, j["visible"])
    rows, basis = [], {}
    try:
        basis = _apply_basis(case, job, log)
        _preflight_results(case, job, log)
        if only_preflight:
            log("\nCheck passed: the model matches, the plant basis is applied, every address works.")
            return run_dir
        for i, sc in enumerate(job["_scenarios"], 1):
            rows.append(_run_one(case, job, sc, i, run_dir, log))
        for g in job["goal"]:
            rows += _goal_seek(case, job, g, run_dir, log, start_index=len(rows) + 1)
    finally:
        try:
            case.close()
        except Exception:
            pass

    _write_outputs(job, basis, rows, run_dir, log)
    n_fail = sum(1 for r in rows if r["status"] != "PASS")
    log(f"\nDone: {len(rows) - n_fail} PASS, {n_fail} FAIL.  Results in: {run_dir}")
    return run_dir


def _apply_basis(case, job, log) -> dict:
    """Sections 1 and 2: check the model, then set or check every plant value.
    Returns the basis as found and applied, for the report."""
    # ---------------------------------------------------------------- 1. model
    log("\n1. MODEL")
    m, want, problems = case.model(), job["model"], []
    pkg = want.get("property_package")
    if pkg is not None:
        ok = str(m["property_package"]).strip().lower() == str(pkg).strip().lower()
        log(f"  {'ok ' if ok else 'BAD'} property package  {m['property_package']}" + ("" if ok else f"   (file expects {pkg})"))
        if not ok:
            problems.append(f"property package is {m['property_package']!r}, the job file expects {pkg!r}")
    missing = [c for c in want.get("components", []) if c not in m["components"]]
    log(f"  {'ok ' if not missing else 'BAD'} components        {', '.join(m['components'])}")
    if missing:
        problems.append(f"components missing from the case: {', '.join(missing)}")
    if problems:
        raise JobError("The case does not use the model in the job file, nothing was run:\n  - " + "\n  - ".join(problems))

    # ---------------------------------------------------------------- 2. plant
    log("\n2. PLANT  (set = written into the case, check = compared with the case)")
    basis = {"program": case.version() if hasattr(case, "version") else case.app_name,
             "property package": m["property_package"], "components": ", ".join(m["components"])}
    log(f"  program            {basis['program']}")
    if hasattr(case, "hold"):
        case.hold()  # HYSYS: change everything first, then solve once
    bad = []
    for name, value in job["plant"].items():
        spec, unit = job["where"][name], job["plant_units"].get(name, "")
        try:
            if spec["how"] == "set":
                before = _read_plant(case, spec)
                for p in _paths(spec):
                    case.set(p, _to_raw(spec, value))
                after = _read_plant(case, spec)
                note = "" if _same(value, before, 1e-4) else f"   (case had {_fmt(before)})"
                if not _same(value, after, 1e-4):
                    bad.append(f"{name}: asked {_fmt(value)}, the case holds {_fmt(after)}")
                log(f"  set    {name:24s} {_fmt(value):>10} {unit}{note}")
                basis[name] = f"{_fmt(value)} {unit}  (set)"
            else:
                got = _read_plant(case, spec)
                tol = float(spec.get("tol_pct", 1.0))
                ok = got is not None and abs(got - value) <= tol / 100 * max(abs(value), 1e-12)
                log(f"  {'check' if ok else 'BAD  '}  {name:24s} {_fmt(value):>10} {unit}   case has {_fmt(got)}")
                if not ok:
                    bad.append(f"{name}: the job file says {_fmt(value)} {unit}, the case has {_fmt(got)}. "
                               f"Fix in the case: {spec.get('fix', spec['path'])}, or change the number in [plant]")
                basis[name] = f"{_fmt(value)} {unit}  (checked: {_fmt(got)})"
        except KeyError as e:
            bad.append(f"{name}: {e}")
            continue
        u = _unit_problem(case, name, spec)
        if u:
            bad.append(u)
    if bad:
        log("\nPlant basis FAILED, nothing was run:\n  - " + "\n  - ".join(bad))
        raise JobError("the case does not match the plant in the job file:\n  - " + "\n  - ".join(bad))
    return basis


def _preflight_results(case, job, log):
    log("\n4. RESULTS  (reading every address once, and checking its unit where the file states one)")
    bad = []
    for name, spec in job["results"].items():
        if "path" not in spec:
            continue
        for p in _paths(spec):
            try:
                v = case.get(p)
                log(f"  ok  {name:22s} {p}  = {v}  [{case.unit(p)}]")
            except Exception as e:
                bad.append(f"{name}: {e}")
        u = _unit_problem(case, name, spec)
        if u:
            bad.append(u)
    if bad:
        log("\nResult addresses FAILED, nothing was run:\n  - " + "\n  - ".join(bad))
        raise JobError("result addresses failed:\n  - " + "\n  - ".join(bad))


def _apply_and_run(case, job, want, log):
    """Write every SET value (the scenario's number if it names one, otherwise the plant value), run,
    and return (status, applied). A failed Aspen Plus run is tried once more from a clean start."""
    j = job["job"]
    applied = {}
    if hasattr(case, "hold"):
        case.hold()  # HYSYS: change everything first, then solve once
    for name, spec in job["where"].items():
        if spec["how"] != "set":
            continue
        value = want.get(name, job["plant"][name])
        old = _read_plant(case, spec)
        for p in _paths(spec):
            case.set(p, _to_raw(spec, value))
        applied[name] = (value, _read_plant(case, spec))
        if name in want and not _same(old, applied[name][1], 1e-9):
            log(f"    set {name}: {_fmt(old)} -> {_fmt(applied[name][1])} {job['plant_units'].get(name, '')}")
    status = case.run(timeout_s=j["timeout_s"])
    log(f"    run: {'converged' if status.ok else 'PROBLEM'} in {status.seconds:.0f} s"
        + ("" if status.ok else "  <- " + "; ".join(status.messages)))
    for w in status.warnings:
        log(f"         warning: {w}")
    if not status.ok and not status.timed_out and getattr(case, "can_reinit", False):
        # Common practice: a run that ends with errors is often stuck on a bad starting point
        # (a tear stream or column profile from the case before). Clear the old results and try once more.
        status = case.run(timeout_s=j["timeout_s"], reinit=True)
        log(f"    run again from a clean start (Reinit): {'converged' if status.ok else 'PROBLEM'} in {status.seconds:.0f} s"
            + ("" if status.ok else "  <- " + "; ".join(status.messages)))
    return status, applied


def _read_values(case, job) -> dict:
    """Plant values (as the case holds them), then results, then formulas in file order."""
    values = {}
    for name, spec in job["where"].items():
        try:
            values[name] = _read_plant(case, spec)
        except Exception:
            values[name] = None
    for name, spec in job["results"].items():
        values[name] = _read_result(case, spec) if "path" in spec else evaluate(spec["formula"], values)
    return values


def _hold(case, job, h, want, values, status, applied, log):
    """Hold one result at a target by changing one plant value, like a design spec in Aspen Plus.
    Secant steps from the current point. The slope found is kept for the next run, so later holds
    usually need one extra run. Returns the final (values, status, applied, x, held)."""
    name, out, target = h["change"], h["until"], float(h["equals"])
    tol, max_runs = float(h.get("tolerance", 0.1)), int(h.get("max_runs", 5))
    spec = job["where"][name]
    lo, hi = spec.get("min", -1e30), spec.get("max", 1e30)
    x, y = want.get(name, job["plant"][name]), values.get(out)
    pts = [(x, y)]
    for _ in range(max_runs):
        if y is None or abs(y - target) <= tol:
            break
        if len(pts) == 1:
            # First step: use the slope learned in the run before, if any; otherwise go half way
            # to the proportional guess (a full proportional step overshot by 2x in the MEA case).
            slope = h.get("_slope")
            x_new = x + (target - y) / slope if slope else (x + 0.5 * (x * target / y - x) if y else x)
        else:
            (xa, ya), (xb, yb) = pts[-2], pts[-1]
            if ya == yb:
                break
            h["_slope"] = (yb - ya) / (xb - xa)
            x_new = xb + (target - yb) / h["_slope"]
        x = min(max(x_new, lo), hi)
        want[name] = x
        log(f"    hold {out} at {target:g}: {out} = {y:.4g}, so {name} -> {x:.5g}")
        status, applied = _apply_and_run(case, job, want, log)
        values = _read_values(case, job)
        y = values.get(out)
        pts.append((x, y))
    held = y is not None and abs(y - target) <= tol
    if len(pts) > 1 or not held:
        log(f"    hold {'met' if held else 'NOT met'}: {name} = {x:.5g} gives {out} = {_fmt(y)}")
    return values, status, applied, x, held


def _run_one(case, job, sc, index, run_dir, log) -> dict:
    j = job["job"]
    want = dict(sc["set"])
    log(f"\n[{index}] {sc['name']}")
    notes = [f"{k} = {_fmt(v)} {job['plant_units'].get(k, '')}".strip() for k, v in want.items()]

    # a-b. write every SET value and run
    status, applied = _apply_and_run(case, job, want, log)
    values = _read_values(case, job)

    # c. holds (design specs done from Python)
    hold_results = []
    for h in job["hold"]:
        values, status, applied, x, held = _hold(case, job, h, want, values, status, applied, log)
        u = job["plant_units"].get(h["change"], "")
        notes.append(f"{h['change']} held at {x:.5g} {u}".strip())
        hold_results.append(C.CheckResult(f"held {h['until']} at {h['equals']:g}", held,
                                          "" if held else f"{h['until']} = {_fmt(values.get(h['until']))}"))

    # d. checks
    results = [C.converged(status), C.plant_applied(applied), C.results_present(values, list(job["results"]))]
    results += hold_results
    for ch in job["checks"]:
        results.append(C.formula_check(ch.get("name", ch["formula"]), ch["formula"], values))
    ref = job.get("reference", {})
    if sc["name"] in ref.get("values", {}):
        results.append(C.reference_check(values, ref["values"][sc["name"]], ref.get("tolerance_pct", 1.0)))
    benches = [C.benchmark_check(b, values) for b in job["benchmark"]]
    for r in results + benches:
        log(f"    {r}")
    ok = all(r.passed for r in results)

    saved = ""
    if j["save_cases"] or not ok:  # a failed run is always kept, so it can be opened and inspected
        safe = "".join(ch if ch.isalnum() or ch in " -_.=" else "_" for ch in sc["name"])
        os.makedirs(os.path.join(run_dir, "cases"), exist_ok=True)
        try:
            saved = case.save_as(os.path.join(run_dir, "cases", f"{index:02d} {'FAILED ' if not ok else ''}{safe}"
                                                                f"{os.path.splitext(j['case'])[1]}"))
        except Exception as e:
            log(f"    could not save the case: {e}")

    brief = ", ".join(f"{k}={values[k]:.4g}" for k in ("capture", "qr", "specific_duty", "lean_loading", "mea_strength")
                      if isinstance(values.get(k), (int, float)))
    log(f"    => {'PASS' if ok else 'FAIL'}  {brief}")
    return {"index": index, "scenario": sc["name"], "status": "PASS" if ok else "FAIL",
            "seconds": round(status.seconds, 1), "changed": "; ".join(notes), "values": values,
            "checks": results, "notes": [b for b in benches if not b.passed], "saved_case": saved}


def _goal_seek(case, job, g, run_dir, log, start_index) -> list[dict]:
    """Secant search: change one plant value until one result reaches its target.

    Two first guesses are run. Each new guess draws a straight line through the last two points
    and moves to where that line meets the target. Guesses stay inside min/max, and the search
    stops after max_runs, so it cannot run away. ``with`` sets other plant values for the whole
    search, e.g. { stripper_pressure = 180 }."""
    inp, out, target = g["change"], g["until"], float(g["equals"])
    tol, max_runs = float(g.get("tolerance", 0.05)), int(g.get("max_runs", 8))
    extra = dict(g.get("with", {}))
    spec = job["where"][inp]
    lo, hi = spec.get("min", -1e30), spec.get("max", 1e30)
    u = job["plant_units"].get(inp, "")
    label = g.get("name") or ", ".join(f"{k} = {_fmt(v)}" for k, v in extra.items())
    log(f"\nGoal{': ' + label if label else ''}: change {inp} until {out} = {target:g} (within {tol:g})")
    rows, pts = [], []
    x0, x1 = g["start"]
    tag = f" ({label})" if label else ""

    for k, x in enumerate([x0, x1] + [None] * max(0, max_runs - 2)):
        if x is None:
            (xa, ya), (xb, yb) = pts[-2], pts[-1]
            if ya is None or yb is None or ya == yb:
                log("    goal stopped: the result is empty or not changing")
                break
            x = min(max(xb + (target - yb) * (xb - xa) / (yb - ya), lo), hi)
            # Once two runs lie on either side of the target, the answer is between them. A secant
            # step that lands outside that bracket (it can when the curve flattens) is replaced
            # by the midpoint, so the search cannot jump into a region where the model fails.
            below = [p for p in pts if p[1] is not None and p[1] < target]
            above = [p for p in pts if p[1] is not None and p[1] > target]
            if below and above:
                xl = min(below, key=lambda p: target - p[1])[0]
                xh = min(above, key=lambda p: p[1] - target)[0]
                if not min(xl, xh) < x < max(xl, xh):
                    x = (xl + xh) / 2
                    log(f"    secant step left the bracket [{min(xl, xh):.5g}, {max(xl, xh):.5g}], using the midpoint")
        r = _run_one(case, job, {"name": f"goal step {k + 1}{tag}: {inp} = {x:.5g}", "set": {**extra, inp: x}},
                     start_index + k, run_dir, log)
        rows.append(r)
        y = r["values"].get(out)
        pts.append((x, y))
        if y is not None and abs(y - target) <= tol and r["status"] == "PASS":
            r["scenario"] = f"GOAL MET{tag}: {inp} = {x:.5g} {u} gives {out} = {y:.4g}"
            log(f"    goal met: {inp} = {x:.6g} {u} gives {out} = {y:.5g}")
            if not job["job"]["save_cases"]:  # always keep the case that answers the question
                os.makedirs(os.path.join(run_dir, "cases"), exist_ok=True)
                safe = "".join(ch if ch.isalnum() or ch in " -_.=" else "_" for ch in label)
                r["saved_case"] = case.save_as(os.path.join(
                    run_dir, "cases", f"goal result{' ' + safe if safe else ''}{os.path.splitext(job['job']['case'])[1]}"))
            break
    else:
        log(f"    goal NOT met within {max_runs} runs")
    return rows


# ====================================================================== output files
def _write_outputs(job, basis, rows, run_dir, log):
    if not rows:
        return
    set_names = [n for n, s in job["where"].items() if s["how"] == "set"]
    names = set_names + list(job["results"])
    head = ["#", "scenario", "status", "seconds", "changed"] + \
           [f"{n} [{_unit(job, n)}]" if _unit(job, n) else n for n in names] + ["failed checks", "benchmark notes", "saved case"]
    table = []
    for r in rows:
        failed = "; ".join(f"{c.name}: {c.detail}" for c in r["checks"] if not c.passed)
        table.append([r["index"], r["scenario"], r["status"], r["seconds"], r["changed"]] +
                     [r["values"].get(n) for n in names] +
                     [failed, "; ".join(f"{c.name}: {c.detail}" for c in r.get("notes", [])), r["saved_case"]])

    with open(os.path.join(run_dir, "results.csv"), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        for k, v in basis.items():
            w.writerow([f"# {k}", v])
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
        wb2 = wb.create_sheet("model and plant", 0)
        wb2.append(["item", "value"])
        for c in wb2[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F4E79")
        for k, v in basis.items():
            wb2.append([k, v])
        wb2.column_dimensions["A"].width, wb2.column_dimensions["B"].width = 28, 60
        wb.save(os.path.join(run_dir, "results.xlsx"))
    except ImportError:
        log("openpyxl not installed, results.xlsx skipped (results.csv has the same data)")

    def fmt(v):
        return f"{v:.4g}" if isinstance(v, float) else html.escape(str(v if v is not None else ""))

    n_fail = sum(r["status"] != "PASS" for r in rows)
    trs = "".join(
        "<tr class='{}'>".format("pass" if t[2] == "PASS" else "fail") + "".join(f"<td>{fmt(v)}</td>" for v in t) + "</tr>"
        for t in table)
    basis_rows = "".join(f"<tr><td>{html.escape(k)}</td><td>{html.escape(str(v))}</td></tr>" for k, v in basis.items())
    page = f"""<!doctype html><meta charset="utf-8"><title>{html.escape(job['job']['name'])}</title>
<style>body{{font-family:Segoe UI,Arial;margin:24px;color:#252423}} h1{{font-size:20px}} h2{{font-size:15px;margin-top:22px}}
.kpi{{display:inline-block;padding:10px 16px;margin-right:10px;border-radius:6px;background:#F3F2F1}}
.kpi b{{font-size:22px;display:block}} table{{border-collapse:collapse;font-size:12px;margin-top:8px}}
td,th{{border:1px solid #E1DFDD;padding:4px 8px;text-align:right}} th{{background:#1F4E79;color:#fff}}
table.basis td{{text-align:left}}
td:nth-child(2),td:nth-child(5),td:nth-last-child(-n+3){{text-align:left}}
tr.fail td:nth-child(3){{background:#F8CBAD;font-weight:bold}} tr.pass td:nth-child(3){{background:#C6EFCE}}</style>
<h1>{html.escape(job['job']['name'])}</h1>
<p>App: {job['job']['app']} &middot; Case: {html.escape(job['job']['case'])} &middot; {dt.datetime.now():%Y-%m-%d %H:%M}</p>
<div class="kpi"><b>{len(rows)}</b>runs</div><div class="kpi"><b>{len(rows) - n_fail}</b>pass</div>
<div class="kpi"><b>{n_fail}</b>fail</div>
<h2>Results</h2>
<table><tr>{''.join(f'<th>{html.escape(h)}</th>' for h in head)}</tr>{trs}</table>
<h2>Model and plant basis used for every run</h2>
<table class="basis">{basis_rows}</table>
<p>Full detail for every run, including each change and each check, is in run_log.txt.</p>"""
    with open(os.path.join(run_dir, "summary.html"), "w", encoding="utf-8") as f:
        f.write(page)
