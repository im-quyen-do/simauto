# simauto: MEA CO2 capture studies in Aspen Plus and Aspen HYSYS, without clicking

simauto runs a post-combustion CO2 capture plant (30 wt% MEA, absorber and stripper) in Aspen Plus
or Aspen HYSYS from one text file. The file lists every design value of the plant at the top: flue
gas, lean solvent, absorber, stripper, reboiler duty. The tool writes those values into the case,
runs every scenario you ask for, checks each result, and gives you one table with PASS or FAIL at the
start of every row.

It was built for one job: comparing the two programs on the same plant, and finding the reboiler
duty that captures 90 % of the CO2. Tested on Aspen Plus V15 and Aspen HYSYS V15.

## What you get from one command

```powershell
python -m simauto run examples\ccs_hysys.toml
```

```
[6] goal step 3: reboiler_duty = 164.97
    set reboiler_duty: 168 -> 164.97 MW
    run: converged in 2 s
    PASS  solver converged
    PASS  plant values applied
    PASS  results present
    PASS  CO2 balance closes within 1 %
    PASS  capture between 0 and 100 %
    PASS  reboiler temperature normal for 30 wt% MEA (95-125 C)
    PASS  reboiler duty in the case equals the duty asked for (catches unit mistakes)
    PASS  solvent loses CO2 in the stripper (lean loading below rich loading)
    PASS  solvent strength stays at 30 +/- 1 wt% MEA
    PASS  condensate exists for the wash water
    => PASS  capture=90.01, qr=165, specific_duty=5.579, lean_loading=0.1835, mea_strength=30
    goal met: reboiler_duty = 164.97 MW gives capture = 90.012
```

Plus `results.xlsx`, `results.csv` and `summary.html`, each with the model and the plant basis on
top, so a result never loses track of the plant that produced it.

## The job file, section by section

Open `examples\ccs_aspenplus.toml` or `examples\ccs_hysys.toml` in Notepad or VS Code. Both have the
same five sections, in this order.

**1. MODEL: checked, never changed.** The property package and the components. They decide how
strongly the amine holds CO2, so they drive every number. You choose them in Aspen, not here. If the
case uses something else, the tool stops before the first run.

```toml
[model]
property_package = "ENRTL-RK"
components       = ["MEA", "H2O", "CO2", "N2", "O2"]
```

**2. PLANT: every design value, in plain units.** This is the part you edit to change the plant.

```toml
[plant]
# --- Flue gas from a natural gas combined-cycle power plant, after cooling
flue_gas_flow          = 3000      # t/h, wet
flue_gas_temperature   = 50        # C
flue_gas_co2           = 2.5       # mol %
...
# --- Stripper
stripper_packing       = 25        # m
condenser_temperature  = 35        # C
reflux_ratio           = 0.25      # mol/mol
reboiler_duty          = 169.6     # MW
```

Before every run the tool writes each value into the case and reads it back. The log shows what the
case held before, so you can see exactly how the plant differs from AspenTech's original example:

```
  set    stripper_packing                 25 m   (case had 20)
  set    condenser_spec               "TEMP"    (case had "VFRAC")
  set    reboiler_duty                 169.6 MW   (case had 334.722)
```

Some HYSYS values cannot be changed by a script (the makeup block, for one). In the HYSYS file
these lines say CHECK. The tool reads them and compares them with the file. A difference stops the
job and tells you where to fix it in HYSYS:

```
  BAD    lean_solvent_flow              1800 t/h   case has 1903.31
  ...
  - lean_solvent_flow: the job file says 1800 t/h, the case has 1903.31. Fix in the case:
    MAKEUP-100 > Parameters > Total flow (AspenTech's file has 1903 t/h), or change the number in [plant]
```

**3. STUDY: what to run.** Single scenarios, a sweep over one value, or a goal. A scenario names only
what it changes; everything else stays as in section 2.

```toml
[[scenario]]
name = "less reboiler heat"
set  = { reboiler_duty = 160 }

[goal]                       # find the duty that captures exactly 90 %
change    = "reboiler_duty"
until     = "capture"
equals    = 90.0
start     = [165, 175]       # two first guesses, MW
```

**4. RESULTS and CHECKS.** The results are the numbers a CCS engineer looks at: capture rate,
reboiler duty, specific reboiler duty (GJ per tonne CO2), lean and rich loading, solvent strength,
CO2 purity, condenser duty, reboiler temperature. They have the same names in both files, so the two
tables line up column by column. The checks are rules every run must pass, such as "the CO2 balance
closes within 1 %".

**5. WHERE: where each plant value lives inside the program.** One entry per plant line, with the
Aspen Plus tree path or HYSYS address, the unit conversion and the allowed range. You only touch this
section to add a new plant value.

## Installing

You need Windows, a licensed Aspen Plus and/or Aspen HYSYS (V15 tested), and Python 3.11 or newer.

Many engineering PCs carry an old Python that came with other software, and typing `python` may
start that one. Check first:

```powershell
python --version
```

If it shows 3.10 or lower, install a current Python from [python.org](https://www.python.org/downloads/)
and use that one, by its full path if needed (`where python` lists every copy on the PC). If you
start simauto with an old Python, it stops at once and says so. Then:

```powershell
python -m pip install pywin32 openpyxl
```

`pywin32` lets Python talk to the Aspen programs through COM, the interface AspenTech provides for
automation. `openpyxl` writes the Excel file. Nothing is installed into Aspen. Run the commands from
this folder (the one that contains `simauto` and this README).

## Running the two examples

**Aspen Plus** starts from AspenTech's own example, installed with Aspen Plus V15:

```
C:\Program Files\AspenTech\Aspen Plus V15.0\GUI\Examples\Carbon Capture\Industrial Scale\
    CO2 capture from natural gas power plant using MEA.bkp
```

Section 2 of `ccs_aspenplus.toml` turns it into the common plant (25 m stripper packing, condenser at
35 C, reflux ratio 0.25 instead of a distillate rate, 30 wt% MEA). You don't change anything by hand.
If your Aspen is installed elsewhere, edit `case =` in `[job]`.

**HYSYS** starts from AspenTech's HYSYS example
(`...\Aspen HYSYS V15.0\Samples\Sustainability\Carbon Capture\CO2 capture from natural gas power
plant using MEA.hsc`). Make these changes once in HYSYS and save it as
`examples\cases\MEA capture - HYSYS.hsc`:

1. MAKEUP-100 > Parameters: total flow 1800 t/h (the example has 1903 t/h).
2. Stream Dry Flue Gas: composition CO2 2.825, O2 18.305, N2 78.87 mol %, molar flow
   95130 kmol/h. After the Saturator this gives 3000 t/h wet flue gas with 2.5 mol % CO2, the same
   as in Aspen Plus.
3. Lower the reboiler duty in steps of about 30 MW until it is near 165 MW (big jumps can stop the
   rate-based column from converging), then save.

The `check` command tells you if any of this does not match.

```powershell
python -m simauto check examples\ccs_aspenplus.toml
python -m simauto run   examples\ccs_aspenplus.toml
python -m simauto check examples\ccs_hysys.toml
python -m simauto run   examples\ccs_hysys.toml
```

Run `check` after every edit. It takes seconds: it opens the case, checks the model, applies the
plant values and reads every result once, without running a scenario.

## What the examples give (Aspen Plus V15 and HYSYS V15)

| Run | Aspen Plus: duty, capture, solvent | HYSYS: duty, capture, solvent | 
| --- | --- | --- |
| base case | 169.6 MW, 89.97 %, 30.0 wt% PASS | 164.9 MW, 90.02 %, 30.0 wt% PASS |
| less reboiler heat | 160 MW, 89.79 %, 31.7 wt% **FAIL** | 160 MW, 88.95 %, 30.0 wt% PASS |
| more reboiler heat | 180 MW, 90.14 %, 28.7 wt% **FAIL** | 175 MW, 91.96 %, 30.0 wt% PASS |
| goal: 90 % capture | 171.5 MW, 90.00 %, 29.7 wt% PASS | 164.97 MW, 90.01 %, 30.0 wt% PASS |

The two Aspen Plus FAIL rows are expected. They are the solvent drift described below: at 160 MW
the solvent has become 31.7 wt% MEA, so the run is no longer on the 30 wt% basis, and the check
says so. HYSYS holds 30 wt% at every duty, so all its runs pass.

## What happens in a run

1. The job file is read and tested before any program opens: every plant value has a WHERE entry,
   scenario values are inside their allowed range, the case file exists. A typo such as
   `reboiler_duty = 1600` is refused here.
2. The case is copied into `runs\<date time> <name>\`. Your original file is never changed.
3. MODEL check, then PLANT: every SET value is written and read back, every CHECK value is compared.
4. Every result address is read once, so a misspelled name stops the job in seconds, not after an
   hour of runs.
5. Each scenario starts from the plant values, changes only what it names, runs with a time limit,
   and goes through every check.
6. The goal search (secant method) runs until the target is met, stays inside the allowed range,
   and saves the case that answers the question in `cases\goal result`.

## How the tool knows a run went wrong

A run is FAIL if any of these is true:

- **The solver did not converge.** Aspen Plus: the run status (UOSSTAT, CVSTAT) is not 0, and the
  log names the block with errors. HYSYS: a column did not converge, or the solver was still busy
  when the time limit ran out.
- **A plant value did not stick.** Every value is read back after it is written.
- **A result is empty.** HYSYS reports "not calculated" as -32767; the tool turns that into an empty
  cell, never a number.
- **A check is false**, for example the CO2 balance does not close or the reboiler duty in the case
  differs from the duty asked for. That last one catches unit mistakes: a factor of 1000 between kW
  and MW cannot pass.
- **The base case moved.** `[reference]` holds known good numbers. If a new Aspen version or an edit
  shifts them by more than the tolerance, the base case fails.

## Units

Each plant line has one unit, written next to it. Section 5 converts with one rule, the same for
reading and writing:

```
value in the job file = value in the program x scale
```

Aspen Plus keeps the reboiler duty in kJ/hr, and 1 MW = 3.6e6 kJ/hr, so `scale = "1/3.6e6"`.
HYSYS keeps the duty specification in kW, so `scale = 0.001`.

## Two things this tool makes visible

**Solvent strength drifts in Aspen Plus.** AspenTech's MAKEUP block holds the fraction of free
(unreacted) MEA, not total MEA. When the reboiler duty changes, the solvent quietly becomes stronger
or weaker than 30 wt%. The value 0.1916 in `makeup_free_mea` gives 30 wt% at 90 % capture. Lower
the duty to 160 MW and the solvent becomes 31.7 wt%; raise it to 180 MW and it becomes 28.7 wt%. The
stronger solvent hides most of the effect of less heat, so capture hardly moves (89.8 % to 90.1 %).
Every run reports `mea_strength`, and the check "solvent strength stays at 30 +/- 1 wt% MEA" fails
when it drifts that far.

**The HYSYS reflux ratio is not the one you set.** In the rate-based stripper the reflux ratio
specification is not active, so HYSYS settles at about 0.72 instead of 0.25. The result
`reflux_ratio_actual` reports it on every run.

## Files

```
simauto/
  __init__.py      checks the Python version
  __main__.py      the two commands: check and run
  runner.py        reads the job file, applies the plant, runs scenarios, writes the results
  aspen_plus.py    talks to Aspen Plus (open, set, run, read, save)
  hysys.py         talks to Aspen HYSYS (same jobs, short text addresses)
  checks.py        PASS/FAIL rules
  expressions.py   safe evaluation of the formulas in the job file
examples/
  ccs_aspenplus.toml
  ccs_hysys.toml
```

## Limits

- Windows only, because Aspen Plus and HYSYS are Windows programs controlled through COM.
- HYSYS does not let a script change the makeup block, the column internals (packing) or which column
  specifications are active. Those are set in HYSYS and checked or listed in the job file.
- Close the case in the Aspen window you are working on before running the same file through the
  tool. The tool always works on a copy, but two programs editing one file at once is never safe.

## Licence

MIT, see `LICENSE`. simauto is not affiliated with or endorsed by AspenTech. Aspen Plus and Aspen
HYSYS are trademarks of Aspen Technology, Inc. You need your own licence to run them. AspenTech's
example cases are not included here; the job files point to the copies installed with Aspen.
