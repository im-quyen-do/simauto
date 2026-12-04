"""Connector for Aspen Plus.

How Aspen Plus is controlled from Python
----------------------------------------
Aspen Plus registers a COM server called "Apwn.Document". COM is the Windows mechanism that lets one
program drive another. The package pywin32 (``import win32com.client``) gives Python access to it.

Everything in an Aspen Plus file sits in one big tree, the same tree you see in the Variable Explorer
(Customize > Variable Explorer in the ribbon). Each value has a path, for example

    \\Data\\Blocks\\STRIPPER\\Input\\QN                 reboiler duty you type in (input)
    \\Data\\Blocks\\STRIPPER\\Output\\REB_DUTY          reboiler duty after the run (result)
    \\Data\\Streams\\FLUEGAS\\Output\\TEMP_OUT\\MIXED   temperature of stream FLUEGAS (result)

``Tree.FindNode(path)`` returns that node, and ``node.Value`` reads or writes it. A wrong path returns
None instead of raising an error, which is exactly the kind of silent mistake this tool guards against:
``get`` and ``set`` below raise a clear error when a path does not exist.

Units: a node's value is in the unit set of the file, and ``node.UnitString`` tells you which unit that
is (for example "kJ/hr" for QN and "cal/sec" for REB_DUTY in the MEA example). The runner records the
unit next to every value so nobody has to guess.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

import win32com.client

@dataclass
class RunStatus:
    """What happened in one run. ``ok`` is the single answer the runner uses; the rest is evidence."""

    ok: bool
    seconds: float
    timed_out: bool = False
    messages: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class AspenPlusCase:
    """One open Aspen Plus file.

    Typical use::

        case = AspenPlusCase(r"C:\\work\\copy_of_case.bkp", visible=True)
        case.set(r"\\Data\\Blocks\\STRIPPER\\Input\\QN", 6.1e8)
        status = case.run(timeout_s=600)
        duty = case.get(r"\\Data\\Blocks\\STRIPPER\\Output\\REB_DUTY")
        case.save_as(r"C:\\work\\result.bkp")
        case.close()
    """

    app_name = "Aspen Plus"
    # A failed run can be tried once more from a clean start (Engine.Reinit clears the old results,
    # including tear streams that drifted to a bad solution). The runner does this automatically.
    can_reinit = True

    def __init__(self, path: str, visible: bool = True):
        if not os.path.exists(path):
            raise FileNotFoundError(f"Aspen Plus file not found: {path}")
        self.path = os.path.abspath(path)
        # Dispatch starts a new, separate Aspen Plus process. A file you already have open in the
        # GUI is not touched, so you can keep working while the tool runs.
        self.doc = win32com.client.Dispatch("Apwn.Document")
        # InitFromArchive2 opens .bkp files (the portable text format). For .apw files use
        # InitFromFile2. Both take the full path.
        if self.path.lower().endswith(".apw"):
            self.doc.InitFromFile2(self.path)
        else:
            self.doc.InitFromArchive2(self.path)
        self.doc.Visible = 1 if visible else 0
        # SuppressDialogs stops pop-up windows that would otherwise wait for a click and freeze the run.
        self.doc.SuppressDialogs = 1

    # ------------------------------------------------------------------ reading and writing values
    def _node(self, path: str):
        node = self.doc.Tree.FindNode(path)
        if node is None:
            raise KeyError(
                f"Aspen Plus path does not exist: {path}\n"
                "  Check the spelling in Variable Explorer. Block and stream names are upper case."
            )
        return node

    def get(self, path: str):
        """Return the value at ``path``. A result that was not calculated comes back as None."""
        return self._node(path).Value

    def unit(self, path: str) -> str:
        """Return the unit of the value at ``path`` (empty string for values without units)."""
        try:
            return self._node(path).UnitString or ""
        except Exception:
            return ""

    def set(self, path: str, value):
        """Write ``value`` to ``path`` and return (old, new).

        The new value is read back from Aspen Plus, not assumed. If Aspen rejects or rounds the value,
        you see it in the log instead of finding out later from a strange result. Text values such as
        "TEMP" (an option) are written as they are; an empty text "" switches a specification off.
        """
        node = self._node(path)
        old = node.Value
        node.Value = value
        return old, node.Value

    # ------------------------------------------------------------------ running
    def run(self, timeout_s: float = 900, reinit: bool = False) -> RunStatus:
        """Run the simulation and wait for it to finish, but never longer than ``timeout_s``.

        ``Engine.Run2(1)`` starts the run in the background (the 1 means "do not block"), so Python
        can keep checking the clock and stop a run that hangs. ``reinit=True`` clears the previous
        results first, which helps when a case got stuck in a bad solution.
        """
        engine = self.doc.Engine
        if reinit:
            engine.Reinit()
        t0 = time.time()
        engine.Run2(1)
        # Give the engine a moment to report that it started, so a fast check cannot read the
        # status of the run before.
        while not engine.IsRunning and time.time() - t0 < 2:
            time.sleep(0.1)
        timed_out = False
        while engine.IsRunning:
            if time.time() - t0 > timeout_s:
                engine.Stop()
                timed_out = True
                time.sleep(5)
                break
            time.sleep(1)
        seconds = time.time() - t0
        messages, warnings = self._problems()
        if timed_out:
            messages.insert(0, f"stopped after {timeout_s:.0f} s time limit")
        return RunStatus(ok=not messages, seconds=seconds, timed_out=timed_out, messages=messages,
                         warnings=warnings)

    def _problems(self) -> tuple[list[str], list[str]]:
        """Collect evidence that a run went wrong. Returns (errors, warnings).

        Sources:
        1. The run summary node. Aspen Plus uses 0 = clean, 1 = completed with warnings,
           2 or more = errors, for unit operations (UOSSTAT) and convergence loops (CVSTAT).
           A missing value means the run did not complete (for example the input was rejected).
           Warnings only are reported but do not fail the run; the result checks still apply.
           Status 1 can still hide errors, so the message text decides (see below).
        2. The run messages (PER_ERROR), so the log says which block warned or failed and why.
        """
        errors, warnings = [], []
        summary = r"\Data\Results Summary\Run-Status\Output"
        for key, label in (("UOSSTAT", "unit operations"), ("CVSTAT", "convergence loops")):
            node = self.doc.Tree.FindNode(rf"{summary}\{key}")
            val = node.Value if node is not None else None
            if val is None:
                errors.append(f"no results for {label} (run did not complete)")
            elif val == 1:
                warnings.append(f"{label} completed with warnings")
            elif val != 0:
                errors.append(f"{label} report status {val} (errors)")
        if errors or warnings:
            node = self.doc.Tree.FindNode(rf"{summary}\PER_ERROR")
            text = []
            try:
                text = [str(e.Value).strip() for e in node.Elements] if node is not None else []
            except Exception:
                pass
            detail = " ".join(t for t in text if t)
            if detail:
                # The status number alone is not enough: Aspen Plus can report status 1 while the
                # messages list blocks "completed with errors". Any error in the text fails the run.
                if errors or "with errors" in detail.lower():
                    errors.append(f"Aspen Plus says: {detail}")
                    warnings.clear()
                else:
                    warnings.append(f"Aspen Plus says: {detail}")
        return errors, warnings

    # ------------------------------------------------------------------ discovery, saving, closing
    def version(self) -> str:
        """The Aspen Plus version that actually ran, recorded next to every result."""
        node = self.doc.Tree.FindNode(r"\Data\Results Summary\Run-Status\Output\VERNO")
        return f"Aspen Plus {node.Value}" if node is not None and node.Value else "Aspen Plus (version not reported)"

    def model(self) -> dict:
        """The property method and component list of the case, for the MODEL check."""
        tree = self.doc.Tree
        method = tree.FindNode(r"\Data\Properties\Specifications\Input\GOPSETNAME")
        comps = tree.FindNode(r"\Data\Components\Specifications\Input\TYPE")
        return {"property_package": method.Value if method is not None else None,
                "components": [e.Name for e in comps.Elements] if comps is not None else []}

    def save_as(self, path: str):
        """Save a copy. .bkp is written with Export (portable); .apw with SaveAs."""
        path = os.path.abspath(path)
        if path.lower().endswith(".bkp"):
            self.doc.Export(1, path)  # 1 = backup (.bkp) format
        else:
            self.doc.SaveAs(path, True)
        return path

    def close(self):
        try:
            self.doc.Close()
        except Exception:
            pass
