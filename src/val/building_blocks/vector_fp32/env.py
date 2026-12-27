"""Keep stimulus, observations, independent prediction and coverage separate."""

from mosaic_uvm.components import VerificationEnv
from vector_fp32.agent import Fp32Agent
from vector_fp32.scoreboard import Fp32Scoreboard
from vector_fp32.coverage import Fp32Coverage


class Fp32Env(VerificationEnv):
    agent_type = Fp32Agent
    scoreboard_type = Fp32Scoreboard
    coverage_type = Fp32Coverage
