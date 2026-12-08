# Thesis experiments

Reproducible campaign for
[`doc/tesis-pruebas-y-resultados.md`](../../doc/tesis-pruebas-y-resultados.md).
The first acceptance levels are real kernels on the **Configurable 4×4 flat
grid**, then selective native power transitions with a portable supply model.
The inventory retains the prerequisites of every E1–E10 quantitative comparison.
A planned experiment is not a measured result.

See [Pruebas, resultados y límites](PRUEBAS.md) for the detailed Spanish
protocol, every experiment's scope, the supplied VCS results, local validation
and the commands/files needed to finish server validation.

| Experiment | Implemented scope / pending evidence |
| --- | --- |
| E0 | H/M native AXPY, dot, FIR and strided copy, full/tail inputs, SRAM guards and backpressure |
| D0 | Two domains plus two executable grouping criteria, copy/AXPY, offline scheduling, pending-work rejection and drain |
| E1 | Integrated H0/H1/M0/M1 on identical AXPY work; paired activity changes and H/M interaction; energy pending |
| E2 | 24 full-grid ablations across three activity patterns; independent body controls; gate/energy validation pending |
| E3 | Full/partial vector functional runs; energy per output pending |
| E4 | Measured addresses/bank access patterns with identical copy volume; energy pending |
| E5 | Executed short/detour routes for the same work; energy pending |
| E6 | Body counter update control checked against actual retirements; shell/SRAM counters stay enabled |
| E7 | Three verified repetitions with compute-context reload or residency; phase energy pending |
| E8 | Two-route RTL profiling, frozen model and independent replay of both choices; calibrated/gate mapper pending |
| E9 | Six-composition, four-kernel RTL/model procedure with integrated profile 1 and frozen selection; physical characterization pending |
| E10 | External comparison recipe; versioned external implementation and comparable conditions pending |

Use the existing Python 3.12 environment (`make setup`). Simulation defaults to
VCS with cocotb and PyUVM; it does not run synthesis, lint or formal checks:

```sh
make thesis-test
make thesis-plan
make thesis-run
make thesis-report

# Restrict diagnosis or select other functional comparisons.
make thesis-run THESIS_ARGS='--experiment E0 --variant M --case axpy_9'
make thesis-run THESIS_ARGS='--experiment D0'
make thesis-run THESIS_ARGS='--experiment E4 --experiment E5 --experiment E6 --experiment E7'
```

Both Make and the direct thesis CLI default to VCS. The existing `VCS_HOME`
variable supplies the installation root; `$VCS_HOME/bin/vcs` is used without
requiring that directory on `PATH`:

```sh
export VCS_HOME=/server/synopsys/vcs
make thesis-run
```

Directory precedence is `--sim-bin-dir`, `VCS_BIN_DIR`, `$VCS_HOME/bin`, then
`PATH`. Make also derives `VCS_BIN_DIR` from `VCS_HOME` for the other simulation
targets. The shared Python regression utilities use the same resolution for
discovery, version queries and simulation, and Make forwards
`COMPILE_ARGS`/`SIM_ARGS`. CLI equivalents are `--compile-args=...` and
`--sim-args=...`. An explicitly selected `SIM=icarus` uses `ICARUS_BIN_DIR` or
`PATH` and ignores the VCS variables. There is no automatic simulator fallback.

If a simulator is missing or its version query times out, the terminal prints
`BLOCKED` with the cause and the case-summary directory. The same reason is
retained in `runs/<experiment>/<case>/summary.json` and the generated report;
Make's final `Error 1` means the campaign did not complete successfully.

`THESIS_BUILD` defaults to `build/thesis`. `thesis-plan` writes hardware
descriptors, fixed numerical inputs and E0–E10 requirements to `plan.json`; it
does not claim elaboration or execution. `campaign.toml` versions the matrix,
seed and characterization/reserved sizes before tuning. Dot/FIR use native compute
and SRAM for products and partial sums. Python supplies the input images and the
independent output oracle, not computed kernel results.

## Collecting data for the thesis before synthesis

Export existing scenarios without launching a simulator, Design Compiler or
PrimeTime. For the E0 campaign already run on the server:

```sh
make thesis-export THESIS_BUILD=build/thesis-e0
```

The command revalidates functional artifacts with the same checks as
`thesis-report`, then creates a separate `publication/export-*/` snapshot.
`THESIS_EXPORT=/path/to/exports` changes the parent directory. The terminal
prints the exact snapshot and report paths. Missing or invalid evidence remains
visible with its status and reason; a successful export does not mean every
experiment passed. An empty source directory is an error.

To execute all currently implemented functional experiments and export them,
use a separate results directory:

```sh
make thesis-rtl SIM=vcs THESIS_BUILD=build/thesis-rtl
```

This requests **148 functional scenarios** with the default matrix: 28 E0,
eight D0, four integrated E1, 24 integrated E2, ten E3–E7,
four E8 profiling/replay runs and 70 E9 characterization/profiling/replay runs.
E10 adds a pending record because its external implementation is unavailable.
It uses the existing `VCS_HOME`/`VCS_BIN_DIR` configuration without synthesis or
physical power analysis. Integrated E1/E2 have `scope=full_cgra`; the auxiliary
common-cell harness is available with `--component-activity`. E8/E9 use
`selection_scope=FUNCTIONAL_RTL_MODEL`. Passing these scenarios establishes the
implemented functional contrasts; physical energy comparisons remain pending.
The export identifies the recorded simulator and release explicitly. Existing
Icarus data remains labeled Icarus; exporting cannot turn it into VCS evidence.
If a scenario fails, `thesis-rtl` still exports available records and returns a
failure status. The report preserves that failure instead of inventing values.
Their prerequisites remain in the exported coverage table. `THESIS_RTL_ARGS`
can restrict the functional run, for example
`THESIS_RTL_ARGS='--experiment E0 --variant M'`. Export existing data directly
with `thesis-export` whenever execution does not need to be repeated.

| Export | Contents |
| --- | --- |
| `README.md` | Spanish presentation notes, valid E0 H/M comparisons, formulas and coverage |
| `results-all.csv` | All recorded metrics, with nested bank/tile counters expanded into columns |
| `records.json` | Validated metrics, phase windows, controls, numerical contract and recorded provenance |
| `tables/*.csv`, `tables/*.tex` | Functional, memory, activity, configuration, domains, measured power, estimates, E0 comparison and coverage tables |
| `estimates/` | Cost model, estimator implementation and per-tile resource inventory |
| `artifacts.csv` | Original paths, snapshot paths, expected/current SHA-256 and missing/changed files |
| `evidence/` | Original summaries, functional results, traces, simulator logs/XML/identity and generated bundle metadata |
| `manifest.json` | SHA-256 of each exported file, scenario count and original campaign location |

The export copies shared files once by content hash and keeps original summary
bytes, including original tool paths and power blockers. Large netlists, SAIFs,
RTL bundles and technology libraries stay in their original locations; copied
power-evidence records retain their references. Preserve the original build
for full physical-analysis reproducibility. Do not relocate it before exporting:
the collector validates the paths recorded by the run.

CSV/JSON values retain machine precision and SI units. LaTeX uses a plain
`tabular` and six significant digits for display. Select columns or wrap wide
tables to fit the thesis layout. `report_path` links every table row to its
original scenario; `artifacts.csv` locates the corresponding copied evidence.

Functional publication metrics include cycles, verified outputs, committed
bytes, transfers, memory waits/conflicts, route hops, active/masked lanes,
per-bank accesses, body counters, configuration/reuse counts and available
domain-transition counts. No absent counter is replaced by zero. Derived fields:

- `rtl_kernel_time_s` and `rtl_configuration_time_s`: sums of recorded phase
  segment durations at the test's clock period, excluding gaps between segments.
- `cycles_per_output` and `outputs_per_cycle`: kernel cycles and useful verified
  outputs divided in the indicated direction; these include executor overhead.
- `lane_occupancy_pct`: active / (active + masked) lane slots counted by the
  executor, multiplied by 100. This is not temporal utilization of all tile FUs.
- E0 `cycle_speedup`: H cycles / M cycles; `cycle_reduction_pct`:
  `100 * (H cycles - M cycles) / H cycles`. Pairs require equal inputs, controls,
  numerical contract, geometry, simulator and release, reference period, useful output count
  and recorded verification provenance. Incomplete/incompatible pairs are
  exported as `EXCLUDED`, with their reason.

Reference-period RTL times do not establish timing closure or maximum frequency.
Power and energy cells stay empty until matching physical-analysis evidence
passes validation. D0 uses a modeled supply peer; its transitions alone do not
establish transistor-level leakage or energy savings.

## Architectural estimates without synthesis

`thesis-export`, `thesis-estimate` and the final step of `thesis-rtl` also write
`tables/estimates.csv` and `.tex`. They use accepted functional records and the
resolved hardware manifest, without VCS reruns, DC, Liberty parsers or PrimeTime:

```sh
# Existing VCS data only; no simulation or synthesis is started.
make thesis-estimate THESIS_BUILD=build/thesis-vcs

# Use a private, technology-specific cost model instead of the reference model.
cp experiments/thesis/estimate.example.toml /path/to/site-costs.toml
make thesis-export THESIS_BUILD=build/thesis-vcs \
  THESIS_ESTIMATE_MODEL=/path/to/site-costs.toml

# Optional: export measured evidence without any architectural model.
make thesis-export THESIS_BUILD=build/thesis-vcs THESIS_ESTIMATE_MODEL=
```

`--jobs N` runs independent native batches concurrently (1–8; default 1 to
respect simulator license limits). Characterization finishes and selection is
frozen before any reserved E9 input is executed. For local Icarus validation,
`THESIS_RTL_ARGS='--all --jobs 3'` reduces wall time without changing stimulus,
candidate budgets or numerical work. Cache publication and summary writes are
atomic; every reused hardware bundle is checked against its hashes.

Standalone PDF/SVG figures can be generated from an exported `records.json`
using a Python environment with matplotlib:

```sh
python3 tools/thesis_functional_figures.py \
  build/thesis-funcional/publication/export-ID/records.json \
  --output build/thesis-funcional/figures
```

The script identifies its input and generated files in a manifest. It plots
observed cycles and activity; it does not turn missing power evidence into zero
energy. The output is separate from the immutable publication snapshot.
Use a fresh figure directory for each snapshot. Incomplete E1/E2 comparisons
are recorded as skipped rather than drawn with zero-valued missing bars.

Audit copied evidence without the original server paths or EDA tools:

```sh
.venv/bin/python tools/audit_thesis_publication.py \
  build/thesis-funcional/publication/export-ID --require-complete \
  --output build/thesis-funcional/portable-audit.json \
  --utilization-csv build/thesis-funcional/observed-utilization.csv
```

`--require-complete` requires the new 148-case matrix plus pending E10; omit it
for older or partial exports. The audit checks snapshot hashes, XML, independent
integer outputs, packet conservation, phase windows and activity counters. It
also rejects deliberately altered activity totals in memory, recomputes frozen
composition scores, and reports per-case ratios and observed lane masks. Mapped
tiles and retired packets per cycle are distinct from temporal FU utilization.
The export copies bundle metadata; it is not an archive of every RTL source or
of a mapped implementation.

**The shipped model is hypothetical and uncalibrated.** Its unit reference
coefficients do not characterize TSMC65 or any other PDK. The output status is
always `UNVALIDATED_MODEL_ESTIMATE`, including when a user supplies their own
coefficients; a label in a TOML file is not independent validation. Do not cite
the reference µm²/W/J as predictions for the actual chip. Calibrate coefficients
against documented cell data or independently characterized blocks, record that
source in the TOML, and discuss residual model error in the thesis. Architectural
estimates and physical results remain in separate tables, with different names;
model values never fill missing `average_power_w` or change `energy_status`.

The inventory covers all BCT/VCT/MST tiles, including idle FUs, context words,
shell data buffers, register files, approximate pipelines/queues, arithmetic and
shared scratchpad storage. FU enables, operand widths, lane counts and storage
depths influence the inventory. Control, protocol and network logic not explicitly
inventoried use visible residual GE budgets. This is not an HDL/elaborated cell
count: parameter-dependent sharing, optimization and protection details require
calibration. SFT/CPT or unknown classes return `UNAVAILABLE`, not zero area.

The reference scratchpad is flop-backed; `memory_ge_per_bit` is not a compiled
SRAM area. Change its model before making comparisons with macro-based memory.
Area in gate equivalents (GE) is the weighted resource sum; µm² equals GE times
the supplied NAND2-equivalent cell area. This excludes placement utilization,
floorplan, pads and physical interconnect, so it is not core/die area.

Dynamic power uses `alpha * C * V² * f`, plus an independent storage-clock term
and a supplied leakage cost per GE. Here alpha denotes effective **0→1 charging
activity** per reference cycle, not total transition count; this convention has
no additional 1/2 factor. See the [Berkeley digital-design power lecture](https://www-inst.eecs.berkeley.edu/~eecs151/fa24/static/lectures/lec13.pdf)
for the switching model. Frequency comes from the test period, voltage from the
TOML, and effective capacitance/leakage from explicit technology assumptions.
Reference clocks are assumed ungated. No transistor-level power-off savings,
glitches, short-circuit power, physical clock tree or routing parasitics are
claimed. In particular, RTL transfer counts are **not** gate switching activity.
The default alpha sweep is a sensitivity exercise, not a confidence interval or
a measured uncertainty range. It cannot substantiate E1/E2/E8/E9/E10 conclusions
or quantify monitor/power-gating savings.

Estimated energy is modeled power times each validated RTL phase duration;
configuration and repeated kernel segments exclude their gaps. For a fixed
composition/clock/model, this model gives the same average power for different
workloads; differing durations give different energy. It is not a per-kernel
switching model. `estimates/model.toml`, `estimate.py` and `resources.json` preserve
the exact assumptions, implementation and per-component accounting. The export
manifest hashes all of them.

## Persistent synthesis reuse

`thesis-power` now consults `THESIS_SYNTH_CACHE` (default
`build/cache/thesis-synth`) before compiling each hardware design. The index is
shared across cases, experiments and `THESIS_BUILD` directories. A completed
handoff is registered **before gate simulation**, so a later PyUVM, SAIF or
PrimeTime failure does not discard successful synthesis.

Each lookup runs a short DC setup/library-resolution probe, without RTL analysis
or compile. It hashes ordered RTL, headers, the synthesis recipe/flow, constraints,
DC release/options, private setup files and the actual resolved mapping/link/
synthetic libraries. Nested `source` files are tracked during the probe. Local
Tcl/SDC companions and standard DC startup files are also fingerprinted. Selected
environment values are hashed, not stored, to detect private setup changes.
Unrelated workload, PyUVM, export and power-model changes do not enter the key.
Native tools must still be available; reuse does not bypass their preflight.

Additional inputs read by arbitrary site commands outside these setup/constraint
trees, or by startup scripts before the probe is installed, must be declared:

```sh
make thesis-power \
  THESIS_SYNTH_CACHE_INPUTS='/private/site/extra-corners.tcl /private/site/memory.db' \
  THESIS_ARGS='--experiment E3 --variant M --case axpy_8'
```

Keep the same synthesis options to reuse the same mapping strategy. The terminal
prints `Synthesis cache HIT` or `MISS`; `synth/cache-request.json` and
`synth/cache-use.json` record the decision. Cache hits verify output content
hashes; missing or changed netlist/SDC/SDF/manifests cause a miss. Per-key locking
prevents concurrent processes from compiling the same request, on filesystems
supporting advisory file locks. Failed or partial outputs never become hits.
The index references the original synthesis attempt; preserve that directory.
It does not copy multi-million-cell netlists into every test's directory.

```sh
# Force one new synthesis and replace the compatible index entry after success.
make thesis-power THESIS_FORCE_SYNTH=1 \
  THESIS_ARGS='--experiment E3 --variant M --case axpy_8'

# Disable persistent reuse for a custom site setup that the probe cannot load.
make thesis-power THESIS_SYNTH_CACHE= \
  THESIS_ARGS='--experiment E3 --variant M --case axpy_8'
```

Older attempts without this cache record are not silently adopted. To reuse an
existing successful synthesis, configure its matching `netlist`, `sdc` and `sdf`
under `[netlists."EXACT_BUILD_ID"]` in the site power TOML, as in
`power.example.toml`. If only the bottom-up integration failed, preserve the
mapped DDCs and use `make synth-check-integration` then
`make synth-retry-integration SYNTH_BUILD=/absolute/old/attempt/synth`; this
existing recovery flow validates the saved request and reruns integration only.
It does not rerun the mapped partitions. Incomplete mapping still needs synthesis.

## Hardware and packet contract

H contains 14 BCT and two MST; M contains ten BCT, four VCT and two MST. Memory is
eight banks × 32 words × eight bytes = 2048 bytes. MSTs occupy `(0, 1)` and
`(3, 2)`. Six candidates place two, four or six VCT by ascending/descending minimum
Manhattan distance to the MSTs, breaking ties by row then column. All remaining
positions are BCT.

Unlike the preliminary test, BCT payloads are explicitly **128 bits** so a packed
vector can traverse a BCT pass context. VCT uses `FU_PROFILE=2`, four eight-bit
lanes, 32-bit accumulators and the released `BYPASS_PROFILE=2` external accumulator
operand graph. Actual parameters and widths are recorded in `manifest.json`;
H and M use equal memory and link geometry.

The normal grid transports opaque metadata. An experiment-only wrapper adds
public per-packet metadata adapters, handshake observation and output stalls.
The test supplies the receiver's native metadata from its validated context or
MST descriptor, explicitly bridging context versions, vector format/masks and
MST identity/keep fields. It never changes payload data. Data narrowing checks
remain enabled; metadata width checks apply to the adapted record. No
hierarchical forces are used. Adapters and RTL are included in the export's
identity and must be included in any eventual gate-level comparison.
An experimental memory-request gate applies deterministic wait cycles on both
sides of ready/valid during backpressure cases, including local-copy traffic.

H executes signed scalar AXPY with the BCT MAC. M routes packed x through
MST → BCT pass → VCT and y through the other MST → VCT, then stores VCT MAC
results through the first MST. Native contexts are loaded, CRC-validated,
activated and started. Inputs are signed eight-bit; y/results are signed 32-bit
with wrap semantics. Full vectors and a one-lane tail are separate cases.
Copy uses a real MST local-copy descriptor with explicit strides. The complete
SRAM image, including sentinels outside the output, is compared independently.

The initial executor processes one packet group at a time with explicit route
updates. It proves the kernel and packet contract and includes orchestration
cycles; it is not an optimized mapper or a peak-throughput demonstration.
AXPY's useful/masked lane counts describe the scheduled masks and verified useful
work. E6 separately checks observed native retirement counters. E4's single-copy
schedule does not claim concurrent contention: zero observed conflicts remain
zero even when accesses concentrate in one bank.

E7 reloads the compute-context images while keeping the MST permissions and
service contexts resident. Selected images remain protected after completion;
the loader selects another validated slot before writing, then selects the new
image before rewriting the remaining slots. Both variants execute identical
per-packet route programming. All three repetitions are read back and verified,
and configuration segments/reuse counts remain separate from kernel segments.

## Domains and scheduler

Only D0 exports enable native `SUPPORT_POWER_OFF` for BCT/VCT. Normal editor
descriptors keep their existing behavior. `domains.json` records two domains:

* Available: configuration/wakeup shells, switches, SRAM, memory bridges, both
  MSTs and root control.
* Switchable: BCT/VCT private bodies, with native request, power-enable,
  isolation, power-good and isolation-acknowledgement boundaries.

The deterministic **offline** phase scheduler is compared with `always_on` on
the same hardware, inputs and placement. Copy completes with compute OFF. AXPY
sleeps, wakes and computes from external operands. An OFF request with accepted,
pending work must be rejected without losing data. Native OFF clears private
state; no retained RF/accumulator values are assumed. Configuration/wakeup stays
available. Supply/isolation acknowledgements are delayed three reference cycles.

This is **RTL simulation with a supply model**. It is not UPF simulation,
transistor power removal or measured energy savings. Retention and UPF-aware
integration remain separate pending evidence; `power_intent` stays `NOT_RUN`.

## Evidence and quantitative prerequisites

Each run retains its immutable bundle, inputs/schedule, configuration responses,
MST descriptors, expected/observed output, SRAM hashes, transfers, routes, power
transitions, simulation XML/log, phase windows and `summary.json`. Git revision,
verification-source hashes and simulator version identify dirty-worktree runs.
`thesis-report` regenerates CSV and Markdown from summaries, retaining failed and
blocked rows. Missing metrics stay `null`/empty, never zero.
Extraction rechecks native MST identity/format/keep records against submitted
descriptors, compute context/version tags across adapters, and complete ordered
payloads along the mapped edges. A metadata adapter cannot conceal a malformed
producer record in the accepted report.
Domain reports also regenerate inspectable SVG timelines from the transition
trace. D0 executes the resource/proximity and simultaneous-dependency grouping
rules separately. Both retain the same 14 compute tiles in two groups of seven;
only groups needed by the mapped computation wake. Saved routes identify group
crossings. Their energy and UPF evaluation remain pending.

Kernel windows start after initial provisioning/configuration and end after the
last store completion and drain. Context loads and every dynamic route load have
separate configuration segments, excluded from execution. Runtime control
overhead remains in execution; host readback and simulator
wall time are excluded. Reset/configuration are not silently called kernel time.

`results.py` consumes the existing `flows/power/summarize.py` schema. It requires
finite SI quantities, useful outputs, nonzero annotation and matching phase,
SAIF and power-summary durations. Relative results require matching inputs,
numerical contracts and operating point. M1* selection requires all six candidates
and complete characterization, then applies equal-weight mean energy ratios,
time ratios, VCT count and near-placement tie breaks.

## Measure power and energy on the licensed server

`make thesis-run` produces functional evidence. Its empty energy fields and
`energy_status=BLOCKED` mean that no validated gate measurement is attached.
Use the separate `thesis-power` target to measure existing passing scenarios;
there is no need to repeat the RTL campaign first. VCS, Design Compiler and
PrimeTime PX/PrimePower must be available on the server.

Copy [`power.example.toml`](power.example.toml) to a local configuration file
and fill in the technology, library corner, voltage and memory implementation.
The reference clock is **10 ns**. These fields document the operating point;
the technology/setup scripts must actually select the matching libraries,
voltage and corner. Time values in a custom synthesis SDC must use the loaded
library's units. PrimeTime's reported clock is checked against 10 ns before
energy is accepted.

```sh
export VCS_HOME=/server/synopsys/vcs
make thesis-power \
  THESIS_POWER_CONFIG=/server/mosaic/thesis-power.toml \
  TECH_SETUP_TCL=/server/technology/dc_libraries.tcl \
  DC_SETUP_TCL=/server/technology/dc_setup.tcl \
  POWER_TECH_SETUP_TCL=/server/technology/pt_libraries.tcl \
  POWER_TOOL_SETUP_TCL=/server/technology/pt_setup.tcl \
  CELL_MODELS='/server/technology/standard_cells.v /server/technology/memory_macros.v' \
  THESIS_ARGS='--experiment E3 --variant M'
```

`DC_SETUP_TCL` and `POWER_TOOL_SETUP_TCL` are optional. The power-library setup
defaults to `TECH_SETUP_TCL` when `POWER_TECH_SETUP_TCL` is omitted. `CELL_MODELS`
contains **Verilog models of the mapped cells/macros**, not a synthesized copy
of the CGRA RTL. `DC_SHELL` and `POWER_SHELL` accept absolute executable paths
when `dc_shell` and `pt_shell` are absent from `PATH`. VCS uses the same
`VCS_HOME`/`VCS_BIN_DIR` resolution as the functional campaign. Existing compile
and runtime options are forwarded. Omit `THESIS_ARGS` to measure every recorded
scenario; experiment, variant and case filters select a subset.

`thesis-power` streams native tool output to the terminal and preserves it in
each stage's log. It prints the current case number, build, synthesis settings,
gate marker/replay stages, PyUVM phases and cycles, and PrimeTime segment windows.
Every **30 seconds**, even when the tool is quiet, a heartbeat reports the stage,
elapsed wall time, process ID, time since the last output and log path. A heartbeat
indicates the process is being awaited; functional and energy checks still decide
whether the case passes.

```sh
make thesis-power THESIS_PROGRESS_INTERVAL=10 \
  THESIS_ARGS='--experiment E3 --variant M'
```

Use `--quiet-tools` in `THESIS_ARGS` to retain tool output only in files while
keeping stage messages and heartbeats visible. The direct power CLI accepts
`--progress-interval 10`. The interval must be positive and finite; it does not
change the simulation clock or impose a runtime limit.

Each process prints its log path at startup: synthesis and PrimeTime use
`make.log`, gate runs use `simulation.log`, and version probes use
`vcs-version.log`, `primetime-version.log` or `dc-version.log`. Alongside each
log, `<log>.command.json` records the argument vector and `<log>.status.json`
records the latest state, timestamps, elapsed seconds, process ID, exit status
and last output excerpt. The status file is replaced atomically at launch, on
heartbeats and at exit; inspect it or follow the log from another terminal:

```sh
tail -f /path/printed/by/the/runner/synth/make.log
cat /path/printed/by/the/runner/synth/make.log.status.json
```

`EXITED` records process termination, including nonzero exit codes; it does not
mean the test passed. Timeouts and interruptions have separate status states.
Final case messages report validated energy or the blocking reason and elapsed
time, followed by the campaign's measured/blocked counts.

The power campaign allows **120 seconds per tool version query**. On a slow
server, increase that limit with `THESIS_TOOL_TIMEOUT=300` (direct power CLI:
`--tool-timeout 300`). This controls version discovery for VCS, PrimeTime and
DC; it does not limit synthesis, simulation or power-analysis runtime:

```sh
make thesis-power THESIS_TOOL_TIMEOUT=300 \
  THESIS_ARGS='--experiment E3 --variant M'
```

PrimeTime and DC version discovery use `-no_init -version` with closed standard
input. `-no_init` suppresses `.synopsys_pt.setup` or `.synopsys_dc.setup` startup
scripts for these metadata queries; actual analysis retains normal startup and
the configured technology and tool setup scripts. `POWER_ARGS` and `DC_ARGS`
are forwarded to their respective queries so site architecture/execution options
match the actual tool invocations. See the
[PrimeTime startup documentation](https://studylib.net/doc/28429532/primetime%C2%AE-user-guide-2022)
and [Design Compiler startup documentation](https://manuals.plus/m/6e730c6ba23cf87bcdeb34d1ebe5e57c9c8dce8dad16b8691773f0205bfd351b.pdf#page=39).
The terminal prints the probe directory under `build/thesis/power/tool-checks/`.
Its `primetime-version.log` retains the command and output even after a timeout;
`vcs-version.json` retains VCS output, exit status and the query command,
including failed queries. DC version diagnostics are
stored beside its synthesis log as `dc-version.log`. Failed queries also print
the last 1000 characters of tool output directly in the terminal and case reason.
If increasing the timeout
does not resolve startup, inspect these logs and check the tool launcher and
license environment. A failed query still blocks measurement without inventing
a tool version.

Some DC installations return exit status **1** for `-version` while printing an
explicit identity such as `dc_shell version - U-2022.12-SP6`. The DC probe accepts
that specific combination, records the original exit code and complete output,
and prints a diagnostic. A path containing a release name, a startup/license
error without a version banner, a timeout, or any other nonzero status does not
qualify. Synthesis still requires its normal successful exit and all handoff
files; this exception does not accept failed synthesis as a measured result.

VCS discovery uses `vcs -full64 -ID`, matching cocotb's 64-bit compiler mode.
It extracts the release from an actual VCS product/version banner. A nonzero
query exit status with a recognized release is retained and printed as a
diagnostic; gate compilation and PyUVM execution must still pass independently.
An unrecognized banner blocks the campaign before PrimeTime starts and prints
the executable, exit status, output and JSON record path. Installation paths
or host IDs alone are not accepted as version evidence. See the
[VCS user guide](https://manuals.plus/wp-content/uploads/2024/11/Synopsys-Vcs-2023-Functional-Verification-Solution-User-Guide.pdf)
for the `-ID` and `-full64` options.

If the saved output contains `Error-[VCS_COM_UNE]` and a compiler path ending
in `linux/bin/vcs1`, the query selected that compiler architecture but could not
find it. Keep `VCS_HOME` at the installation root (the directory containing
`bin/vcs`), and check the 64-bit query directly on the server:

```sh
"$VCS_HOME/bin/vcs" -full64 -ID
```

The recorded command must contain both `-full64` and `-ID`; an older record with
only `-ID` predates this fix. If the explicit 64-bit query also fails, use its
reported compiler path to check the installation and environment. A release
number appearing only in a failing installation path is not version evidence.

The target uses the exact immutable experimental bundle and its adapters:

1. Synthesize each distinct hardware build once per invocation using `make synth`.
2. Run the recorded job with `gate-sim`, including SDF annotation, to discover
   its actual gate-level configuration and kernel windows.
3. Replay that job with `gate-saif`. Generated UCLI stops and counter resets
   capture each disjoint segment separately. The complete functional result and
   every phase marker must match the first gate run.
4. Run `power-report` on each segment, require a clean `check_timing` report,
   check setup/hold slack and clock period,
   validate SAIF duration/annotation, hash the evidence and regenerate the report.

Marker and replay runs keep the same five cycles with reset asserted and forty
cycles of warm-up. Automatic output sampling starts after that interval, so
initial gate-level unknowns are not converted into transactions during reset.
After warm-up, controls must be known. Payload and metadata are checked per
valid stream port, including stalled tokens; inactive slices and invalid
response fields are excluded from transaction sampling. Unknown active bits
fail with the signal, bit, cycle and phase. The sampler does not drive these
outputs or alter the signal activity recorded in SAIF.

The CSV and Markdown then include average kernel power in watts, kernel energy
in joules, joules per verified useful output, and configuration energy.
For E7, segment energies and durations are summed; average power is total
energy divided by total duration. Host readback and gaps between repetitions
are excluded. Configuration energy includes the initial load and any reloads.
Each attempt retains its logs, marker run, capture run, SAIFs, tool versions,
timing/activity reports and evidence JSON under `build/thesis/power/`.
Missing tools/settings or rejected evidence print a specific `BLOCKED` reason
and leave energy empty while preserving the functional RTL result.

Without extracted parasitics, the result is explicitly labeled
`mapped_netlist_estimate`. To use a completed physical implementation, add a
`[netlists."FULL_BUILD_ID"]` entry to the site TOML with the matching netlist,
SDC, SDF and SPEF. Read the exact build ID from the scenario's `summary.json`.
Relative paths resolve beside that TOML. This bypasses synthesis for that build
and reports `post_route`; it does not run place and route. The handoff must have
been built from that exact experiment export, including its public ports.
E0/M and D0/M have different build IDs despite sharing a tile composition.

Gate activity with PrimeTime does not implement UPF or switch library leakage
models off in response to the portable D0 supply peers. `power_intent` remains
`NOT_RUN`; physical power-gating savings still require a supply-aware flow.
No joules are inferred from RTL events or a full-simulation SAIF.

For manually produced captures, fill `gate-evidence.example.json` with the matching
run/build/scenario IDs, operating point, timing result and hashes of the raw
artifacts. Keep the gate test's `functional.json`; its phase markers, exact
outputs and memory guards are checked again. Attach each measurement explicitly:

```sh
.venv/bin/python experiments/thesis/attach_power.py \
  --summary build/thesis/runs/E0/SELECTED_RUN/summary.json \
  --evidence /server/case/kernel-evidence.json --phase kernel
make thesis-report
```

Use `--phase configuration` for a separate configuration capture. The importer
rejects changed files, another workload/netlist, missing timing, zero annotation,
unmatched durations and inconsistent operating points. `thesis-power` creates
v2 evidence containing every repeated phase segment automatically; the v1
manual example describes a single continuous phase.

E1/E2 run independent controls in exported copies of every native BCT/VCT body.
Clock gating applies only when validation, control transitions, ingress and
outstanding work permit it. Operand isolation applies to selected FU operands
outside running execution. Write suppression controls redundant feedback writes
to the previous-result register; mandatory RF/queue/ownership protections stay
enabled. Monitor counters remain on the reference clock. These are explicitly
scoped profiles, not a switch that removes every existing native optimization.
The normal generator and released RTL sources are unchanged. Each experimental
bundle hashes the transformed sources and exposes observer ports.
E8 freezes and profiles
two legal routes, but still needs calibrated operation/memory/link costs and gate
replay. E9 characterizes all six compositions on AXPY 8/9, dot 8, FIR 8 and
copy 8; it freezes selection before AXPY 12/13, dot 13, FIR 13 and copy 13.
Only one BCT/VCT pair is mapped; additional VCTs are not automatically used in
parallel. Selection under hypothetical costs is not a physical M1* claim.
E10 needs a versioned REVAMP/HyCUBE artifact with comparable conditions and
writes a `BLOCKED` record. The separate
`MastersDegreeThesis` sources were not found locally; the implementation brief
above is the available scope source.

## Synthesis memory failures

`OPT-1603` means Design Compiler could not allocate virtual memory during
synthesis. Increasing `THESIS_TOOL_TIMEOUT` only changes version-query limits;
it does not change memory available to mapping. If the log shows many automatic
ungrouping operations before the failure, retry with fewer cores and hierarchy
preservation using the existing Make options:

```sh
make thesis-power \
  THESIS_TOOL_TIMEOUT=300 \
  SYNTH_CPUS=1 \
  SYNTH_COMPILE_ARGS='-no_autoungroup' \
  THESIS_ARGS='--experiment E3 --variant M'
```

`SYNTH_CPUS` controls synthesis concurrency; `SYNTH_COMPILE_ARGS` reaches both
compile passes. Preserving hierarchy can affect area and timing, so use the
same synthesis options across variants being compared. These options do not
guarantee that a design fits the server's available memory.

For multicore runs, the server's `DC_SETUP_TCL` can enable automatic core-count
adjustment under any Linux overcommit policy:

```tcl
set_app_var compile_adjust_max_processes_used 2
```

This can reduce parallelism when resources are insufficient; a single process
still needs enough memory to proceed. See the
[Synopsys DC multicore guidance](https://studylib.net/doc/27833944/design-compiler-user-guide).

Inspect resources on the host running DC:

```sh
free -h
ulimit -v
cat /proc/sys/vm/overcommit_memory
```

Use the `available` memory column rather than total RAM. An unlimited shell
virtual-memory limit does not exclude job/container limits. Overcommit mode
`0` uses a heuristic that can still refuse large allocations; mode `2` enforces
strict commit accounting. See the
[Linux memory-accounting documentation](https://docs.kernel.org/mm/overcommit-accounting.html).
If the single-core run still fails, measure DC's peak memory and check job limits
before requesting a larger memory allocation. A later host snapshot alone does
not establish the peak memory demand at the time of failure.

### Compile the CGRA in independent DC partitions

For failures that persist with one core and `-no_autoungroup`, select the
bottom-up flow while keeping the original 4×4 descriptor and RTL bundle:

```sh
make thesis-power \
  SYNTH_MODE=bottom-up \
  SYNTH_CPUS=1 \
  THESIS_TOOL_TIMEOUT=300 \
  THESIS_ARGS='--experiment E3 --variant M --case axpy_8'
```

Use the same site power configuration, library setup and cell models as before.
`top-down` remains the default. `--synth-mode bottom-up` is the equivalent direct
power CLI setting. The planner exports exact elaborated references, each worker
maps one reference in a separate DC process, and integration loads the mapped
DDCs with protected partition boundaries. Both clock gating and the existing
gate/SAIF/PrimeTime verification path remain active. Retiming and the separate
incremental optimization pass are omitted in this profile.

The controller prints `block N/total`, the reference, actual DC PID and log path.
Per-block logs and reports live under the attempt's `synth/hierarchical/pNNNN/`;
the final integration log is `synth/hierarchical/assemble/dc.log`. An error names
the failing block and retains the native root diagnostic, including `OPT-1603`
even if a long stack trace follows. Dependent cases report an unavailable
synthesis instead of describing a cached failure as a reusable mapped result.

The default block SDC assumes the generated flavor's synchronous cluster clock.
For refined interface budgets, use `SYNTH_BLOCK_CONSTRAINTS=/server/blocks.tcl`
(CLI: `--synth-block-constraints`). Top integration uses `SYNTH_CONSTRAINTS`.
The [synthesis flow documentation](../../flows/synth/README.md) describes clock
handling, partition namespacing, outputs and license-free checks.

The synthesis manifest and flow scripts are included in gate evidence. The
operating-point record includes the synthesis mode, compile options and block
constraint fingerprint, so comparisons reject different synthesis profiles.
External physical handoffs are identified separately. Apply the same mode and
settings to H, M and candidate variants being compared.

This strategy still needs enough memory for elaboration, the largest individual
partition and final mapped-netlist integration. It must be validated on the
licensed server; local process/Tcl fixtures do not prove that it fits 62 GiB or
closes timing. Energy remains blocked if synthesis, gate verification, SAIF
annotation or timing checks fail.
