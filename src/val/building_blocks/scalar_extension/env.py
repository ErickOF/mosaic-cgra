"""Keep stimulus, observations, independent prediction and coverage separate."""

from mosaic_uvm.components import VerificationEnv
from scalar_extension.agent import ExtensionAgent
from scalar_extension.scoreboard import ExtensionScoreboard
from scalar_extension.coverage import ExtensionCoverage


class ExtensionEnv(VerificationEnv):
    agent_type = ExtensionAgent
    scoreboard_type = ExtensionScoreboard
    coverage_type = ExtensionCoverage
