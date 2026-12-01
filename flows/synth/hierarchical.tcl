# Bottom-up DC stages. Invoked in a fresh process for planning, each distinct
# elaborated reference, and top integration. The Python controller supplies a
# generated job.tcl containing data only; RTL and technology remain user inputs.

proc mosaic_json_string {value} {
    return "\"[string map [list \\ \\\\ \" \\\" \n \\n \r \\r \t \\t] $value]\""
}

proc mosaic_json_array {values} {
    set encoded {}
    foreach value $values { lappend encoded [mosaic_json_string $value] }
    return "\[[join $encoded ,]\]"
}

proc mosaic_json_object {fields} {
    set encoded {}
    dict for {key value} $fields {
        lappend encoded "[mosaic_json_string $key]:$value"
    }
    return "\{[join $encoded ,]\}"
}

proc mosaic_libraries {} {
    global target_library link_library search_path
    # All stages configure libraries from the common SYNTH_BUILD directory.
    # Freeze relative search paths before returning to the stage directory.
    set absolute_search {}
    foreach directory [concat $search_path $::env(MOSAIC_SYNTH_INCLUDES)] {
        lappend absolute_search [file normalize $directory]
    }
    set_app_var search_path $absolute_search
    puts "LIBRARY SETUP: cwd=[pwd] | tech=$::env(MOSAIC_SYNTH_TECH_SETUP)"
    puts "DC_SETUP_TCL = $::env(MOSAIC_SYNTH_DC_SETUP)"
    puts "search_path = $search_path"
    puts "requested target_library = $target_library"
    set resolved [dict create]
    foreach library $target_library {
        # Use DC's own ordered search. A target may be specified by basename,
        # relative path or absolute path; retain the selected library/corner.
        set matches [which $library]
        set path $matches
        if {![file isfile $path]} { set path [lindex $matches 0] }
        if {![file isfile $path] || ![file readable $path]} {
            error "Target library not readable: $library. Configure absolute .db paths in TECH_SETUP_TCL or their directories in search_path; see LIBRARY SETUP in this log."
        }
        dict set resolved $library [file normalize $path]
    }
    set_app_var target_library [dict values $resolved]
    set links {}
    foreach library $link_library {
        if {[dict exists $resolved $library]} { set library [dict get $resolved $library] }
        lappend links $library
    }
    set_app_var link_library $links
    puts "target_library = $target_library"
    puts "link_library = $link_library"
    # Finding a file is not enough: ask DC to load every target now, before
    # potentially expensive RTL analysis/elaboration or any partition mapping.
    foreach library $target_library {
        set errors_before [get_message_info -error_count]
        if {[catch {read_db $library} detail]} {
            error "DC could not load target library: $library ($detail)"
        }
        # read_db can return no design names and print "Loaded 0 designs" for
        # a valid technology library. Query the loaded library collection using
        # its file-qualified name; the logical library name need not match the
        # DB basename. Accept an already loaded library without a count delta.
        set loaded [get_libs -quiet [list "${library}:*"]]
        if {[get_message_info -error_count] > $errors_before ||
            [sizeof_collection $loaded] == 0} {
            error "DC could not load target library: $library; no matching library or native load errors."
        }
        puts "TARGET LIBRARY LOADED: $library | [get_object_name $loaded]"
    }
}

proc mosaic_check {label mapped} {
    global JOB_BUILD
    redirect -file "$JOB_BUILD/reports/${label}_check_design.rpt" {
        set valid [check_design]
    }
    if {!$valid} { error "$label check_design failed." }
    if {$mapped} {
        set unmapped [get_cells -hierarchical -quiet -filter \
            {is_hierarchical == false && is_unmapped == true}]
        if {[sizeof_collection $unmapped] != 0} {
            error "$label contains unmapped cells: [get_object_name $unmapped]"
        }
    }
}

proc mosaic_reports {name} {
    global JOB_BUILD
    report_qor > $JOB_BUILD/reports/${name}_qor.rpt
    report_area > $JOB_BUILD/reports/${name}_area.rpt
    report_area -hierarchy > $JOB_BUILD/reports/${name}_area_hier.rpt
    report_timing -max_paths 10 > $JOB_BUILD/reports/${name}_timing.rpt
    report_power > $JOB_BUILD/reports/${name}_power.rpt
    report_resources > $JOB_BUILD/reports/${name}_resources.rpt
    report_constraint -all_violators > $JOB_BUILD/reports/${name}_constraints.rpt
    if {[llength [info commands report_units]] > 0} {
        report_units > $JOB_BUILD/reports/${name}_units.rpt
    }
}

proc mosaic_compile {} {
    # Mapping is limited to the current partition or unprotected top glue.
    # No retiming or boundary optimization may move registers across partitions.
    # Preserve hierarchy in both stages; tolerate the user's existing duplicate
    # -no_autoungroup setting without passing the same option twice to DC.
    set options {-gate_clock -no_autoungroup -no_boundary_optimization}
    foreach option $::env(MOSAIC_SYNTH_COMPILE_ARGS) {
        if {$option in {-retime -incremental -top -check_only -ungroup_all}} {
            error "Unsupported bottom-up compile option: $option"
        }
        if {$option ni $options} { lappend options $option }
    }
    set_host_options -max_cores $::env(MOSAIC_SYNTH_CPUS)
    set_leakage_optimization true
    set_clock_gating_style -sequential_cell latch -control_point before
    set_fix_multiple_port_nets -all -buffer_constants
    puts "BOTTOM-UP COMPILE: [get_object_name [current_design]] $options"
    if {![compile_ultra {*}$options]} { error "Bottom-up compile_ultra failed." }
}

proc mosaic_plan {} {
    global JOB_BUILD
    set sources $::env(MOSAIC_SYNTH_RTL)
    if {[llength $sources] == 0} { error "No RTL files specified." }
    foreach path $sources {
        if {![file readable $path]} { error "RTL file not readable: $path" }
    }
    if {![analyze -library WORK -format sverilog $sources]} { error "RTL analysis failed." }
    if {$::env(MOSAIC_SYNTH_PARAMETERS) ne ""} {
        elaborate $::env(MOSAIC_SYNTH_TOP) -parameters $::env(MOSAIC_SYNTH_PARAMETERS)
    } else {
        elaborate $::env(MOSAIC_SYNTH_TOP)
    }
    set top [get_object_name [current_design]]
    if {$top eq ""} { error "No elaborated top design." }
    if {![link]} { error "Planner link failed." }
    mosaic_check plan 0
    # Do not uniquify the entire CGRA. Export each distinct direct reference
    # once; its DDC carries its exact elaborated parameters and descendants.
    set references [dict create]
    foreach_in_collection cell [get_cells -quiet -filter {is_hierarchical == true}] {
        dict lappend references [get_attribute $cell ref_name] [get_object_name $cell]
    }
    set encoded {}
    set index 0
    foreach reference [lsort [dict keys $references]] {
        current_design $reference
        set ident [format "p%04d" $index]
        set input "$JOB_BUILD/${ident}.ddc"
        set ports [lsort [get_object_name [get_ports *]]]
        set clocks {}
        foreach_in_collection port [get_ports -quiet -filter {direction == in}] {
            set name [get_object_name $port]
            if {[regexp -nocase {(^|_)(clk|clock)($|_)} $name]} { lappend clocks $name }
        }
        write -hierarchy -format ddc -output $input
        lappend encoded [mosaic_json_object [dict create \
            id [mosaic_json_string $ident] \
            reference [mosaic_json_string $reference] \
            instances [mosaic_json_array [lsort [dict get $references $reference]]] \
            input_ddc [mosaic_json_string $input] \
            ports [mosaic_json_array $ports] \
            clock_ports [mosaic_json_array [lsort $clocks]]]]
        incr index
    }
    current_design $top
    # Deliberately omit -hierarchy: integration must not reload generic blocks.
    write -format ddc -output "$JOB_BUILD/top.ddc"
    set stream [open "$JOB_BUILD/plan.json" w]
    fconfigure $stream -encoding utf-8
    puts $stream [mosaic_json_object [dict create \
        schema [mosaic_json_string mosaic-dc-partitions-v1] \
        top [mosaic_json_string $top] \
        top_ddc [mosaic_json_string "$JOB_BUILD/top.ddc"] \
        sources [mosaic_json_array $sources] \
        partitions "\[[join $encoded ,]\]"]]
    close $stream
}

proc mosaic_block {} {
    global JOB_BUILD INPUT_DDC BLOCK_REFERENCE BLOCK_ID BLOCK_PORTS BLOCK_CLOCK_PORTS
    global BLOCK_INSTANCES CLOCK_PERIOD SCRIPT_DIR
    read_ddc $INPUT_DDC
    current_design $BLOCK_REFERENCE
    if {![link]} { error "Partition $BLOCK_REFERENCE link failed." }
    # Prefix all internal designs so independent workers cannot overwrite one
    # another's context-dependent mapping when their DDCs are integrated.
    set_app_var uniquify_naming_style "${BLOCK_ID}_%s_%d"
    uniquify -force
    mosaic_check pre 0
    set CLOCK_PERIOD $::env(MOSAIC_SYNTH_CLOCK_PERIOD)
    if {$::env(MOSAIC_SYNTH_BLOCK_CONSTRAINTS) ne ""} {
        source $::env(MOSAIC_SYNTH_BLOCK_CONSTRAINTS)
    } else {
        source "$SCRIPT_DIR/block_constraints.tcl"
    }
    mosaic_compile
    # Include generated datapath/clock-gating subdesigns in the namespace too.
    uniquify -force
    if {[get_object_name [current_design]] ne $BLOCK_REFERENCE ||
        [lsort [get_object_name [get_ports *]]] ne $BLOCK_PORTS} {
        error "Partition name or interface changed: $BLOCK_REFERENCE"
    }
    mosaic_check post 1
    mosaic_reports block
    write_sdc "$JOB_BUILD/block.sdc"
    write -hierarchy -format ddc -output "$JOB_BUILD/db/constrained.ddc"
    # Standalone clocks and interface budgets must not override the actual
    # cluster environment during integration. Reset constraints, not the netlist.
    reset_design
    write -hierarchy -format ddc -output "$JOB_BUILD/db/mapped.ddc"
}

proc mosaic_instances {} {
    global INSTANCE_NAMES INSTANCE_REFERENCES
    foreach name $INSTANCE_NAMES reference $INSTANCE_REFERENCES {
        set cell [get_cells -quiet $name]
        if {[sizeof_collection $cell] != 1 || [get_attribute $cell ref_name] ne $reference} {
            error "Mapped partition instance changed or missing: $name ($reference)"
        }
    }
}

proc mosaic_assemble {} {
    global JOB_BUILD INPUT_DDC MAPPED_DDCS ASSEMBLY_TOP INSTANCE_NAMES INSTANCE_REFERENCES
    global CLOCK_PORT CLOCK_PERIOD SCRIPT_DIR
    read_ddc $INPUT_DDC
    foreach path $MAPPED_DDCS { read_ddc $path }
    current_design $ASSEMBLY_TOP
    if {![link]} { error "Top integration link failed; mapped partitions are required." }
    mosaic_instances
    # Protect both instances and references. The final compile maps only glue
    # and may buffer its connections; mapped partition logic remains intact.
    if {[llength $INSTANCE_NAMES] > 0} {
        set cells [get_cells $INSTANCE_NAMES]
        set_dont_touch $cells true
        set_dont_touch [get_designs [lsort -unique $INSTANCE_REFERENCES]] true
        set_ungroup $cells false
        set_boundary_optimization $cells false
    }
    set CLOCK_PORT $::env(MOSAIC_SYNTH_CLOCK_PORT)
    set CLOCK_PERIOD $::env(MOSAIC_SYNTH_CLOCK_PERIOD)
    if {$::env(MOSAIC_SYNTH_CONSTRAINTS) ne ""} {
        source $::env(MOSAIC_SYNTH_CONSTRAINTS)
    } else {
        source "$SCRIPT_DIR/../../src/constraints/timing.sdc"
    }
    mosaic_check pre 0
    mosaic_compile
    mosaic_instances
    mosaic_check post 1
    set name $::env(MOSAIC_SYNTH_TOP)
    mosaic_reports $name
    change_names -rules verilog -hierarchy
    write -hierarchy -format ddc -output "$JOB_BUILD/db/${name}.ddc"
    write -hierarchy -format verilog -output "$JOB_BUILD/netlist/${name}_syn.v"
    write_sdc "$JOB_BUILD/netlist/${name}.sdc"
    write_sdf "$JOB_BUILD/netlist/${name}.sdf"
}

if {[catch {
    set SCRIPT_DIR [file dirname [file normalize [info script]]]
    source -encoding utf-8 $::env(MOSAIC_SYNTH_JOB)
    set STAGE_DIRECTORY [pwd]
    # Site setup templates use the same project/design variables as run.tcl.
    # Keep PROJECT_HOME_SYN common to every stage; JOB_BUILD selects the
    # separate generated work/reports/DDC directory for the current stage.
    set PROJECT_HOME [file normalize "$SCRIPT_DIR/../.."]
    set PROJECT_HOME_SYN $::env(MOSAIC_SYNTH_BUILD)
    set DESIGN_NAME $::env(MOSAIC_SYNTH_TOP)
    set TOP_MODULE $::env(MOSAIC_SYNTH_TOP)
    set RTL_FILES $::env(MOSAIC_SYNTH_RTL)
    # Preserve the top-down setup's working-directory contract. Relative paths
    # in site Tcl must not acquire different meanings in plan/pNNNN/assemble.
    cd $PROJECT_HOME_SYN
    puts "BOTTOM-UP SETUP: stage=$JOB_STAGE | PROJECT_HOME_SYN=$PROJECT_HOME_SYN"
    puts "TECH_SETUP_TCL = $::env(MOSAIC_SYNTH_TECH_SETUP)"
    puts "DC_SETUP_TCL = $::env(MOSAIC_SYNTH_DC_SETUP)"
    source $::env(MOSAIC_SYNTH_TECH_SETUP)
    if {$::env(MOSAIC_SYNTH_DC_SETUP) ne ""} { source $::env(MOSAIC_SYNTH_DC_SETUP) }
    if {![info exists target_library] || [llength $target_library] == 0} {
        error "TECH_SETUP_TCL must configure target_library."
    }
    if {![info exists link_library] || [llength $link_library] == 0} {
        set_app_var link_library [concat [list *] $target_library]
    }
    mosaic_libraries
    cd $STAGE_DIRECTORY
    foreach name {reports work db netlist} { file mkdir "$JOB_BUILD/$name" }
    define_design_lib WORK -path "$JOB_BUILD/work"
    set_svf "$JOB_BUILD/db/guidance.svf"
    puts "BOTTOM-UP STAGE: $JOB_STAGE | build=$JOB_BUILD"
    switch -- $JOB_STAGE {
        plan { mosaic_plan }
        block { mosaic_block }
        assemble { mosaic_assemble }
        default { error "Unknown synthesis stage: $JOB_STAGE" }
    }
    set_svf -off
} message]} {
    puts stderr "Bottom-up synthesis failed: $message"
    exit 1
}
quit
