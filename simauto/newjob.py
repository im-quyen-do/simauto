"""Write a ready-to-edit job file for ANY Aspen Plus or HYSYS case.

    python -m simauto new hysys     "C:\\cases\\my plant.hsc"  my_job.toml
    python -m simauto new aspenplus "C:\\cases\\my plant.bkp"  my_job.toml

The tool opens the case, looks at what is in it, and writes a job file with

  * every value you are allowed to change, written as a commented line (# at the start).
    Remove the # in front of the ones you want to vary. Nothing is changed until you do.
  * a set of results that are read after every run (duties, temperatures, flows).
  * a "base case" scenario, so `run` works at once and reproduces the case as it is.
  * every place where you type a number marked with  <-- YOUR NUMBER

Units are left exactly as the simulator stores them (scale = 1) and written next to each line, so the
file is correct before you touch it. Change `unit` and `scale` only if you want different units.
"""

from __future__ import annotations

import os

from .runner import _open

# ---------------------------------------------------------------- Aspen Plus: what to look for
# Input keywords that engineers usually vary, per block type. Only those that hold a value in the
# case are written to the job file.
AP_BLOCK_INPUTS = {
    "Heater": ["TEMP", "PRES", "DUTY", "VFRAC", "DELT"],
    "Flash2": ["TEMP", "PRES", "DUTY", "VFRAC"],
    "Flash3": ["TEMP", "PRES", "DUTY", "VFRAC"],
    "RStoic": ["TEMP", "PRES", "DUTY"],
    "RYield": ["TEMP", "PRES", "DUTY"],
    "REquil": ["TEMP", "PRES", "DUTY"],
    "RGibbs": ["TEMP", "PRES", "DUTY"],
    "RCSTR": ["TEMP", "PRES", "DUTY", "VOL", "RES_TIME"],
    "RPlug": ["LENGTH", "DIAM", "PRES", "TEMP", "NTUBE"],
    "Pump": ["PRES", "DELP", "EFF", "POWER"],
    "Compr": ["PRES", "DELP", "PRATIO", "SEFF", "PEFF"],
    "MCompr": ["PRES", "NSTAGE"],
    "Valve": ["P_OUT", "P_DROP"],
    "RadFrac": ["NSTAGE", "BASIS_RR", "BASIS_D", "BASIS_B", "QN", "Q1", "BASIS_BR", "D:F", "B:F"],
    "DSTWU": ["RR", "NSTAGE", "PTOP", "PBOT"],
    "HeatX": ["VALUE", "MIN_TAPP"],
    "Sep": [], "Sep2": [], "Mixer": ["PRES"], "FSplit": ["FRAC"],
}
AP_BLOCK_OUTPUTS = {
    "Heater": ["QCALC", "B_TEMP"], "Flash2": ["QCALC", "B_TEMP", "B_PRES"], "Flash3": ["QCALC", "B_TEMP"],
    "RStoic": ["QCALC", "B_TEMP"], "RYield": ["QCALC"], "REquil": ["QCALC"], "RGibbs": ["QCALC"],
    "RCSTR": ["QCALC", "B_TEMP"], "RPlug": ["QCALC"], "Pump": ["WNET", "ELEC_POWER"],
    "Compr": ["WNET", "B_TEMP"], "MCompr": ["QCALC", "WNET"], "Valve": ["P_OUT2"],
    "RadFrac": ["COND_DUTY", "REB_DUTY", "TOP_TEMP", "BOTTOM_TEMP"], "DSTWU": ["ACT_STAGES", "ACT_REFLUX"],
    "HeatX": ["HX_DUTY"],
}
AP_STREAM_INPUTS = ["TEMP", "PRES", "TOTFLOW"]
AP_STREAM_OUTPUTS = [("TEMP_OUT", "temperature"), ("PRES_OUT", "pressure"), ("MASSFLMX", "mass flow")]

# ---------------------------------------------------------------- HYSYS: what to look for
# property -> unit to ask HYSYS for ("" = no unit, e.g. an efficiency in %)
HY_OP_PROPS = {"Duty": "kW", "PressureDrop": "kPa", "DeltaP": "kPa", "Energy": "kW", "AdiabaticEfficiency": "",
               "PolytropicEfficiency": "", "ProductPressure": "kPa", "ProductTemperature": "C", "Volume": "m3",
               "Length": "m", "Diameter": "m"}
HY_STREAM_PROPS = [("Temperature", "C"), ("Pressure", "kPa"), ("MassFlow", "kg/h"), ("MolarFlow", "kgmole/h")]

HEADER = '''# =====================================================================================
# simauto job file, written by:  python -m simauto new {app} "{case_name}"
#
# HOW TO USE THIS FILE (no programming needed)
#   1. Inputs (what may change): lines start with "#". Remove the "#" in front of an
#      [inputs.xxx] block AND its lines to let scenarios change that value.
#   2. Scenarios (what to run): type your numbers where you see  <-- YOUR NUMBER
#   3. Checks (what a good result looks like): edit the limits, or add your own rules.
#   4. Test the file in seconds:   python -m simauto check  "{job_name}"
#      Then run it:                python -m simauto run    "{job_name}"
#
# UNITS: every value is in the unit the simulator uses, written next to it, so the file
# is correct as it is. Rule if you change units:
#        value in this file = value in the simulator x scale
# =====================================================================================

[job]
name       = "{title}"
app        = "{app}"
case       = "{case_path}"       # your case file; the tool works on a copy, never on this file
output_dir = "runs"              # results go to runs\\<date time> <name>\\
timeout_s  = 900                 # stop a single run that takes longer (seconds)
visible    = true                # show the simulator while it works
save_cases = false               # true = keep a solved case file for every scenario
'''


def _toml_key(name: str) -> str:
    out = "".join(c.lower() if c.isalnum() else "_" for c in name).strip("_")
    while "__" in out:
        out = out.replace("__", "_")
    if not out:
        return "x"
    return "s" + out if out[0].isdigit() else out   # formula names cannot start with a digit


def _lit(path: str) -> str:
    """TOML literal string: backslashes kept as they are. Falls back to a basic string if needed."""
    return f"'{path}'" if "'" not in path else '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _num(v):
    try:
        return f"{float(v):.6g}"
    except Exception:
        return str(v)


def _ap_sections(case):
    doc = case.doc
    N = doc.Tree.FindNode
    inputs, outputs = [], []
    for b in N(r"\Data\Blocks").Elements:
        try:
            btype = b.AttributeValue(6)
        except Exception:
            btype = "?"
        for kw in AP_BLOCK_INPUTS.get(btype, []):
            n = N(rf"\Data\Blocks\{b.Name}\Input\{kw}")
            if n is not None and isinstance(n.Value, (int, float)):
                inputs.append((f"{b.Name}_{kw}", rf"\Data\Blocks\{b.Name}\Input\{kw}", n.Value, n.UnitString or "",
                               f"{btype} block {b.Name}"))
        for kw in AP_BLOCK_OUTPUTS.get(btype, []):
            n = N(rf"\Data\Blocks\{b.Name}\Output\{kw}")
            if n is not None and isinstance(n.Value, (int, float)):
                outputs.append((f"{b.Name}_{kw}", rf"\Data\Blocks\{b.Name}\Output\{kw}", n.Value, n.UnitString or "",
                                f"{btype} block {b.Name}"))
    for s in N(r"\Data\Streams").Elements:
        for kw in AP_STREAM_INPUTS:  # only feed streams have these inputs filled in
            n = N(rf"\Data\Streams\{s.Name}\Input\{kw}\MIXED")
            if n is not None and isinstance(n.Value, (int, float)):
                inputs.append((f"{s.Name}_{kw}", rf"\Data\Streams\{s.Name}\Input\{kw}\MIXED", n.Value,
                               n.UnitString or "", f"feed stream {s.Name}"))
        for kw, label in AP_STREAM_OUTPUTS:
            n = N(rf"\Data\Streams\{s.Name}\Output\{kw}\MIXED")
            if n is not None and isinstance(n.Value, (int, float)):
                outputs.append((f"{s.Name}_{kw}", rf"\Data\Streams\{s.Name}\Output\{kw}\MIXED", n.Value,
                                n.UnitString or "", f"stream {s.Name} {label}"))
    return inputs, outputs


def _hy_sections(case):
    fs = case.fs
    inputs, outputs = [], []
    for s in fs.MaterialStreams:
        for prop, unit in HY_STREAM_PROPS:
            try:
                var = getattr(s, prop)
                val = var.GetValue(unit)
                if val is None or val <= -32766:
                    continue
                addr = f"stream:{s.name}.{prop}[{unit}]"
                item = (f"{s.name}_{prop}", addr, val, unit, f"stream {s.name}")
                (inputs if var.CanModify else outputs).append(item)
            except Exception:
                pass
    for e in fs.EnergyStreams:
        try:
            v = e.HeatFlow.GetValue("kW")
            item = (f"{e.name}_duty", f"energy:{e.name}[kW]", v, "kW", f"energy stream {e.name}")
            (inputs if e.HeatFlow.CanModify else outputs).append(item)
        except Exception:
            pass
    for op in fs.Operations:
        try:
            cf = op.ColumnFlowsheet
            for sp in cf.Specifications:
                inputs.append((f"{op.name}_{sp.name}", f"spec:{op.name}/{sp.name}", sp.GoalValue,
                               "HYSYS SI", f"column {op.name} spec ({'active' if sp.IsActive else 'inactive'})"))
            outputs.append((f"{op.name}_converged", f"column:{op.name}.converged", 1, "", f"column {op.name}"))
            continue
        except Exception:
            pass
        for prop, unit in HY_OP_PROPS.items():
            try:
                var = getattr(op, prop)
                if not hasattr(var, "GetValue"):
                    continue
                v = var.GetValue(unit) if unit else var.Value
                if v is None or v <= -32766:
                    continue
                addr = f"op:{op.name}.{prop}" + (f"[{unit}]" if unit else "")
                item = (f"{op.name}_{prop}", addr, v, unit, f"{op.TypeName} {op.name}")
                (inputs if var.CanModify else outputs).append(item)
            except Exception:
                pass
    return inputs, outputs


def write_new_job(app: str, case_path: str, job_path: str) -> str:
    case_path = os.path.abspath(case_path)
    job_path = os.path.abspath(job_path)
    case = _open(app, case_path, visible=False)
    try:
        inputs, outputs = (_ap_sections if app == "aspenplus" else _hy_sections)(case)
    finally:
        case.close()

    title = os.path.splitext(os.path.basename(case_path))[0]
    rel_case = os.path.relpath(case_path, os.path.dirname(job_path)).replace("\\", "/") \
        if os.path.splitdrive(case_path)[0] == os.path.splitdrive(job_path)[0] else case_path.replace("\\", "/")
    out = [HEADER.format(app=app, case_name=os.path.basename(case_path), job_name=os.path.basename(job_path),
                         title=title + " - study", case_path=rel_case)]

    out.append("""
# -------------------------------------------------------------------------------------
# INPUTS: values the scenarios may change. Found in your case: {n}.{ap_note}
# Remove the "#" at the start of the 5 lines of each one you want to use, then set
# min and max to the range you consider sensible (a typo outside it is refused).
# -------------------------------------------------------------------------------------
""".format(n=len(inputs), ap_note=(
        "\n# Aspen Plus note: a PRES value of 0 or below means pressure DROP, not pressure."
        if app == "aspenplus" else
        "\n# HYSYS note: column spec goals ('HYSYS SI') use kW, kPa, C, kgmole/s.")))
    seen = set()
    for name, path, val, unit, where in inputs:
        key = _toml_key(name)
        if key in seen:
            continue
        seen.add(key)
        out.append(f"# [inputs.{key}]                 # {where}, now {_num(val)} {unit}\n"
                   f"# path = {_lit(path)}\n"
                   f"# unit = \"{unit}\"\n"
                   f"# min  = {_num(val)}     # <-- YOUR NUMBER (lowest value you allow)\n"
                   f"# max  = {_num(val)}     # <-- YOUR NUMBER (highest value you allow)\n")

    out.append("""
# -------------------------------------------------------------------------------------
# OUTPUTS: results read after every run. Delete the ones you do not need.
# -------------------------------------------------------------------------------------
""")
    seen, active, base = set(), [], {}
    for name, path, val, unit, where in outputs:
        key = _toml_key(name)
        if key in seen:
            continue
        seen.add(key)
        # Equipment results (duties, powers, column status) are switched on. Stream results are many,
        # so they are written commented out: remove the "# " in front to read one.
        on = not where.startswith("stream")
        c = "" if on else "# "
        if on:
            active.append(key)
            base[key] = val
        out.append(f"{c}[outputs.{key}]                 # {where}, base case {_num(val)} {unit}\n"
                   f"{c}path = {_lit(path)}\n" + (f"{c}unit = \"{unit}\"\n" if unit else "") + "\n")
    if not active:  # at least one result must be read for the first run to mean anything
        out.append("# (no equipment results found: remove the # in front of some stream results above)\n")

    # The sample check and reference use one result that is not zero in the base case, so the
    # suggested rule means something. abs() keeps the rule right for negative values too: a
    # cooler's duty, for example, is below zero.
    def _is_num(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    nonzero = [k for k in active if _is_num(base[k]) and base[k] != 0]
    first_out = (nonzero or active or [None])[0]
    first_val = base.get(first_out)
    if _is_num(first_val) and first_val != 0:
        limit = _num(10 * abs(first_val))
        check_name = f"{first_out} stays within 10 times its base-case size"
        check_rule = f"abs({first_out}) < {limit}"
        ref_val = _num(first_val)
    else:
        name = first_out or "my_result"
        check_name = "result stays in a sensible range"
        check_rule = f"abs({name}) < 1e9"
        ref_val = "0.0"
    out.append(f"""
# -------------------------------------------------------------------------------------
# DERIVED RESULTS (optional): formulas using the names above.
# -------------------------------------------------------------------------------------
# [derived.my_result]
# formula = "100 * (out_a - out_b) / out_a"     # <-- YOUR FORMULA
# unit    = "%"

# -------------------------------------------------------------------------------------
# CHECKS: rules every run must pass. Solver convergence, inputs applied and
# no empty results are always checked. Add your own physics here.
# -------------------------------------------------------------------------------------
# [[checks]]
# name    = "{check_name}"
# formula = "{check_rule}"     # <-- YOUR LIMITS (abs() = size, sign ignored)

# -------------------------------------------------------------------------------------
# REFERENCE (optional): known good results of the base case. Fills in after your
# first run: copy numbers from results.xlsx. Any later drift beyond tolerance = FAIL.
# -------------------------------------------------------------------------------------
# [reference]
# tolerance_pct = 0.5
# values."base case" = {{ {first_out or 'my_result'} = {ref_val} }}     # <-- check against results.xlsx

# -------------------------------------------------------------------------------------
# SCENARIOS: one block per run. Inputs not mentioned keep their base-case value.
# -------------------------------------------------------------------------------------
[[scenario]]
name = "base case"          # runs the case as it is: a good first test

# [[scenario]]
# name = "my first change"
# set  = {{ input_name = 0.0 }}       # <-- YOUR NUMBER, using a name from [inputs]

# Or many values of one input:
# [sweep]
# input  = "input_name"
# values = [1.0, 2.0, 3.0]            # <-- YOUR NUMBERS

# Or let the tool find the input value that reaches a target:
# [goal]
# input     = "input_name"
# output    = "output_name"
# target    = 0.0                     # <-- YOUR TARGET
# tolerance = 0.01
# start     = [0.0, 0.0]              # <-- two first guesses
# max_iter  = 10
""")
    os.makedirs(os.path.dirname(job_path), exist_ok=True)
    with open(job_path, "w", encoding="utf-8") as f:
        f.write("".join(out))
    return job_path
