"""Checks that decide whether a run can be trusted.

A converged simulation can still be wrong: an input may have been typed in the wrong unit, a result
may be empty, or a mass balance may not close. Every scenario therefore goes through the same list of
checks, and each check gives PASS or FAIL with a one-line reason. The runner marks the whole scenario
FAIL if any check fails, so a problem is visible in the first column of the results table.

Built-in checks (always on):
    solver converged         the connector's run status (Aspen Plus run summary, HYSYS columns)
    inputs applied           every input read back from the simulator equals what was asked for
    results present          no requested result came back empty

Checks from the job file:
    [[checks]]  any formula that must be true, e.g. "abs(co2_balance_pct) < 1"
    [reference] compare results with known good values within a tolerance (a regression test)
"""

from __future__ import annotations

from dataclasses import dataclass

from .expressions import evaluate


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str = ""

    def __str__(self):
        return f"{'PASS' if self.passed else 'FAIL'}  {self.name}" + (f"  ({self.detail})" if self.detail else "")


def converged(status) -> CheckResult:
    return CheckResult("solver converged", status.ok, "; ".join(status.messages))


def inputs_applied(applied: dict, rel_tol: float = 1e-6) -> CheckResult:
    """``applied`` maps input name -> (requested, read_back) in the simulator's own units."""
    bad = []
    for name, (want, got) in applied.items():
        if got is None or abs(got - want) > rel_tol * max(1.0, abs(want)):
            bad.append(f"{name}: asked {want:g}, simulator holds {got}")
    return CheckResult("inputs applied", not bad, "; ".join(bad))


def results_present(values: dict, names) -> CheckResult:
    missing = [n for n in names if values.get(n) is None]
    return CheckResult("results present", not missing, ("empty: " + ", ".join(missing)) if missing else "")


def formula_check(name: str, formula: str, values: dict) -> CheckResult:
    try:
        ok = evaluate(formula, values)
    except Exception as e:  # a broken formula is itself a failure, never silently skipped
        return CheckResult(name, False, f"formula error: {e}")
    if ok is None:
        return CheckResult(name, False, f"cannot evaluate, a value is missing: {formula}")
    return CheckResult(name, bool(ok), "" if ok else f"false: {formula}")


def reference_check(values: dict, expected: dict, tol_pct: float) -> CheckResult:
    """Compare against known good results. ``tol_pct`` is a relative tolerance in percent."""
    bad = []
    for k, ref in expected.items():
        v = values.get(k)
        if v is None:
            bad.append(f"{k}: empty, expected {ref:g}")
            continue
        dev = 100 * abs(v - ref) / max(abs(ref), 1e-12)
        if dev > tol_pct:
            bad.append(f"{k}: {v:.4g} vs {ref:.4g} ({dev:.2f} % off)")
    return CheckResult(f"matches reference within {tol_pct:g} %", not bad, "; ".join(bad))
