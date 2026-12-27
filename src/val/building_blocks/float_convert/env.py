"""Keep stimulus, observations, independent prediction and coverage separate."""

from mosaic_uvm.components import VerificationEnv
from float_convert.agent import ConvertAgent
from float_convert.scoreboard import ConvertScoreboard
from float_convert.coverage import ConvertCoverage


class ConvertEnv(VerificationEnv):
    agent_type = ConvertAgent
    scoreboard_type = ConvertScoreboard
    coverage_type = ConvertCoverage
