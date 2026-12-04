# MOSAIC synthesis campaign

`campaign.py` runs reproducible Design Compiler sweeps and collects timing,
power, and area into one data set. It uses the same `make synth` flow as an
individual design, including the selected technology setup and constraints.

## Campaign matrix

The default plan contains 177 cases.

| Scope | Cases | Method |
|---|---:|---|
| BCT | 29 | One parameter at a time |
| VCT | 27 | One parameter at a time |
| SFT | 26 | One parameter at a time |
| MST | 20 | One parameter at a time |
| CPT | 30 | One parameter at a time |
| Arrays | 45 | Five application profiles at nine square sizes |

The array dimensions are `2`, `3`, `4`, `5`, `6`, `8`, `10`, `12`, and `16`.
The profiles are `balanced`, `ai`, `scientific`, `dsp_streaming`, and `control`.
These profiles define architecture mixes and tile parameters. They do not
replace workload mapping or activity-based application measurements.

Some nominally independent parameters constrain another geometry parameter.
Those cases record a companion override in `plan.json`. BCT widths below 32
bits use a multiplier operand equal to half the data width, and a CPT predicate
width follows its predicate lane count.

## Plan first

Generate and validate every case without checking out a DC license:

```sh
make synth-campaign-plan
```

For a small trial campaign:

```sh
python3 flows/synth/campaign.py plan \
  --families bct,array \
  --applications ai \
  --sizes 2,4 \
  --output build/synth/campaign-smoke
```

`--case-pattern` accepts shell-style case IDs, such as
`tile-bct-data-width-*` or `array-ai-*`.

## Run synthesis

The technology file must set `target_library` and `link_library` for Design
Compiler. Site-specific setup remains optional.

```sh
make synth-campaign \
  TECH_SETUP_TCL=/path/to/technology.tcl \
  DC_SETUP_TCL=/path/to/dc_setup.tcl
```

The default is one active DC process. Increase concurrency only when the
license server and machine capacity permit it:

```sh
make synth-campaign \
  TECH_SETUP_TCL=/path/to/technology.tcl \
  SYNTH_CAMPAIGN_JOBS=2 \
  SYNTH_CPUS=4
```

Successful cases are resumed automatically. The resume identity covers the
case architecture, RTL source tree, technology and DC setup files, constraints,
clock period, and DC executable. A mismatch is marked `stale` and rerun. Use
`--force` through `SYNTH_CAMPAIGN_ARGS` to rerun an otherwise matching case. A
filtered campaign should use a separate output directory so its plan does not
replace the complete plan.

## Four-state guards and PRESTO

PRESTO reports `ELAB-310` for comparisons such as `^signals !== 1'bx`.
Those comparisons can be folded to false during elaboration, changing functional
logic such as reset qualification, metadata admission and sticky error reporting.
The runtime guards instead use `(^signals === 1'b0 || ^signals === 1'b1)`.
For binary inputs this is true; if any input contains X/Z it is false, preserving
four-state simulation diagnostics. Unknown values are still errors in PyUVM.

`make rtl-presto-unknown-check` audits the RTL tree and checked-in generated RTL.
`make synth` also audits its selected source files before clearing the previous
handoff or starting DC, so
an old exported bundle fails promptly. `make rtl-presto-unknown-test` includes an
exhaustive 256-vector check of the replacement's four-state behavior with Icarus.
These checks do not replace gate equivalence or licensed DC/VCS verification.

Thesis bundles are immutable. After fixing RTL, rerun `make thesis-run` for the
selected scenarios to export and verify a new bundle, then run `make thesis-power`
with the same filters. An old bundle or mapped netlist still contains the original
guards and needs new synthesis; rerunning only PyUVM cannot repair that logic.

## Bottom-up synthesis on memory-limited hosts

Use `SYNTH_MODE=bottom-up` with `make synth`, `make synth-campaign`, or
`make thesis-power`. The default remains `top-down` for existing workflows.

```sh
make thesis-power \
  SYNTH_MODE=bottom-up SYNTH_CPUS=1 \
  THESIS_TOOL_TIMEOUT=300 \
  THESIS_ARGS='--experiment E3 --variant M --case axpy_8'
```

Retain the usual technology setup, cell models and thesis power configuration.
The architecture, tile parameters and RTL sources are unchanged by this option.
The flow follows the bottom-up strategy described in the
[Synopsys Design Compiler user guide](https://studylib.net/doc/27956669/design-compiler%C2%AE-user-guide-version-v-2023.12--december-2023).

The planner analyzes/elaborates the original top once, without mapping it or
uniquifying the entire cluster. It exports each distinct direct hierarchical
reference with its elaborated parameter values and descendant designs. A second
DDC contains just the top and its connections, without generic subdesigns.

Each reference is mapped sequentially in a fresh DC process. Repeated instances
of the same elaborated reference share that mapped implementation; different
parameter specializations remain separate. Internal design names receive a
partition prefix, including synthesized helper designs, to prevent collisions
between independent DDCs. The integration process loads only the top-only DDC
and mapped partitions, protects their instances/references, and maps the glue.
Link, design, interface-preservation and unmapped-cell checks guard the handoff.

`DC_SHELL` selects the installed launcher, either by name on `PATH` or by path.
The controller makes that path absolute for the separate working directories,
while preserving symbolic links. It must invoke the `dc_shell` entry point:
calling a shared vendor dispatcher by its resolved filename can fail before DC
starts, with an error such as `The script is not supported.`

Technology setup runs from the common `SYNTH_BUILD` directory, matching the
top-down flow's working-directory contract. Site scripts receive the same
`PROJECT_HOME` (repository), `PROJECT_HOME_SYN` (common build), `DESIGN_NAME`,
`TOP_MODULE` and `RTL_FILES` variables as `run.tcl`, including templates that
construct `search_path` from `$PROJECT_HOME_SYN` and `$ADDITIONAL_SEARCH_PATH`.
Pass `DC_SETUP_TCL` explicitly when that template applies the technology file's
`TARGET_LIBRARY_FILES` / `ADDITIONAL_SEARCH_PATH` variables; it is optional and
is not discovered from a filename. The log prints both configured setup paths.
The controller retains separate
stage working directories for DC's generated files. Before leaving the common
directory, each stage makes `search_path` entries absolute, resolves every
target library through DC's ordered search, updates matching `link_library`
entries and loads the target `.db` files with `read_db`. Missing, unreadable or
rejected target libraries stop the planner before RTL analysis/elaboration.
The stage's `dc.log` records the setup files, directory, search path, resolved
targets and library-loading results.

Loading a technology library can print `Loaded 0 designs` and return an empty
design list. The preflight checks DC's loaded library collection with the
file-qualified `get_libs` query and checks the native error count instead of
interpreting that design list as a Boolean. An already loaded library is valid;
its logical name need not match its `.db` filename. A different loaded library
cannot substitute for the requested file, and native load errors remain fatal.

Errors such as `Could not read ... target libraries` / `OPT-1312` require the
configured private `.db` files to be accessible on the licensed server. Keep
their paths in the site's setup; the repository does not need their contents.
Prefer absolute library filenames or add their absolute directory to the
existing `search_path`, without changing the selected libraries/corner:

```tcl
# In the private TECH_SETUP_TCL or DC_SETUP_TCL; replace with the actual directory.
set_app_var search_path [concat [list /absolute/private/library/db] $search_path]
```

DC's `which library_name.db` command checks where a configured filename is
found. A file that is found but rejected by `read_db` needs a valid, readable
DC-compatible database; changing the search path alone cannot repair it.

This profile uses one compile pass with clock gating, preserved hierarchy and
disabled boundary optimization. It omits retiming and the separate incremental
pass. `SYNTH_COMPILE_ARGS=-no_autoungroup` remains accepted; options that contradict
the partition contract (`-retime`, `-incremental`, `-top`, `-check_only`,
`-ungroup_all`) fail explicitly. This changes the optimization strategy, so area
and timing can differ from the top-down flow. Compare variants under the same
strategy and options. The synthesis campaign's resume identity and thesis
operating-point records include the selected profile.

`flows/synth/block_constraints.tcl` gives each generated synchronous block a
standalone budget at `SYNTH_CLOCK_PERIOD`. Clock inputs named `clk`/`clock`,
including names such as `i_clk` and `i_cfg_clk`, are treated as sources of the
same cluster clock; clockless blocks use a virtual clock. These are initial
interface budgets, not a promise of top-level timing closure. For different
clock relationships or refined interface budgets, supply
`SYNTH_BLOCK_CONSTRAINTS=/server/constraints/blocks.tcl`. That file receives
`BLOCK_REFERENCE`, `BLOCK_INSTANCES`, `BLOCK_CLOCK_PORTS` and `CLOCK_PERIOD`.
Block clocks/budgets are removed from the mapped handoff after saving their
constrained reports/DDC; integration applies `SYNTH_CONSTRAINTS` in the actual
top environment. Gate verification and PrimeTime timing checks remain required.

The build contains `hierarchical/plan/plan.json`, generic partition DDCs,
`hierarchical/pNNNN/` logs, constraints and mapped DDCs, and an integration log
under `hierarchical/assemble/`. Each stage records its actual DC PID, command,
exit status and elapsed time. `hierarchical/synthesis.json` is written only
after every stage succeeds and the RTL, flow/setup scripts and mapped-DDC
hashes remain unchanged.
The usual `netlist/<top>_syn.v`, `.sdc`, `.sdf` and `db/<top>.ddc` files remain
the downstream handoff. A failed new invocation cannot reuse stale outputs.
Partition reuse is limited to identical references within that invocation;
ordinary `make synth` invocations rebuild them so changed inputs cannot be
silently reused. The explicit integration recovery below is the exception.

This reduces the scope of each mapping optimization, but planning still needs
to elaborate the CGRA and integration still loads its mapped netlist. A single
large partition can also exceed available memory. DC is not available locally;
the checks below use a process-based Tcl fixture and do not establish memory
use, PPA or gate equivalence on the licensed server:

```sh
make synth-bottom-up-test
```

## Recovering a failed top integration

If all `block N/N` stages exit with zero but `top integration` fails, keep the
entire original build. Do not run `make synth` or `synth-clean` against it: normal
synthesis cleans `hierarchical/`, including the expensive mapped partitions.
The dedicated recovery targets bypass that cleanup and never rerun planning
or partition mapping:

```sh
# Run from the repository root. Select the original failed thesis attempt.
attempt=$(find build/thesis/power/E3 -type d -name attempt-9tsfhvr9 -print -quit)
test -n "$attempt" || { echo 'Original attempt not found' >&2; exit 1; }

# Validate saved inputs and every completed partition without launching DC.
make synth-check-integration SYNTH_BUILD="$attempt/synth"

# Start a new integration process using those partitions.
make synth-retry-integration SYNTH_BUILD="$attempt/synth"
```

For other attempts, replace the attempt name or supply its synthesis build path
directly. Recovery restores the original launcher, DC arguments, top, clock,
compile options, technology setup and common setup directory from
`hierarchical/request.json`; current Make overrides do not change that contract.
Keep the original source, flow and setup files at their recorded paths. A host
with more memory can use the same shared filesystem paths and tool installation.
Shell environment variables used by private setup scripts, included setup files
and the technology databases themselves must also remain consistent; older
requests did not fingerprint those dependencies.

Recovery checks the original recorded input hashes, the partition plan and
the successful stage records/jobs, and rejects an unfinished original
integration. It fingerprints the consumed DDCs before and after the retry.
When an original completed `synthesis.json` exists, its mapped-DDC hashes are
also required. Failed older attempts have no completion-time DDC hashes:
recovery records their current contents as a new baseline and cannot establish
whether those files were modified before recovery. Keep these checkpoints
untouched. The default top SDC is likewise added to the recovery baseline if
the original request did not fingerprint it.

Every retry prints its new output directory under
`<original-build>/hierarchical/integration-retries/attempt-*/`. It contains:

- `assemble/dc.log` and `assemble/status.json`: the new integration log and DC PID.
- `recovery.json`: checkpoint fingerprints, original build and recovery outcome.
- `hierarchical/synthesis.json`: successful native checks and output fingerprints.
- `netlist/<top>_syn.v`, `.sdc`, `.sdf`, and `db/<top>.ddc`: the recovered handoff.

Failed retries retain their diagnostics and do not publish partial handoffs.
The original attempt remains unchanged. Recovery still loads the complete
mapped design and applies the existing native link, instance, design and
unmapped-cell checks before exporting. It does not reduce the integration's
memory requirement or guarantee that `OPT-1603` will disappear. Increasing
`THESIS_TOOL_TIMEOUT` only affects tool version queries, not DC's memory budget.
For a repeated memory failure, inspect the operation immediately before it in
the original log, and make sufficient memory available before retrying:

```sh
grep -n -B 60 -m 1 'OPT-1603' "$attempt/synth/hierarchical/assemble/dc.log"
```

After a successful recovery, use the existing external-handoff mechanism to
continue `thesis-power` without starting synthesis again. Add the recovered
paths to your private `THESIS_POWER_CONFIG` TOML, indexed by the **full current
build ID** in the selected run's `summary.json` (not its scenario ID or an old
build ID):

```toml
[netlists."FULL_BUILD_ID_FROM_THE_SELECTED_SUMMARY"]
netlist = "/absolute/path/to/integration-retries/attempt-NEW/netlist/cluster_syn.v"
sdc = "/absolute/path/to/integration-retries/attempt-NEW/netlist/cluster.sdc"
sdf = "/absolute/path/to/integration-retries/attempt-NEW/netlist/cluster.sdf"
```

Retain the original operating point and cell model configuration. Then run:

```sh
make thesis-power THESIS_POWER_CONFIG=/absolute/path/to/site-power.toml \
  THESIS_TOOL_TIMEOUT=300 \
  THESIS_ARGS='--experiment E3 --variant M --case axpy_8'
```

The command must print `Using external handoff` before gate verification. This
continues gate PyUVM, activity capture and PrimeTime analysis; integration
alone does not produce measured workload power or energy. Without extracted
post-route parasitics, the resulting power remains a mapped-netlist estimate.

## Outputs

The default output root is `build/synth/campaign`:

```text
plan.json                 validated case matrix
flavors/*.toml            complete array architecture inputs
bundles/                  immutable generated array RTL
runs/<case>/run.log       Design Compiler console log
runs/<case>/reports/      native DC reports
runs/<case>/result.json   result for one case
results.json              complete structured result set
results.csv               analysis-friendly flat table
summary.md                status and PPA ranges by family or profile
```

Reparse reports without rerunning synthesis:

```sh
make synth-campaign-collect
```

Area and timing retain the target library units. Power is normalized to watts.
The synthesis power report is vectorless unless the technology setup provides
switching activity. Use the gate simulation and PrimePower flow for
activity-based signoff power.

## Checks

The checks validate the 177-case matrix, all generated application flavors,
dependent parameter overrides, report parsing, power unit conversion, bundle
generation, and orchestration through a fake synthesis command:

```sh
make synth-campaign-test
```
