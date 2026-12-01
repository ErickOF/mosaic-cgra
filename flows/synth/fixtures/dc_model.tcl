# License-free process model for the real bottom-up Tcl driver. This fixture
# models DDC closures, reference collisions and protected hierarchy; it does
# not elaborate RTL, synthesize gates, estimate memory or produce PPA evidence.
set db [dict create]
set selected ""
set touched {}
set JOB_STAGE legacy
set libraries [dict create]
set native_errors 0
if {[info exists ::env(TEST_PRELOAD_LIBRARY)]} {
    set file [file normalize $::env(TEST_PRELOAD_LIBRARY)]
    dict set libraries "${file}:internal_corner" $file
}

proc event {command args} {
    global JOB_STAGE
    set stage "legacy"
    if {[info exists JOB_STAGE]} { set stage $JOB_STAGE }
    set stream [open $::env(TEST_DC_EVENTS) a]
    puts $stream [list [pid] $stage $command {*}$args]
    close $stream
}

proc artifact {path {text "Synthetic test artifact"}} {
    if {[info exists ::env(TEST_DROP)] && [string match $::env(TEST_DROP) $path]} { return }
    set stream [open $path w]
    puts $stream $text
    close $stream
}

proc inputs {design} {
    global db
    return [dict get $db $design inputs]
}

proc outputs {design} {
    global db
    return [dict get $db $design outputs]
}

proc which {name} {
    if {[file pathtype $name] eq "absolute"} {
        if {[file isfile $name]} { return [list $name] }
        return {}
    }
    foreach directory $::search_path {
        set path [file join $directory $name]
        if {[file isfile $path]} { return [list $path] }
    }
    return {}
}

proc read_db {path} {
    global JOB_STAGE libraries native_errors
    event read_db $path
    if {([info exists ::env(TEST_FAIL)] && $::env(TEST_FAIL) eq "${JOB_STAGE}:read_db") ||
        ([info exists ::env(TEST_FAIL_DB)] && $path eq $::env(TEST_FAIL_DB))} {
        incr native_errors
        return {}
    }
    if {![file readable $path]} { error "Unreadable synthetic library: $path" }
    set path [file normalize $path]
    set name "${path}:internal_corner"
    if {[dict exists $libraries $name]} { puts "Warning: Overwriting design file '$path'." }
    dict set libraries $name $path
    if {[info exists ::env(TEST_NATIVE_DB_ERROR)]} { incr native_errors }
    # Reading a technology library need not return any RTL design names.
    # Reproduce the native output/empty return, including an already loaded DB.
    puts "Loaded 0 designs."
    return {}
}

proc get_message_info {option} {
    if {$option ne "-error_count"} { error "Unexpected diagnostic query: $option" }
    return $::native_errors
}

proc get_libs {args} {
    set result {}
    foreach pattern [lindex $args end] {
        foreach name [dict keys $::libraries $pattern] { lappend result $name }
    }
    event get_libs {*}$args
    return $result
}

proc analyze {args} {
    global db
    event analyze {*}$args
    set db [dict create]
    dict set db common_state [dict create inputs {i_clk i_data} outputs o_data \
        cells {flop GTECH_DFF} mapped 0]
    foreach ref {bct_WIDTH128_ID0 bct_WIDTH128_ID1 local_switch_WIDTH128 banked_scratchpad_BYTES2048 clock_gate} {
        set clocks {i_clk}
        if {[string match bct_* $ref]} { lappend clocks i_cfg_clk }
        dict set db $ref [dict create inputs [concat $clocks {i_data i_valid}] \
            outputs {o_data o_ready} cells {state common_state} mapped 0]
    }
    dict set db cluster [dict create inputs {i_clk i_enable} outputs o_result mapped 0 \
        cells {clock_gate clock_gate tile_0 bct_WIDTH128_ID0 tile_1 bct_WIDTH128_ID1 \
            router_0 local_switch_WIDTH128 router_1 local_switch_WIDTH128 \
            scratchpad banked_scratchpad_BYTES2048 glue GTECH_AND}]
    if {[info exists ::env(TEST_CLOCKLESS)]} {
        dict set db clock_gate inputs {i_data i_valid}
    }
    if {[info exists ::env(TEST_FLAT)]} { dict set db cluster cells {glue GTECH_AND} }
    return 1
}

proc elaborate {args} {
    global selected
    set selected [lindex $args 0]
    event elaborate {*}$args
}

proc current_design {args} {
    global selected db
    if {[llength $args]} {
        set selected [lindex $args 0]
        if {![dict exists $db $selected]} { error "Unknown design: $selected" }
    }
    return $selected
}

proc get_object_name {objects} { return $objects }
proc sizeof_collection {objects} { return [llength $objects] }
proc foreach_in_collection {var objects script} {
    foreach object $objects {
        uplevel 1 [list set $var $object]
        uplevel 1 $script
    }
}

proc get_designs {args} {
    global db
    set result {}
    foreach pattern [lindex $args end] {
        foreach name [dict keys $db $pattern] { lappend result $name }
    }
    return $result
}

proc walk_cells {design prefix recursive} {
    global db
    set result {}
    dict for {name reference} [dict get $db $design cells] {
        lappend result ${prefix}${name}
        if {$recursive && [dict exists $db $reference]} {
            lappend result {*}[walk_cells $reference "${prefix}${name}/" 1]
        }
    }
    return $result
}

proc cell_reference {name} {
    global selected db
    set design $selected
    foreach part [split $name /] { set design [dict get $db $design cells $part] }
    return $design
}

proc get_cells {args} {
    global selected db JOB_STAGE
    set recursive [expr {"-hierarchical" in $args}]
    set filter ""
    set patterns *
    for {set index 0} {$index < [llength $args]} {incr index} {
        set arg [lindex $args $index]
        if {$arg eq "-filter"} { set filter [lindex $args [incr index]]
        } elseif {![string match -* $arg]} { set patterns $arg }
    }
    if {[string match *is_unmapped* $filter]} {
        if {[info exists ::env(TEST_UNMAPPED)] && $::env(TEST_UNMAPPED) eq $JOB_STAGE} {
            return bad_unmapped
        }
        if {[dict get $db $selected mapped]} { return {} }
    }
    set result {}
    foreach cell [walk_cells $selected "" $recursive] {
        set ref [cell_reference $cell]
        set hierarchical [dict exists $db $ref]
        if {[string match *is_hierarchical*true* $filter] && !$hierarchical} { continue }
        if {[string match *is_hierarchical*false* $filter] && $hierarchical} { continue }
        foreach pattern $patterns {
            if {[string match $pattern $cell]} { lappend result $cell; break }
        }
    }
    return $result
}

proc get_attribute {object name} {
    if {$name eq "ref_name"} { return [cell_reference $object] }
    error "Unsupported model attribute: $name"
}

proc get_ports {args} {
    global selected
    set ports [concat [inputs $selected] [outputs $selected]]
    if {"-filter" in $args} { return [inputs $selected] }
    set result {}
    foreach pattern [lindex $args end] {
        foreach name $ports { if {[string match $pattern $name]} { lappend result $name } }
    }
    return $result
}

proc all_inputs {} { global selected; return [inputs $selected] }
proc all_outputs {} { global selected; return [outputs $selected] }
proc get_clocks {args} { return [lindex $args end] }
proc remove_from_collection {objects excluded} {
    set result {}
    foreach object $objects { if {$object ni $excluded} { lappend result $object } }
    return $result
}

proc closure {name} {
    global db
    set result [dict create $name [dict get $db $name]]
    dict for {cell reference} [dict get $db $name cells] {
        if {[dict exists $db $reference]} { set result [dict merge $result [closure $reference]] }
    }
    return $result
}

proc link {} {
    global db selected JOB_STAGE
    event link $selected
    if {[info exists ::env(TEST_FAIL)] && $::env(TEST_FAIL) eq "${JOB_STAGE}:link"} { return 0 }
    foreach cell [walk_cells $selected "" 0] {
        set ref [cell_reference $cell]
        if {![dict exists $db $ref] && ![string match GTECH_* $ref] && ![string match LIB_* $ref]} {
            error "Unresolved reference: $ref"
        }
    }
    return 1
}

proc write {args} {
    global db selected
    set path [lindex $args [expr {[lsearch -exact $args -output] + 1}]]
    event write $selected {*}$args
    if {[lindex $args [expr {[lsearch -exact $args -format] + 1}]] eq "ddc"} {
        if {"-hierarchy" in $args} { set data [closure $selected]
        } else { set data [dict create $selected [dict get $db $selected]] }
        artifact $path [list $selected $data]
    } else { artifact $path }
}

proc read_ddc {path} {
    global db selected
    event read_ddc $path
    set stream [open $path r]
    lassign [read $stream] root contents
    close $stream
    dict for {name design} $contents {
        if {[dict exists $db $name] && [dict get $db $name] ne $design} {
            error "DDC reference collision: $name"
        }
        dict set db $name $design
    }
    set selected $root
}

proc clone_children {design} {
    global db uniquify_naming_style serial
    set original [dict get $db $design cells]
    dict for {cell reference} $original {
        if {![dict exists $db $reference]} { continue }
        set copy [format $uniquify_naming_style $reference [incr serial]]
        dict set db $copy [dict get $db $reference]
        dict set db $design cells $cell $copy
        clone_children $copy
    }
}

set serial 0
set uniquify_naming_style %s_%d
proc uniquify {args} {
    global selected
    event uniquify {*}$args
    clone_children $selected
}

proc set_dont_touch {objects value} {
    global touched
    event set_dont_touch $objects $value
    lappend touched {*}$objects
}

proc map_design {name} {
    global db touched
    dict for {cell reference} [dict get $db $name cells] {
        if {$cell in $touched || $reference in $touched} {
            if {![dict get $db $reference mapped]} { error "Unmapped partition was frozen" }
            continue
        }
        if {[dict exists $db $reference]} { map_design $reference
        } elseif {[string match GTECH_* $reference]} {
            dict set db $name cells $cell LIB_[string range $reference 6 end]
        }
    }
    dict set db $name mapped 1
}

proc compile_ultra {args} {
    global selected JOB_STAGE INSTANCE_NAMES touched db MAPPED_DDCS
    event compile_ultra $selected {*}$args
    if {[info exists ::env(TEST_FAIL)] && $::env(TEST_FAIL) eq "${JOB_STAGE}:compile"} { return 0 }
    if {[info exists ::env(TEST_SLEEP_PID)] && $JOB_STAGE eq "block"} {
        artifact $::env(TEST_SLEEP_PID) [pid]
        after 300000
    }
    if {$JOB_STAGE eq "assemble"} {
        foreach instance $INSTANCE_NAMES {
            if {$instance ni $touched} { error "Integration would recompile partition: $instance" }
        }
    }
    map_design $selected
    if {[info exists ::env(TEST_CHANGE_INTERFACE)] && $JOB_STAGE eq "block"} {
        dict set db $selected outputs [concat [outputs $selected] extra_output]
    }
    if {[info exists ::env(TEST_CHANGE_INSTANCE)] && $JOB_STAGE eq "assemble"} {
        dict set ::db $selected cells tile_0 LIB_AND
    }
    if {[info exists ::env(TEST_MUTATE_SOURCE)] && $JOB_STAGE eq "assemble"} {
        artifact [lindex $::env(MOSAIC_SYNTH_RTL) 0] "Changed during compilation"
    }
    if {[info exists ::env(TEST_MUTATE_MAPPED)] && $JOB_STAGE eq "assemble"} {
        set stream [open [lindex $MAPPED_DDCS 0] a]
        puts $stream ""
        close $stream
    }
    return 1
}

proc check_design {} {
    global JOB_STAGE
    event check_design
    if {[info exists ::env(TEST_FAIL)] && $::env(TEST_FAIL) eq "${JOB_STAGE}:check"} { return 0 }
    return 1
}

proc redirect {args} {
    uplevel 1 [lindex $args end]
    artifact [lindex $args 1]
    return ""
}

proc report {name args} {
    event $name {*}$args
    if {">" in $args} { artifact [lindex $args end] }
}

foreach command {report_qor report_area report_timing report_power report_resources report_constraint report_units report_reference report_design} {
    interp alias {} $command {} report $command
}
proc set_app_var {name value} { uplevel #0 [list set $name $value] }
proc write_sdc {path} { event write_sdc $path; artifact $path }
proc write_sdf {path} { event write_sdf $path; artifact $path }
proc quit {} { exit 0 }
foreach command {set_svf define_design_lib set_host_options set_leakage_optimization set_clock_gating_style set_fix_multiple_port_nets set_ungroup set_boundary_optimization reset_design change_names create_clock set_clock_uncertainty set_clock_transition set_clock_latency set_input_delay set_input_transition set_output_delay set_max_transition set_load} {
    proc $command {args} { event [lindex [info level 0] 0] {*}$args; return 1 }
}
source [lindex $argv [expr {[lsearch -exact $argv -f] + 1}]]
