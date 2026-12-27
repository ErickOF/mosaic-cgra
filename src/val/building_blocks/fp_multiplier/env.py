"""Keep stimulus, observations, independent prediction and coverage separate."""

from mosaic_uvm.components import VerificationEnv
from fp_multiplier.agent import FpAgent
from fp_multiplier.scoreboard import FpScoreboard
from fp_multiplier.coverage import FpCoverage


class FpEnv(VerificationEnv):
    agent_type = FpAgent
    scoreboard_type = FpScoreboard
    coverage_type = FpCoverage
