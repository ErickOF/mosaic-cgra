"""Reuse the common PyUVM active-agent wiring."""

from mosaic_uvm.components import ActiveAgent
from vector_fp32.driver import Fp32Driver
from vector_fp32.monitor import Fp32Monitor


class Fp32Agent(ActiveAgent):
    driver_type = Fp32Driver
    monitor_type = Fp32Monitor
