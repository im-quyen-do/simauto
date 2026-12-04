"""Connector for Aspen HYSYS.

How HYSYS is controlled from Python
-----------------------------------
HYSYS registers a COM server called "HYSYS.Application". From it you open a case with
``SimulationCases.Open(path)`` and then walk an object model that mirrors what you see on screen:

    case.Flowsheet.MaterialStreams.Item("Flue Gas").Temperature.GetValue("C")
    case.Flowsheet.EnergyStreams.Item("QR").HeatFlow.GetValue("kW")
    case.Flowsheet.Operations.Item("Stripper").ColumnFlowsheet.Specifications.Item("Duty").GoalValue

Writing that by hand for every variable is long and easy to get wrong, so this module accepts short
text addresses instead and turns them into those calls. The address forms are:

    stream:<stream name>.<property>[unit]          Temperature, Pressure, MassFlow, MolarFlow,
                                                   VapourFraction, ...  e.g. stream:Flue Gas.Temperature[C]
    stream:<stream name>.massfrac:<component>      mass fraction of one component
    stream:<stream name>.molefrac:<component>      mole fraction of one component
    stream:<stream name>.compmassflow:<component>[kg/h]   mass flow of one component
    energy:<energy stream name>[unit]              heat flow, e.g. energy:QR[kW]
    spec:<column>/<specification name>             column spec goal (write) or current value (read)
    column:<column>.converged                      1 if the column converged, else 0
    column:<column>.reflux_ratio                   reflux ratio of a distillation column
    cell:<spreadsheet>!<cell>                      a spreadsheet cell, e.g. cell:Dashboard!B3
    op:<operation name>.<property>[unit]           any unit operation, e.g. op:E-100.Duty[kW],
                                                   op:K-100.AdiabaticEfficiency, op:VLV-100.PressureDrop[kPa]

Units: text in square brackets is passed to HYSYS (GetValue/SetValue), so HYSYS converts for you.
Column specification goals have no unit argument in the COM interface and use HYSYS internal SI units
(kW for duty, kgmole/s for molar flow). The job file can scale them, see README.md.

Empty values: HYSYS uses -32767 for "not calculated". This module turns that into None so a missing
result can never slip into a table as a real number.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field

import win32com.client

EMPTY = -32767.0
_ADDR = re.compile(r"^(?P<kind>\w+):(?P<body>.+?)(?:\[(?P<unit>[^\]]+)\])?$")


@dataclass
class RunStatus:
    ok: bool
    seconds: float
    timed_out: bool = False
    messages: list[str] = field(default_factory=list)


def _clean(v):
    """Turn HYSYS's 'empty' marker into None."""
    try:
        return None if v is None or float(v) <= EMPTY + 1 else float(v)
    except (TypeError, ValueError):
        return v


class HysysCase:
    """One open HYSYS case.

    Typical use::

        case = HysysCase(r"C:\\work\\copy_of_case.hsc", visible=True)
        case.set("spec:Stripper/Duty", 165000)        # kW, HYSYS internal unit
        status = case.run(timeout_s=600)
        t = case.get("stream:Lean Solvent.Temperature[C]")
        case.save_as(r"C:\\work\\result.hsc")
        case.close()
    """

    app_name = "Aspen HYSYS"

    def __init__(self, path: str, visible: bool = True):
        if not os.path.exists(path):
            raise FileNotFoundError(f"HYSYS file not found: {path}")
        self.path = os.path.abspath(path)
        # Dispatch connects to the running HYSYS, or starts one. Opening a new case does not close
        # other cases you have open.
        # IMPORTANT: the program window is never hidden. If you already have HYSYS open, hiding it
        # would hide your own cases too, and HYSYS shuts down (closing them) when it is hidden and
        # Python lets go of it. Only this tool's own case window follows the `visible` setting.
        self.app = win32com.client.Dispatch("HYSYS.Application")
        self.app.Visible = True
        self.case = self.app.SimulationCases.Open(self.path)
        self.case.Visible = bool(visible)
        self.fs = self.case.Flowsheet
        fp = self.case.BasisManager.FluidPackages.Item(0)
        self.components = [c.name for c in fp.Components]
        self.solver = self.case.Solver
        self.solver.CanSolve = True
        self.wait()

    # ------------------------------------------------------------------ address parsing
    def _parse(self, address: str):
        m = _ADDR.match(address.strip())
        if not m:
            raise KeyError(f"Not a valid HYSYS address: {address!r}. See the list at the top of hysys.py.")
        return m["kind"].lower(), m["body"].strip(), m["unit"]

    def _stream(self, name):
        try:
            return self.fs.MaterialStreams.Item(name)
        except Exception:
            raise KeyError(f"HYSYS material stream not found: {name!r}. Names are case and space sensitive.")

    def _column(self, name):
        try:
            return self.fs.Operations.Item(name).ColumnFlowsheet
        except Exception:
            raise KeyError(f"HYSYS column not found: {name!r}")

    def _comp_index(self, comp):
        if comp not in self.components:
            raise KeyError(f"Component {comp!r} not in fluid package. Available: {', '.join(self.components)}")
        return self.components.index(comp)

    # ------------------------------------------------------------------ reading
    def get(self, address: str):
        kind, body, unit = self._parse(address)
        if kind == "stream":
            name, _, prop = body.rpartition(".")
            if ":" in prop:  # massfrac:CO2, molefrac:CO2, compmassflow:CO2
                name, _, rest = body.rpartition(".")
                what, comp = rest.split(":", 1)
                s, i = self._stream(name), self._comp_index(comp)
                if what == "massfrac":
                    return _clean(s.ComponentMassFractionValue[i])
                if what == "molefrac":
                    return _clean(s.ComponentMolarFractionValue[i])
                if what == "compmassflow":
                    total = _clean(s.MassFlow.GetValue(unit or "kg/h"))
                    frac = _clean(s.ComponentMassFractionValue[i])
                    return None if total is None or frac is None else total * frac
                raise KeyError(f"Unknown stream component property {what!r}")
            var = getattr(self._stream(name), prop)
            return _clean(var.GetValue(unit) if unit else var.Value)
        if kind == "energy":
            try:
                e = self.fs.EnergyStreams.Item(body)
            except Exception:
                raise KeyError(f"HYSYS energy stream not found: {body!r}")
            return _clean(e.HeatFlow.GetValue(unit or "kW"))
        if kind == "spec":
            col, _, spec = body.partition("/")
            return _clean(self._column(col).Specifications.Item(spec).CurrentValue)
        if kind == "column":
            col, _, what = body.rpartition(".")
            cf = self._column(col)
            if what == "converged":
                return 1.0 if cf.CfsConverged else 0.0
            if what == "reflux_ratio":
                return _clean(cf.RefluxRatio)
            return _clean(getattr(cf, what))
        if kind == "cell":
            sheet, _, cell = body.partition("!")
            c = self.fs.Operations.Item(sheet).Cell(cell)
            return _clean(c.CellValue)
        if kind == "op":
            var = self._op_var(body)
            if hasattr(var, "GetValue"):
                return _clean(var.GetValue(unit) if unit else var.Value)
            return _clean(var)
        raise KeyError(f"Unknown address kind {kind!r} in {address!r}")

    def _op_var(self, body):
        """op:<operation name>.<property> works for any unit operation: heaters, coolers, pumps,
        compressors, valves, reactors, separators. The property names are the ones in the HYSYS
        type library, e.g. Duty, PressureDrop, OutletPressure, Efficiency (see README)."""
        name, _, prop = body.rpartition(".")
        try:
            op = self.fs.Operations.Item(name)
        except Exception:
            raise KeyError(f"HYSYS operation not found: {name!r}. Run 'inspect' for the list of operations.")
        try:
            return getattr(op, prop)
        except Exception:
            raise KeyError(f"Operation {name!r} ({op.TypeName}) has no property {prop!r}")

    def unit(self, address: str) -> str:
        kind, _, unit = self._parse(address)
        if unit:
            return unit
        return {"energy": "kW", "spec": "HYSYS SI (spec)"}.get(kind, "")

    # ------------------------------------------------------------------ writing
    def set(self, address: str, value):
        """Write a value and return (old, new), with the new value read back from HYSYS."""
        kind, body, unit = self._parse(address)
        old = self.get(address) if kind != "spec" else self._spec(body).GoalValue
        if kind == "stream":
            name, _, prop = body.rpartition(".")
            var = getattr(self._stream(name), prop)
            var.SetValue(float(value), unit) if unit else setattr(var, "Value", float(value))
        elif kind == "energy":
            self.fs.EnergyStreams.Item(body).HeatFlow.SetValue(float(value), unit or "kW")
        elif kind == "spec":
            self._spec(body).GoalValue = float(value)
            return old, self._spec(body).GoalValue
        elif kind == "cell":
            sheet, _, cell = body.partition("!")
            self.fs.Operations.Item(sheet).Cell(cell).CellValue = float(value)
        elif kind == "op":
            var = self._op_var(body)
            if not hasattr(var, "SetValue"):
                raise KeyError(f"{address!r} is not a value HYSYS lets you set")
            var.SetValue(float(value), unit) if unit else setattr(var, "Value", float(value))
        else:
            raise KeyError(f"Address kind {kind!r} cannot be written: {address!r}")
        return old, self.get(address)

    def _spec(self, body):
        col, _, spec = body.partition("/")
        try:
            return self._column(col).Specifications.Item(spec)
        except KeyError:
            raise
        except Exception:
            names = [s.name for s in self._column(col).Specifications]
            raise KeyError(f"Spec {spec!r} not found in column {col!r}. Available: {', '.join(names)}")

    # ------------------------------------------------------------------ solving
    def hold(self):
        """Stop HYSYS from solving after each change (use before setting many inputs at once)."""
        self.solver.CanSolve = False

    def wait(self, timeout_s: float = 900) -> tuple[float, bool]:
        """Wait until HYSYS has finished solving. Returns (seconds, timed_out)."""
        t0 = time.time()
        time.sleep(2)  # HYSYS needs a moment to start solving after a change
        while self.solver.IsSolving:
            if time.time() - t0 > timeout_s:
                return time.time() - t0, True
            time.sleep(1)
        return time.time() - t0, False

    def run(self, timeout_s: float = 900, reinit: bool = False) -> RunStatus:
        """HYSYS solves by itself whenever an input changes. 'Running' therefore means: switch the
        solver on, wait until it is idle, and then check every column for convergence."""
        self.solver.CanSolve = True
        seconds, timed_out = self.wait(timeout_s)
        msgs = []
        if timed_out:
            msgs.append(f"still solving after {timeout_s:.0f} s time limit")
        for op in self.fs.Operations:
            try:
                cf = op.ColumnFlowsheet
            except Exception:
                continue  # not a column
            try:
                if not cf.CfsConverged:
                    msgs.append(f"column {op.name} did not converge")
            except Exception:
                pass
        return RunStatus(ok=not msgs, seconds=seconds, timed_out=timed_out, messages=msgs)

    # ------------------------------------------------------------------ discovery, saving, closing
    def inventory(self) -> dict:
        cols, ops = {}, {}
        for op in self.fs.Operations:
            try:
                ops[op.name] = op.TypeName
            except Exception:
                ops[op.name] = "?"
            try:
                cf = op.ColumnFlowsheet
                cols[op.name] = [s.name for s in cf.Specifications]
            except Exception:
                pass
        return {
            "material_streams": [s.name for s in self.fs.MaterialStreams],
            "energy_streams": [e.name for e in self.fs.EnergyStreams],
            "operations": ops,
            "column_specs": cols,
            "components": self.components,
        }

    def save_as(self, path: str):
        path = os.path.abspath(path)
        self.case.SaveAs(path)
        return path

    def close(self):
        try:
            self.case.Close()
        except Exception:
            pass
