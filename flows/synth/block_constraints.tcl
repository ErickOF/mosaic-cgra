# Standalone budgets for the synchronous blocks in generated CGRA flavors.
# All recognized block clock ports are driven by the same cluster clock in
# this profile (including i_clk and i_cfg_clk). A clockless block uses a virtual
# clock for its input-to-output budget. Values use the loaded library's units.
#
# A site can replace this file with SYNTH_BLOCK_CONSTRAINTS. The replacement
# receives BLOCK_REFERENCE, BLOCK_INSTANCES, BLOCK_CLOCK_PORTS and CLOCK_PERIOD,
# and must explicitly budget any asynchronous clocks or unusual interfaces.
if {![string is double -strict $CLOCK_PERIOD] || $CLOCK_PERIOD <= 0} {
    error "Block CLOCK_PERIOD must be positive."
}
set clock_ports [get_ports -quiet $BLOCK_CLOCK_PORTS]
if {[sizeof_collection $clock_ports] > 0} {
    create_clock -name BLOCK_CLK -period $CLOCK_PERIOD $clock_ports
} else {
    create_clock -name BLOCK_CLK -period $CLOCK_PERIOD
}
set clocks [get_clocks BLOCK_CLK]
set_clock_uncertainty -setup [expr {$CLOCK_PERIOD * 0.05}] $clocks
set_clock_uncertainty -hold [expr {$CLOCK_PERIOD * 0.02}] $clocks
set_clock_transition -max [expr {$CLOCK_PERIOD * 0.02}] $clocks
set inputs [remove_from_collection [all_inputs] $clock_ports]
if {[sizeof_collection $inputs] > 0} {
    set_input_delay -min [expr {$CLOCK_PERIOD * 0.05}] -clock BLOCK_CLK $inputs
    set_input_delay -max [expr {$CLOCK_PERIOD * 0.20}] -clock BLOCK_CLK $inputs
    set_input_transition -min [expr {$CLOCK_PERIOD * 0.01}] $inputs
    set_input_transition -max [expr {$CLOCK_PERIOD * 0.05}] $inputs
}
set outputs [all_outputs]
if {[sizeof_collection $outputs] > 0} {
    set_output_delay -min 0 -clock BLOCK_CLK $outputs
    set_output_delay -max [expr {$CLOCK_PERIOD * 0.15}] -clock BLOCK_CLK $outputs
    set_max_transition [expr {$CLOCK_PERIOD * 0.05}] $outputs
    set_load -max 0.04 $outputs
}
