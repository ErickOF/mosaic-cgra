"""Keep stimulus, observations, independent prediction and coverage separate."""

from mosaic_uvm.components import VerificationEnv
from fp_dot_product.agent import DotAgent
from fp_dot_product.scoreboard import DotScoreboard
from fp_dot_product.coverage import DotCoverage


class DotEnv(VerificationEnv):
    agent_type = DotAgent
    scoreboard_type = DotScoreboard
    coverage_type = DotCoverage
