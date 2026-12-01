# Thesis experiments

Reproducible campaign for
[`doc/tesis-pruebas-y-resultados.md`](../../doc/tesis-pruebas-y-resultados.md).
The first acceptance levels are real kernels on the **Configurable 4×4 flat
grid**, then selective native power transitions with a portable supply model.
The inventory retains the prerequisites of every E1–E10 quantitative comparison.
A planned experiment is not a measured result.

| Experiment | Implemented scope / pending evidence |
| --- | --- |
| E0 | H/M AXPY, full and partial vectors, strided copy, SRAM guards and backpressure |
| D0 | Two domains, copy/AXPY, always-on/offline scheduling, pending-work rejection and drain |
| E1 | Versioned comparison recipe; independent activity profiles and gate evidence pending |
| E2 | Versioned ablation recipe; independent mechanism controls and gate validation pending |
| E3 | Full/partial vector functional runs; energy per output pending |
| E4 | Measured addresses/bank access patterns with identical copy volume; energy pending |
| E5 | Executed short/detour routes for the same work; energy pending |
| E6 | Body counter update control checked against actual retirements; shell/SRAM counters stay enabled |
| E7 | Three verified repetitions with compute-context reload or residency; phase energy pending |
| E8 | Mapping/selection prerequisites and deterministic composition-ranking helper; calibrated mapper pending |
| E9 | Frozen reserved inputs and full-coverage selection rule; dot/FIR schedules and characterization pending |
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
seed and characterization/reserved sizes before tuning. Dot/FIR have independent
numerical references; their native flat-grid schedules remain pending and cannot
substantiate a complete E9 characterization campaign.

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
trace. The plan includes two fixed-size grouping descriptors, resource/proximity
and simultaneous dependencies; their separate group-control/energy evaluation
remains `NOT_RUN` and does not inherit the aggregate D0 result.

Kernel windows start after initial provisioning/configuration and end after the
last store completion and drain. Configuration has a separate window. Dynamic
route/control overhead is included in execution; host readback and simulator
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

E1/E2 still need independent activity-mechanism controls; native operand/write
suppression is structural. E8 needs calibrated costs and a frozen mapping search.
E9 needs complete dot/FIR execution and characterization energy before selection.
E10 needs a versioned REVAMP/HyCUBE artifact with comparable conditions. Pending
experiment invocations write `BLOCKED` rows with their requirements. The separate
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
