"""Reuse the common PyUVM active-agent wiring."""

from mosaic_uvm.components import ActiveAgent
from fp_multiplier.driver import FpDriver
from fp_multiplier.monitor import FpMonitor


class FpAgent(ActiveAgent):
    driver_type = FpDriver
    monitor_type = FpMonitor
