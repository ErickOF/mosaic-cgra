# Resolve private setup dependencies with DC itself, before consulting the cache.
# No RTL is analyzed and no compile is performed. Relative site paths use the
# same working directory and PROJECT_HOME variables as make synth.
proc cache_source {command operation} {
    set path [file normalize [lindex $command end]]
    if {[file isfile $path]} { lappend ::cache_files $path }
}
proc cache_json {value} {
    return "\"[string map [list \\ \\\\ \" \\\" \n \\n \r \\r \t \\t] $value]\""
}
if {[catch {
    set cache_files {}
    trace add execution source enter cache_source
    set PROJECT_HOME $::env(MOSAIC_CACHE_PROJECT)
    set PROJECT_HOME_SYN $::env(MOSAIC_CACHE_BUILD)
    set SCRIPT_DIR "$PROJECT_HOME/flows/synth"
    set DESIGN_NAME $::env(MOSAIC_SYNTH_TOP)
    set TOP_MODULE $DESIGN_NAME
    set RTL_FILES $::env(MOSAIC_SYNTH_RTL)
    source $::env(MOSAIC_CACHE_TECH)
    if {$::env(MOSAIC_CACHE_DC) ne ""} { source $::env(MOSAIC_CACHE_DC) }
    if {![info exists target_library] || [llength $target_library] == 0} {
        error "TECH_SETUP_TCL must configure target_library"
    }
    set libraries $target_library
    if {[info exists link_library]} { set libraries [concat $libraries $link_library] }
    if {[info exists synthetic_library]} {
        set libraries [concat $libraries $synthetic_library]
    }
    foreach library [lsort -unique $libraries] {
        if {$library eq "*"} { continue }
        set path [which $library]
        if {![file isfile $path]} { set path [lindex $path 0] }
        if {![file isfile $path] || ![file readable $path]} {
            error "Cache dependency not readable: $library (search_path=$search_path)"
        }
        lappend cache_files [file normalize $path]
    }
    trace remove execution source enter cache_source
    set encoded {}
    foreach path [lsort -unique $cache_files] { lappend encoded [cache_json $path] }
    set output [open $::env(MOSAIC_CACHE_DEPENDENCIES) w]
    puts $output "\[[join $encoded ,]\]"
    close $output
} message]} {
    puts stderr "Synthesis cache dependency discovery failed: $message"
    exit 1
}
exit 0
