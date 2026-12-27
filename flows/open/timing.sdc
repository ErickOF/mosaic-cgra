# =============================================================
# Single-clock budget for the open flow (OpenSTA / OpenROAD)
# =============================================================
# Same budget as src/constraints/timing.sdc, written with commands OpenSTA
# accepts (the shared file uses Design Compiler collection commands).
# Values are given in ns and pF; set_cmd_units converts them to the units
# of the loaded library (ASAP7 uses ps and fF).
#
# Environment: CLOCK_PORT, CLOCK_PERIOD (ns), OUTPUT_LOAD (pF), DRIVING_CELL.

set_cmd_units -time ns -capacitance pF

set CLOCK_PORT   [expr {[info exists ::env(CLOCK_PORT)] ? $::env(CLOCK_PORT) : "i_clk"}]
set CLOCK_PERIOD [expr {[info exists ::env(CLOCK_PERIOD)] ? $::env(CLOCK_PERIOD) : 4.0}]
set OUTPUT_LOAD  [expr {[info exists ::env(OUTPUT_LOAD)] ? $::env(OUTPUT_LOAD) : 0.004}]
set CLOCK_NAME CLK

set clock_ports [get_ports -quiet $CLOCK_PORT]
if {[llength $clock_ports] > 0} {
    create_clock -name $CLOCK_NAME -period $CLOCK_PERIOD $clock_ports

    # Uncertainty: setup 5 %, hold 2 %. Clock transition 2 %.
    set_clock_uncertainty -setup [expr {$CLOCK_PERIOD * 0.05}] [get_clocks $CLOCK_NAME]
    set_clock_uncertainty -hold [expr {$CLOCK_PERIOD * 0.02}] [get_clocks $CLOCK_NAME]
    set_clock_transition [expr {$CLOCK_PERIOD * 0.02}] [get_clocks $CLOCK_NAME]

    # Source latency 2-5 %, network latency 1-2 % (ideal clock, no CTS).
    set_clock_latency -source -min [expr {$CLOCK_PERIOD * 0.02}] [get_clocks $CLOCK_NAME]
    set_clock_latency -source -max [expr {$CLOCK_PERIOD * 0.05}] [get_clocks $CLOCK_NAME]
    set_clock_latency -min [expr {$CLOCK_PERIOD * 0.01}] [get_clocks $CLOCK_NAME]
    set_clock_latency -max [expr {$CLOCK_PERIOD * 0.02}] [get_clocks $CLOCK_NAME]

    # Inputs 5-20 %, outputs 0-15 % of the period.
    set inputs {}
    foreach port [all_inputs] {
        if {[get_full_name $port] ne $CLOCK_PORT} { lappend inputs $port }
    }
    if {[llength $inputs] > 0} {
        set_input_delay -min [expr {$CLOCK_PERIOD * 0.05}] -clock $CLOCK_NAME $inputs
        set_input_delay -max [expr {$CLOCK_PERIOD * 0.20}] -clock $CLOCK_NAME $inputs
        if {[info exists ::env(DRIVING_CELL)] && $::env(DRIVING_CELL) ne ""} {
            set_driving_cell -lib_cell $::env(DRIVING_CELL) $inputs
        }
    }
    set outputs [all_outputs]
    if {[llength $outputs] > 0} {
        set_output_delay -min 0 -clock $CLOCK_NAME $outputs
        set_output_delay -max [expr {$CLOCK_PERIOD * 0.15}] -clock $CLOCK_NAME $outputs
        set_max_transition [expr {$CLOCK_PERIOD * 0.05}] $outputs
        set_load $OUTPUT_LOAD $outputs
    }
} else {
    puts "WARNING: clock port $CLOCK_PORT not found; only combinational paths are reported."
}
