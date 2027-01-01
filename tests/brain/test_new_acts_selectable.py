# Acts the selector must be able to pick and dispatch. The probe itself is tested in
# test_probe_code_world.py.
import shutil
from pathlib import Path

import brain
from brain.cognition.grounding import code_world


def test_the_act_can_be_picked_and_dispatched(restore_session_data):
    from brain.paths import COGNITIVE_FUNCTIONS_LIST_FILE
    from brain.registry.cognition_registry import COGNITIVE_FUNCTIONS
    from brain.think.think_utils.selection.candidates import _load_action_defs
    _load_action_defs()
    shutil.copy(Path(brain.__file__).parent / "data" / "cognitive_functions.json",
                COGNITIVE_FUNCTIONS_LIST_FILE)
    pool = set(_load_action_defs()[0])
    assert {"probe_code_world", "find_unexpected_link", "assess_innovation_outcomes"} <= pool
    assert COGNITIVE_FUNCTIONS["probe_code_world"]["function"] is code_world.probe_code_world
