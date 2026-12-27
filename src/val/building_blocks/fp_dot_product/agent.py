"""Reuse the common PyUVM active-agent wiring."""

from mosaic_uvm.components import ActiveAgent
from fp_dot_product.driver import DotDriver
from fp_dot_product.monitor import DotMonitor


class DotAgent(ActiveAgent):
    driver_type = DotDriver
    monitor_type = DotMonitor
