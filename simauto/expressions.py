"""Safe formulas for derived results and checks.

A job file can define results that are not stored in the simulator, for example

    capture_pct = "100 * (co2_in - co2_out) / co2_in"

Python's built-in ``eval`` would run any code written in a job file, which is a risk when files are
shared. This module parses the formula first and only allows numbers, names of results that already
exist, + - * / ** %, comparisons, and a short list of math functions. Anything else is refused with a
clear message.
"""

from __future__ import annotations

import ast
import math
import operator

_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod}
_CMP = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
        ast.Eq: operator.eq, ast.NotEq: operator.ne}
FUNCS = {"abs": abs, "min": min, "max": max, "round": round, "sqrt": math.sqrt, "log": math.log,
         "log10": math.log10, "exp": math.exp}


class FormulaError(ValueError):
    pass


def evaluate(formula: str, values: dict):
    """Evaluate ``formula`` with the names in ``values``. Returns None if any name used is None
    (a missing result), so a gap in the data is never turned into a fake number."""
    try:
        tree = ast.parse(formula, mode="eval")
    except SyntaxError as e:
        raise FormulaError(f"Formula is not valid: {formula!r} ({e.msg})")

    class _Missing(Exception):
        pass

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in values:
                raise FormulaError(f"Unknown name {node.id!r} in formula {formula!r}. "
                                   f"Known names: {', '.join(sorted(values))}")
            v = values[node.id]
            if v is None:
                raise _Missing()
            return v
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
            return _BIN[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            v = ev(node.operand)
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.Compare) and all(type(o) in _CMP for o in node.ops):
            # supports chains such as "50 < capture_pct <= 100"
            left = ev(node.left)
            for op, right_node in zip(node.ops, node.comparators):
                right = ev(right_node)
                if not _CMP[type(op)](left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.BoolOp):
            vals = [ev(v) for v in node.values]
            return all(vals) if isinstance(node.op, ast.And) else any(vals)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCS:
            return FUNCS[node.func.id](*[ev(a) for a in node.args])
        raise FormulaError(f"Not allowed in a formula: {ast.dump(node)[:60]} in {formula!r}")

    try:
        return ev(tree)
    except _Missing:
        return None
    except ZeroDivisionError:
        return None
