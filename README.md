# simauto: run Aspen Plus and Aspen HYSYS from a settings file

simauto lets a process engineer run Aspen Plus or Aspen HYSYS cases without clicking through the
screens. You describe what to change, what to read and what counts as a good result in one short text
file (a "job file"). The tool opens a copy of the case, runs every scenario, checks each result, and
writes a table with PASS or FAIL in the first column.

It works with any flowsheet, not one particular process. It was tested on Aspen Plus V15 and
Aspen HYSYS V15 with three different processes: MEA CO2 capture (both programs), cumene production
(Aspen Plus) and ammonia synthesis (HYSYS). The job files are in `examples/`.

## Your own process in five steps

You don't have to write anything from scratch. Point the tool at your case, and it writes the job file
for you.

**Step 1. Let the tool read your case and write a job file.**

```powershell
python -m simauto new hysys "C:\my cases\my plant.hsc" jobs\my_plant.toml
```

Use `aspenplus` instead of `hysys` for a `.bkp` file. The tool opens your case (it never changes it),
finds every value you are allowed to change and every equipment result, and writes them into
`jobs\my_plant.toml` with their current values and units.

**Step 2. Choose what may change.** Open the job file in Notepad or VS Code. Every changeable value
is written like this, switched off with `#`:

```toml
# [inputs.feed_temp]                 # feed stream FEED, now 220 F
# path = '\Data\Streams\FEED\Input\TEMP\MIXED'
# unit = "F"
# min  = 220     # <-- YOUR NUMBER (lowest value you allow)
# max  = 220     # <-- YOUR NUMBER (highest value you allow)
```

Remove the `# ` at the start of those five lines and type the lowest and highest values you consider
sensible:

```toml
[inputs.feed_temp]
path = '\Data\Streams\FEED\Input\TEMP\MIXED'
unit = "F"
min  = 150
max  = 300
```

**Step 3. Type your numbers.** At the bottom of the file, write the values to run:

```toml
[sweep]
input  = "feed_temp"
values = [200, 220, 240]
```

Or one scenario at a time, for changing several things together:

```toml
[[scenario]]
name = "hot feed, low pressure"
set  = { feed_temp = 240, feed_pres = 30 }
```

**Step 4. Test the file in seconds.**

```powershell
python -m simauto check jobs\my_plant.toml
```

**Step 5. Run it.**

```powershell
python -m simauto run jobs\my_plant.toml
```

Open `results.xlsx` in the new folder under `jobs\runs\`. Once a base case looks right, copy its key
numbers into `[reference]`. Every later run of the job then checks the model still gives them.

Everywhere you are expected to type something, the generated file says `<-- YOUR NUMBER`.

## Why use it instead of clicking

| By hand | With simauto |
| --- | --- |
| Type each value into the right form, one scenario at a time | Scenarios are listed once in the job file and run one after another |
| A value typed in the wrong unit or the wrong field goes unnoticed | Every value is read back after it is set, and values outside the allowed min/max are refused before the run |
| A converged run with a broken balance looks like a good run | Every run is checked: converged, inputs applied, results present, your own rules (balances, ranges) |
| Leftover changes from the last scenario leak into the next | Before each scenario, every input goes back to its base value unless the scenario sets it |
| The original file gets overwritten by accident | The tool only ever works on a copy in a new, time-stamped folder |
| "Which settings gave this number?" months later | The run folder keeps the job file used, a full log, and the results table |
| Goal seek by trial and error | `[goal]` finds the input value that hits a target (e.g. 90 % capture) |

## Installing

You need Windows, a licensed Aspen Plus and/or Aspen HYSYS, and Python 3.11 or newer.

Many engineering PCs carry an old Python that came with other software, and typing `python` may
start that one. Check first:

```powershell
python --version
```

If it shows 3.10 or lower, install a current Python from [python.org](https://www.python.org/downloads/)
and use that one, by its full path if needed (`where python` lists every copy on the PC). If you
start simauto with an old Python, it stops at once and says so.

```powershell
python -m pip install pywin32 openpyxl
```

`pywin32` lets Python talk to the Aspen programs. `openpyxl` writes the Excel file. Without it you
still get the CSV. You don't install anything into Aspen.

Run all commands from this folder (the one that contains `simauto` and this README).

## The commands

```powershell
python -m simauto new hysys "C:\my cases\my plant.hsc" jobs\my_plant.toml
```
Writes a fill-in job file for any case (see the five steps above).

```powershell
python -m simauto inspect hysys "C:\Program Files\AspenTech\Aspen HYSYS V15.0\Samples\Ammonia Synthesis.hsc"
```
Lists the streams, operations, column specifications and components of a case, with the exact
names to use in a job file. `inspect aspenplus <file.bkp>` lists blocks and streams.

```powershell
python -m simauto check examples\mea_hysys.toml
```
Opens a copy of the case and reads every address in the job file once. It takes seconds. Run it after
every edit of a job file: a misspelt stream name fails here instead of in the middle of a long study.

```powershell
python -m simauto run examples\mea_hysys.toml
```
Runs everything. The results go to `examples\runs\<date time> <job name>\`.

## What you get after a run

```
runs\2026-12-04_131500 MEA capture - HYSYS - reboiler duty study\
    results.xlsx      one row per run, PASS green / FAIL red, failed checks explained
    results.csv       same table, for Excel, pandas or Power BI
    summary.html      the same table with run counts, opens in any browser
    run_log.txt       every value set (old -> new, with units), run time, every check
    job used.toml     an exact copy of the job file that produced these results
    working copy.hsc  the copy the tool worked on (your original is untouched)
    cases\            solved case files, if save_cases = true, plus the goal-seek answer
```

When a row says FAIL, the column "failed checks" says why, for example
`solver converged: column Stripper did not converge` or
`CO2 balance closes within 1 %: false: abs(co2_balance) < 1`.

## Writing a job file

A job file is plain text in TOML format: `[section]` headers, `name = value` lines, and `#` comments.
Copy one of the examples and edit it. Its sections are:

### `[job]`: which case and how to run it

```toml
[job]
name       = "MEA capture - HYSYS - reboiler duty study"
app        = "hysys"                        # or "aspenplus"
case       = "cases/MEA capture - HYSYS.hsc" # relative to the job file
output_dir = "runs"
timeout_s  = 600     # a run that takes longer is stopped and marked FAIL
visible    = true    # show the program while it works
save_cases = false   # true keeps a solved case file for every scenario
```

### `[inputs.<name>]`: what the tool may change

```toml
[inputs.reboiler_duty]
path  = "spec:Stripper/Duty"   # where the value lives in the simulator
scale = 0.001                  # HYSYS holds kW; kW x 0.001 = MW, the unit used in this file
unit  = "MW"                   # the unit you write in this file; shown in the results
min   = 120                    # scenario values outside min..max are refused before running
max   = 260
```

### `[outputs.<name>]`: what the tool reads

```toml
[outputs.co2_in]
path  = "stream:Flue Gas.compmassflow:CO2[kg/h]"
scale = 0.001
unit  = "t/h"
```

**One rule for units, for inputs and outputs alike:**
`value in the job file = value in the simulator x scale + offset`.
The tool applies it forwards when it reads and backwards when it writes. `scale` can be a number or a
short formula in quotes, for example `scale = "1/3.6e6"` for kJ/hr to MW.

A wrong scale is the most common mistake in automation. Add a check that compares the value asked
for with the value the simulator reports, for example `abs(qr - reboiler_duty) < 0.01 * reboiler_duty`. A wrong
scale then fails at once instead of producing a plausible-looking table.

`path` can be a list. The values are then added. In Aspen Plus this gives total CO2, which the
electrolyte model splits over CO2 and three ions. `offset` is added after scaling, for example
-273.15 to turn K into °C.

### `[derived.<name>]`: results you calculate from other results

```toml
[derived.capture]
formula = "100 * (co2_in - co2_out) / co2_in"
unit    = "%"
```

A formula can use any input, output or earlier derived result. It can also use `+ - * / ** %`,
comparisons and `abs min max round sqrt log log10 exp`. Anything else is refused, so a shared job file
can't run hidden code. A formula that touches an empty result gives an empty result instead of a wrong
number.

### `[[checks]]`: rules every run must pass

```toml
[[checks]]
name    = "CO2 balance closes within 1 %"
formula = "abs(co2_balance) < 1"
```

Three checks are always on: the solver converged, every input holds the value that was asked for, and
no result is empty.

### `[reference]`: known good answers (a regression test)

```toml
[reference]
tolerance_pct = 0.5
values."base case" = { qr = 164.88, capture = 90.02 }
```

If the scenario called "base case" moves more than 0.5 % from these numbers, it fails. This catches a
colleague's unnoticed edit, a changed property setting, or a new software version that behaves
differently.

### `[[scenario]]` or `[sweep]`: what to run

```toml
[[scenario]]
name = "base case"            # no changes: runs the case as it is

[[scenario]]
name = "lower duty"
set  = { reboiler_duty = 160 }
```

Several inputs can be set at once: `set = { reboiler_duty = 160, flue_gas_T = 45 }`.
For a list of values of one input, a sweep is shorter:

```toml
[sweep]
input  = "reboiler_duty"
values = [150, 160, 170, 180]
```

### `[goal]`: find the input that hits a target

```toml
[goal]
input     = "reboiler_duty"
output    = "capture"
target    = 90.0
tolerance = 0.05
start     = [162, 168]   # two first guesses
max_iter  = 8
```

The tool uses the secant method. It runs the two starting values, draws a straight line through the
last two results, and tries the value where that line meets the target. It repeats this until the
result is within the tolerance. Guesses stay inside the input's min/max. The search stops after
`max_iter` steps, and the solved case of the answer is saved in `cases\`.

## Addresses: how to point at a value

### Aspen Plus

Use the path from the Variable Explorer (ribbon: Customize > Variable Explorer). Put it in single
quotes so the backslashes are kept as they are:

```toml
path = '\Data\Blocks\STRIPPER\Input\QN'                    # an input you type in
path = '\Data\Blocks\STRIPPER\Output\REB_DUTY'             # a result
path = '\Data\Streams\FLUEGAS\Output\TEMP_OUT\MIXED'       # stream temperature
path = '\Data\Streams\CO2\Output\MOLEFLOW\MIXED\CO2'       # component molar flow
```

Values come in the units of the file, and the log prints that unit next to every value
(for example `[kJ/hr]`), so you can set `scale` correctly.

### HYSYS

| Address | Meaning |
| --- | --- |
| `stream:Flue Gas.Temperature[C]` | stream property in the unit you name (Temperature, Pressure, MassFlow, MolarFlow, VapourFraction) |
| `stream:Flue Gas.massfrac:CO2` | mass fraction of a component (`molefrac:` for mole fraction) |
| `stream:Flue Gas.compmassflow:CO2[kg/h]` | mass flow of one component |
| `energy:QR[kW]` | energy stream heat flow |
| `spec:Stripper/Duty` | column specification: sets the goal, reads the current value (HYSYS SI units: kW, kgmole/s) |
| `column:Stripper.converged` | 1 if the column converged, otherwise 0 |
| `column:Stripper.reflux_ratio` | reflux ratio |
| `cell:CO2 Capture Dashboard!B3` | a spreadsheet cell |
| `op:E-101.ProductTemperature[C]` | any unit operation: heaters, coolers, pumps, compressors, valves, reactors. Common properties: `Duty`, `PressureDrop`, `DeltaP`, `Energy`, `ProductPressure`, `ProductTemperature`, `AdiabaticEfficiency` |

`python -m simauto inspect hysys <case>` prints every stream, operation (with its type), column spec
and component name. HYSYS only lets you set values that are specified in the case (shown in blue in
HYSYS). `new` writes only those as inputs, so the job file never offers a value HYSYS would refuse.

## How the code is organised

Read the files in this order. Each one starts with a comment that explains what it does and why.

1. `simauto/runner.py`: the whole procedure from job file to results table. Start here.
2. `simauto/aspen_plus.py`: open, set, run, read and save in Aspen Plus, and how a failed run is detected.
3. `simauto/hysys.py`: the same for HYSYS, and how the short addresses become HYSYS calls.
4. `simauto/checks.py`: each check and what PASS or FAIL means.
5. `simauto/expressions.py`: the safe formula evaluator.
6. `simauto/newjob.py`: how `new` finds the inputs and results of any case.
7. `simauto/__main__.py`: the command line.

## How failure is detected

- **Aspen Plus.** After a run, the run summary must show `UOSSTAT = 0` (all unit operations clean)
  and `CVSTAT = 0` (all convergence loops converged). If not, the run is marked FAIL and the tool
  also tries to name the block with the error from its status flag. That naming has not been tested on
  a failed V15 run yet, so check the Aspen Plus Control Panel for the full message.
  A run that goes past `timeout_s` is stopped and marked FAIL.
- **HYSYS.** The tool waits until the solver is idle, then asks every column whether it converged.
  Empty values (HYSYS shows `<empty>` and returns -32767 internally) become empty results, never
  numbers, and the "results present" check fails.
- **Both.** Inputs are read back after setting, and every check in the job file runs on every scenario.

## Good habits

- Run `check` after every edit of the job file.
- Keep a `[reference]` for the base case of every model you maintain, and run the job after any change
  to the model or after a software update.
- Start goal seeks from two values that bracket the target.
- Close the case in the GUI if you edit the same file there. The tool works on a copy, but HYSYS can't
  open two cases with the same name at once.
- Save your own open work before a run. The tool opens its cases next to yours in HYSYS and never
  hides or closes your windows. Aspen Plus runs in its own separate process. Even so, a crashing
  simulator takes all its open windows with it.

## Limits

- Tested on V15 of both programs. Other versions use the same COM interfaces. Run `check` first.
- `new` knows the usual inputs of the common Aspen Plus blocks (Heater, Flash, reactors, Pump, Compr,
  Valve, RadFrac, DSTWU, HeatX, Mixer, FSplit). For other block types, or for a value it did not list,
  copy the path from the Variable Explorer into the job file yourself.
- The MEA case files are modified copies of AspenTech's own example cases, so they are not in this
  repository. `mea_*.toml` show a complete, tested job: point their `case` line to your own copy.
  The cumene and ammonia jobs (`any_process_*.toml`) point to the samples installed with Aspen V15
  and run as they are.
- One input per goal seek. For two targets at once, use a design spec in Aspen Plus or an Adjust in HYSYS.
- Python cannot click OK on a pop-up window in HYSYS. If a run seems stuck, look at the HYSYS window.
- Aspen Plus example note: the MEA case fixes the free-MEA fraction in its makeup block, so the
  solvent strength drifts as the duty changes. Capture therefore barely moves with duty in this file
  (about 89.8 % at 160 MW and 90.2 % at 180 MW). A 0.05 % capture tolerance then spans about 1 MW of
  duty, and the goal seek lands at 170.8 MW instead of the 169.6 MW found with the solvent strength
  held at 30 wt%. For a clean study, add the makeup fraction as a second input and correct it per run,
  or use a design spec in Aspen Plus.

## Licence

MIT: free to use, change and share, including at work, with no warranty. See `LICENSE`.
Aspen Plus and Aspen HYSYS are products of AspenTech. You need your own licence to run them. This
project is not affiliated with AspenTech.
