"""Reuse the common PyUVM active-agent wiring."""

from mosaic_uvm.components import ActiveAgent
from scalar_extension.driver import ExtensionDriver
from scalar_extension.monitor import ExtensionMonitor


class ExtensionAgent(ActiveAgent):
    driver_type = ExtensionDriver
    monitor_type = ExtensionMonitor
