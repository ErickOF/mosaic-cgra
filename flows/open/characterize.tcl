# OpenROAD / OpenSTA characterization of a mapped netlist.
#
# Reads the ASAP7 views and the Yosys netlist, applies timing.sdc and writes
# timing, power and area reports plus summary.txt (one "key value" per line)
# for ppa.py. With MOSAIC_OPEN_PLACE=1 it first floorplans and globally places
# the design, then estimates wire parasitics from the placement.
#
# The clock is ideal unless MOSAIC_OPEN_CTS=1 (placed mode), which runs clock tree synthesis. Power is vectorless unless
# MOSAIC_OPEN_VCD names a gate-level VCD: inputs and registers toggle with
# MOSAIC_OPEN_ACTIVITY per cycle and OpenSTA propagates activity through logic.

proc env_or {name default} {
    if {[info exists ::env($name)] && $::env($name) ne ""} { return $::env($name) }
    return $default
}

set top      $::env(MOSAIC_OPEN_TOP)
set reports  $::env(MOSAIC_OPEN_REPORTS)
set place    [env_or MOSAIC_OPEN_PLACE 0]
set activity [env_or MOSAIC_OPEN_ACTIVITY 0.1]
file mkdir $reports

foreach lib $::env(MOSAIC_OPEN_LIBS) { read_liberty $lib }
read_lef $::env(MOSAIC_OPEN_TECH_LEF)
read_lef $::env(MOSAIC_OPEN_CELL_LEF)
read_verilog $::env(MOSAIC_OPEN_NETLIST)
link_design $top
source $::env(MOSAIC_OPEN_SDC)

if {$place} {
    initialize_floorplan -utilization [env_or MOSAIC_OPEN_UTILIZATION 50] \
        -aspect_ratio 1 -core_space 2 -site asap7sc7p5t
    source $::env(MOSAIC_OPEN_TRACKS)
    place_pins -hor_layers M4 -ver_layers M5 -random
    global_placement -density [env_or MOSAIC_OPEN_DENSITY 0.6] -skip_io
    # setRC.tcl is written in the library units (ps, fF, kohm).
    set_cmd_units -time ps -capacitance fF
    source $::env(MOSAIC_OPEN_SET_RC)
    set_cmd_units -time ns -capacitance pF
    estimate_parasitics -placement
    # Buffer high-fanout and long nets as a placement-based flow would
    # (no clock tree and no detailed routing; the clock stays ideal).
    foreach pattern {*x1p*_ASAP7* *xp*_ASAP7* SDF* ICG*} {
        set cells [get_lib_cells -quiet */$pattern]
        if {[llength $cells] > 0} { set_dont_use $cells }
    }
    repair_design
    detailed_placement
    estimate_parasitics -placement
    if {[env_or MOSAIC_OPEN_CTS 0]} {
        # Clock tree synthesis with the library buffers; the clock becomes
        # propagated so skew, tree power and insertion delay enter STA/power.
        set cts_bufs [env_or MOSAIC_OPEN_CTS_BUFS "BUFx4_ASAP7_75t_R BUFx8_ASAP7_75t_R BUFx12f_ASAP7_75t_R"]
        set_propagated_clock [all_clocks]
        clock_tree_synthesis -root_buf [lindex $cts_bufs 0] -buf_list $cts_bufs \
            -sink_clustering_enable -sink_clustering_size 30 -sink_clustering_max_diameter 60
        detailed_placement
        estimate_parasitics -placement
        estimate_parasitics -placement
        repair_timing -hold -allow_setup_violations -hold_margin 0.0
        detailed_placement
        estimate_parasitics -placement
        report_cts -out_file $reports/cts.rpt
    }
}

set vcd [env_or MOSAIC_OPEN_VCD ""]
if {$vcd ne ""} {
    read_power_activities -scope [env_or MOSAIC_OPEN_VCD_SCOPE $top] -vcd $vcd
    set activity_note "vcd $vcd"
} else {
    set_power_activity -input -activity $activity
    set_power_activity -global -activity $activity
    set activity_note "vectorless $activity"
}

set fields {slew cap input_pins fanout}
report_checks -path_delay max -group_count 10 -fields $fields -digits 4 > $reports/setup_paths.rpt
report_checks -path_delay min -group_count 10 -fields $fields -digits 4 > $reports/hold_paths.rpt
report_check_types -max_slew -max_capacitance -max_fanout -violators -digits 4 > $reports/drv.rpt
report_power -digits 6 > $reports/power.rpt
sta::redirect_string_begin
report_design_area
set area_text [sta::redirect_string_end]
set handle [open $reports/area.rpt w]; puts $handle $area_text; close $handle
report_clock_properties > $reports/clocks.rpt

proc slack_or_none {cmd args} {
    if {[catch {set value [eval $cmd $args]}]} { return "none" }
    if {[string is double -strict $value] && abs($value) < 1e29} {
        return [format %.4f [sta::time_sta_ui $value]]
    }
    return "none"
}

regexp {Design area ([0-9.]+) u\^2 ([0-9.]+)% utilization} $area_text -> design_area utilization

# Worst setup slack per path class, in ns. Empty when a class has no path.
proc class_slack {from to} {
    set worst "none"
    if {[llength $from] == 0 || [llength $to] == 0} { return $worst }
    foreach path_end [find_timing_paths -from $from -to $to -path_delay max -group_count 1 -endpoint_count 1] {
        set slack [get_property $path_end slack]
        if {[string is double -strict $slack] && ($worst eq "none" || $slack < $worst)} { set worst $slack }
    }
    return $worst
}
set clock_pins [all_registers -clock_pins]
set data_pins [all_registers -data_pins]
set input_ports {}
foreach port [all_inputs] {
    if {[get_full_name $port] ne [env_or CLOCK_PORT i_clk]} { lappend input_ports $port }
}

set summary [open $reports/summary.txt w]
puts $summary "reg2reg_ws [class_slack $clock_pins $data_pins]"
puts $summary "in2reg_ws [class_slack $input_ports $data_pins]"
puts $summary "reg2out_ws [class_slack $clock_pins [all_outputs]]"
puts $summary "in2out_ws [class_slack $input_ports [all_outputs]]"
puts $summary "setup_ws [slack_or_none sta::worst_slack_cmd max]"
puts $summary "setup_tns [slack_or_none sta::total_negative_slack_cmd max]"
puts $summary "hold_ws [slack_or_none sta::worst_slack_cmd min]"
puts $summary "hold_tns [slack_or_none sta::total_negative_slack_cmd min]"
puts $summary "max_slew_violations [sta::max_slew_violation_count]"
puts $summary "max_cap_violations [sta::max_capacitance_violation_count]"
if {[info exists design_area]} {
    puts $summary "design_area $design_area"
    puts $summary "utilization $utilization"
}
puts $summary "activity $activity_note"
puts $summary "placed $place"
close $summary
puts "characterization written to $reports"
