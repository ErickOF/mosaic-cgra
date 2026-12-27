"""Reuse the common PyUVM active-agent wiring."""

from mosaic_uvm.components import ActiveAgent
from float_convert.driver import ConvertDriver
from float_convert.monitor import ConvertMonitor


class ConvertAgent(ActiveAgent):
    driver_type = ConvertDriver
    monitor_type = ConvertMonitor
