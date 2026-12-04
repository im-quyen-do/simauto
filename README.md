# simauto: MEA CO2 capture studies in Aspen Plus and Aspen HYSYS, without clicking

simauto runs a post-combustion CO2 capture plant (30 wt% MEA, absorber and stripper) in Aspen Plus
or Aspen HYSYS from one text file. The file lists every design value of the plant at the top: flue
gas, lean solvent, absorber, stripper, reboiler duty. The tool writes those values into the case,
runs every scenario you ask for, checks each result, and gives you one table with PASS or FAIL at the
start of every row.

It was built for one job: comparing the two programs on the same plant, and finding the reboiler
duty that captures 90 % of the CO2. Tested on Aspen Plus V15 and Aspen HYSYS V15.

Each run is checked against two kinds of standard. Its own checks decide PASS or FAIL: the solver
converged, every value stuck, the CO2 balance closes, the solvent stays at 30 wt% MEA. Published MEA
plants give a second standard: when a run is far from them, the tool writes a NOTE with the source.
The design follows published Python-Aspen practice where that practice is sound, and goes further
where most public scripts check little (see
[How it compares with common practice](#how-it-compares-with-common-practice)).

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
    NOTE  specific reboiler duty in the published range (3.5-4.5 GJ/t CO2)  (specific_duty = 5.58; outside the published range. Source: ...)
    NOTE  lean loading in the published range (0.20-0.30 mol/mol)  (lean_loading = 0.184; ...)
    NOTE  reboiler temperature in the usual range (115-125 C, stripper at 1.6-2 bar)  (t_reboiler = 104; ...)
    => PASS  capture=90.01, qr=165, specific_duty=5.579, lean_loading=0.1835, mea_strength=30
    goal met: reboiler_duty = 164.97 MW gives capture = 90.012
```

PASS means the run can be trusted. A NOTE means the plant itself is far from published practice:
here the stripper runs at 1 bar, so the plant needs about 40 % more heat per tonne of CO2 than the
published 30 wt% MEA plants. See [What the benchmarks say](#what-the-benchmarks-say-about-this-plant).

Plus `results.xlsx`, `results.csv` and `summary.html`, each with the model and the plant basis on
top, so a result never loses track of the plant that produced it.

## The job file, section by section

Open `examples\ccs_aspenplus.toml` or `examples\ccs_hysys.toml` in Notepad or VS Code. Both have the
same five sections, in this order.

### 1. MODEL: checked, never changed

The property package and the components. They decide how
strongly the amine holds CO2, so they drive every number. You choose them in Aspen, not here. If the
case uses something else, the tool stops before the first run.

```toml
[model]
property_package = "ENRTL-RK"
components       = ["MEA", "H2O", "CO2", "N2", "O2"]
```

### 2. PLANT: every design value, in plain units

This is the part you edit to change the plant.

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

### 3. STUDY: what to run

Single scenarios, a sweep over one value, or a goal. A scenario names only
what it changes; everything else stays as in section 2.

```toml
[[scenario]]
name = "less reboiler heat"
set  = { reboiler_duty = 160 }

[[goal]]                     # find the duty that captures exactly 90 %
change    = "reboiler_duty"
until     = "capture"
equals    = 90.0
start     = [165, 175]       # two first guesses, MW

[[hold]]                     # in EVERY run: adjust the makeup until the solvent is 30 wt% MEA
change    = "makeup_free_mea"
until     = "mea_strength"
equals    = 30.0
```

A hold does what a design spec does inside Aspen Plus, but from Python and visible in the log. A
goal can also change other plant values for the whole search with `with = { ... }`.

### 4. RESULTS, CHECKS and BENCHMARKS

The results are the numbers a CCS engineer looks at: capture
rate, reboiler duty, specific reboiler duty (GJ per tonne CO2), lean and rich loading, solvent
strength, CO2 purity, condenser duty, reboiler temperature. They have the same names in both files,
so the two tables line up column by column. The checks are rules every run must pass, such as "the
CO2 balance closes within 1 %". The benchmarks compare each run with published values and write a
NOTE, with the source, when the plant is outside them. A benchmark never fails a run.

### 5. WHERE: where each plant value lives inside the program

One entry per plant line, with the
Aspen Plus tree path or HYSYS address, the unit conversion, the allowed range and, for Aspen Plus,
the unit the case must store it in (`case_unit`). You only touch this section to add a new plant
value.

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

Aspen Plus starts from AspenTech's own example, installed with Aspen Plus V15:

```
C:\Program Files\AspenTech\Aspen Plus V15.0\GUI\Examples\Carbon Capture\Industrial Scale\
    CO2 capture from natural gas power plant using MEA.bkp
```

Section 2 of `ccs_aspenplus.toml` turns it into the common plant (25 m stripper packing, condenser at
35 C, reflux ratio 0.25 instead of a distillate rate, 30 wt% MEA). You don't change anything by hand.
If your Aspen is installed elsewhere, edit `case =` in `[job]`.

HYSYS starts from AspenTech's HYSYS example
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

| Run | Aspen Plus: duty, capture, GJ/t CO2 | HYSYS: duty, capture, GJ/t CO2 |
| --- | --- | --- |
| base case | 169.6 MW, 89.97 %, 5.73 PASS | 164.9 MW, 90.02 %, 5.58 PASS |
| less reboiler heat | 160 MW, 87.79 %, 5.54 PASS | 160 MW, 88.95 %, 5.48 PASS |
| more reboiler heat | 180 MW, 92.08 %, 5.95 PASS | 175 MW, 91.96 %, 5.79 PASS |
| goal: 90 % capture | 170.1 MW, 89.98 %, 5.75 PASS | 164.97 MW, 90.01 %, 5.58 PASS |

Every run holds the solvent at 30.0 +/- 0.1 wt% MEA (in Aspen Plus through `[[hold]]`, 1 or 2 extra
runs each) and carries the three benchmark NOTEs described below. Both programs need about the same
heat for 90 % capture: Aspen Plus 3 % more than HYSYS.

## What happens in a run

1. The job file is read and tested before any program opens: every plant value has a WHERE entry,
   scenario values are inside their allowed range, the case file exists. A typo such as
   `reboiler_duty = 1600` is refused here.
2. The case is copied into `runs\<date time> <name>\`. Your original file is never changed.
3. MODEL check, then PLANT: every SET value is written and read back, every CHECK value is compared.
4. Every result address is read once, so a misspelled name stops the job in seconds, not after an
   hour of runs.
   Where the file states a `case_unit`, the unit stored in the case is checked as well.
5. Each scenario starts from the plant values, changes only what it names, and runs with a time
   limit. If Aspen Plus reports errors, the run is tried once more from a clean start (Reinit).
6. Holds: the named plant value is adjusted, with one extra run at a time, until the held result is
   on target (for example the solvent at 30 wt% MEA). The slope found is reused in the next run.
7. Every check runs, and every benchmark writes a NOTE when the run is outside it.
8. The goal search (secant method) runs until the target is met, stays inside the allowed range and,
   once two runs lie either side of the target, inside that bracket. It saves the case that answers
   the question in `cases\goal result`. A run that fails is always saved too, as `cases\NN FAILED ...`,
   so it can be opened and inspected.

## How the tool knows a run went wrong

A run is FAIL if any of these is true:

- The solver did not converge. In Aspen Plus, this means the run status (UOSSTAT, CVSTAT) reports
  errors or is missing because the run did not complete, or the run messages list a block "completed
  with errors". A status of 1 with warnings only is logged with Aspen's own message and does not
  fail the run, since the result checks still apply. The message text decides, because Aspen can
  report status 1 while listing a pump and the stripper as "completed with errors"; this happened in
  testing. In HYSYS, it means a column did not converge, or the solver was still busy when the time
  limit ran out.
- A plant value did not stick. Every value is read back after it is written.
- A result is empty. HYSYS reports "not calculated" as -32767, and the tool turns that into an empty
  cell, never a number.
- A check is false, for example the CO2 balance does not close, or the reboiler duty in the case
  differs from the duty asked for. The duty check catches unit mistakes: a factor of 1000 between kW
  and MW cannot pass.
- The base case moved. `[reference]` holds known good numbers, and if a new Aspen version or an edit
  shifts them by more than the tolerance, the base case fails.

## Units

Each plant line has one unit, written next to it. Section 5 converts with one rule, the same for
reading and writing:

```
value in the job file = value in the program x scale
```

Aspen Plus keeps the reboiler duty in kJ/hr, and 1 MW = 3.6e6 kJ/hr, so `scale = "1/3.6e6"`.
HYSYS keeps the duty specification in kW, so `scale = 0.001`.

A scale is only right if the case uses the unit it assumes. Aspen Plus stores every value in the
unit set of the file, so the same tree path can hold kJ/hr in one case and cal/sec or Gcal/hr in
another. Each Aspen Plus entry therefore states `case_unit = "kJ/hr"` (or "C", "kPa", ...), and the
tool compares it with the unit Aspen reports for that path before any run. HYSYS addresses carry
their unit in square brackets, so HYSYS converts for you.

## Three things this tool makes visible

### Solvent strength drifts in Aspen Plus, so the tool holds it

AspenTech's MAKEUP block fixes the fraction of free (unreacted) MEA, not total MEA. When the
reboiler duty changes, the solvent becomes stronger or weaker than 30 wt% without any message: with
the free fraction fixed at 0.1916, 160 MW gives 31.7 wt% and 180 MW gives 28.7 wt%. The stronger
solvent hides most of the effect of less heat, so capture hardly moves (89.8 % to 90.1 %). Published
Aspen Plus MEA models avoid this with design specs on the makeup. The `[[hold]]` in
`ccs_aspenplus.toml` does the same from Python. In every run it adjusts the makeup until the solvent
is 30.0 +/- 0.1 wt%, and the log shows each step. With the solvent held, capture follows the heat
input (87.8 % at 160 MW, 92.1 % at 180 MW), as it does in HYSYS.

### The HYSYS reflux ratio differs from the one you set

In the rate-based stripper the reflux ratio specification is not active, so HYSYS settles at about
0.72 instead of 0.25. The result `reflux_ratio_actual` reports it on every run.

### The plant is far from published practice

Every run passes its checks, yet each one carries three NOTEs, for the reasons below.

## What the benchmarks say about this plant

Published 30 wt% MEA plants on gas-fired flue gas need 3.5 to 4.5 GJ of reboiler heat per tonne of
CO2 at about 90 % capture, with lean loading near 0.26 mol/mol and the reboiler near 120 C:

| Source | Case | GJ/t CO2 | Lean loading | Stripper |
| --- | --- | --- | --- | --- |
| [DECARBit D1.4.2 (2010)](https://www.sintef.no/globalassets/project/decarbit/d-1.4.2_test_cases_and_prel_bench_res_141010.pdf) | NGCC, 3.9 % CO2, 89 % capture | 4.0 | 0.26 | about 1.8 bar |
| [Oi et al., SIMS 2023](https://ecp.ep.liu.se/index.php/sims/article/download/757/662) | HYSYS, NGCC, 3.7 % CO2, 90 % | 3.8 | about 0.26 | reboiler 120 C |
| [KTH thesis (2020)](https://www.diva-portal.org/smash/get/diva2:1520209/FULLTEXT01.pdf) | Aspen Plus rate-based, 90 % | 4.1 | 0.25 | 1.8 bar, 121 C |

The example plant runs its stripper at 1 bar, as in AspenTech's example files. Both programs then
need 5.6 to 5.8 GJ/t, the reboiler sits at 104 C, and the solvent must be stripped to a lean loading
of 0.18. These values are plausible for 1 bar: the KTH thesis found 4.1 GJ/t at 1.8 bar and 7.3 GJ/t at
1.0 bar. The high duty therefore comes from the design of the example rather than from the models,
and the comparison of the two programs stays valid because both run the same plant. A real design
would raise the stripper pressure to about 1.8 bar and then tune the solvent flow.

Raising the stripper pressure in AspenTech's Aspen Plus example needs more than one new number.
From 1.2 bar upwards, pump PMUP1 and the stripper report errors, even when the pressure is raised in
steps. The tool catches this, because the run fails, but a 1.8 bar plant needs the flowsheet itself
adjusted first.

## How it compares with common practice

The tool was compared with published Python-Aspen work: open-source wrappers on GitHub, CCS studies
that drive Aspen from Python (for example AsPyCC, Fuel 2026), and the Aspen Plus and HYSYS work at
the University of South-Eastern Norway.

- Almost every wrapper is a thin pywin32 layer over the same COM objects, as simauto is. Most have no
  time limit and no PASS/FAIL verdict, and some only check that the inputs are complete. The most
  careful public tool ([aspen-plus-automation](https://github.com/EricYeah-CN/aspen-plus-automation))
  reads the whole run status and the run messages, and simauto does the same.
- Published studies usually hold the capture target inside the simulator, with a design spec or
  Adjust on the solvent flow, and read the reboiler duty as a result. simauto searches on the duty
  instead. Both approaches are valid. The search stays inside a bracket once the target has been
  crossed, so it cannot jump into a region where the model fails.
- Published models hold solvent strength with design specs on the makeup; simauto uses `[[hold]]`.
- Failed runs are best kept with their inputs rather than dropped. simauto keeps them in the table
  and saves the failed case.
- Aspen Plus values come in the unit set of the case (temperatures can be in K, duties in cal/sec).
  simauto checks the unit of each value before running.
- Writing a value and reading it back is rare in public tools. simauto does it for every value.

Three practices are not covered yet. The tool stops a run with `Engine.Stop` but never kills an
Aspen process, so it cannot close an Aspen window you are using. It does not check the water and MEA
makeup balance directly. It does not audit rate-based column settings such as the number of
segments.

## Changes in version 2.1

- `[[hold]]` keeps a result on target in every run, like a design spec. The Aspen Plus example holds
  the solvent at 30 wt% MEA. In version 2.0 its 160 and 180 MW runs failed the 30 wt% check (31.7
  and 28.7 wt%), and the drift made capture look almost independent of heat.
- `[[benchmark]]` compares runs with published values and writes a NOTE, never a FAIL.
- Aspen Plus warnings no longer fail a run; errors in the run messages do. A failed run is retried
  once after Reinit, and the failed case is saved.
- `case_unit` checks the unit of each Aspen Plus value before any run.
- The goal search keeps to its bracket, a job file can hold several `[[goal]]` tables, and a goal can
  set other plant values with `with`.
- The simulator version is recorded with the results.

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
