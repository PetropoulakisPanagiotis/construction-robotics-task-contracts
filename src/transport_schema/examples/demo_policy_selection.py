"""Optional per-property resolution modes; no source measurements invented."""
from pathlib import Path
from copy import deepcopy
import json

from backbone_contracts.resolution import ResolutionEngine, load_policy_selection

HERE = Path(__file__).resolve().parent

def main():
    document = json.loads((HERE / 'robot_states/robot_state.husky_fixed.json').read_text(encoding='utf-8'))
    document.pop('status_message', None)
    document['subsystems']['mobile_base'].pop('motion_state')

    # The packaged YAML is an opt-in demonstration, not a project-wide default.
    selection = load_policy_selection('robot_state')
    result = ResolutionEngine(policy_selection=selection, document_type='robot_state').resolve(deepcopy(document))
    print('Global policy:', selection.default_mode)
    print('Status message policy:', selection.effective_mode('status_message'))
    print('Motion state policy:', selection.effective_mode('subsystems.mobile_base.motion_state'))
    print('Resolved motion state:', result.candidate['subsystems']['mobile_base'].get('motion_state'))
    print('Snapshot outcome:', result.snapshot_outcome)
    for action in result.actions:
        if action.outcome == 'APPLIED':
            print('Applied:', action.path, action.action, action.policy_mode, action.policy_origin)

if __name__ == '__main__':
    main()
