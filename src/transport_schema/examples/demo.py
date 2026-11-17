"""Offline-only demo: manual edit and profile-context validation."""
from __future__ import annotations
from pathlib import Path
from tempfile import TemporaryDirectory

from backbone_contracts import RobotState, RobotStateProfileContext, StateContext

HERE = Path(__file__).resolve().parent


def main() -> None:
    profile = RobotStateProfileContext.load(
        HERE / 'robot_states/profile_contexts/husky_swappable.profile_context.json'
    )
    context = StateContext(profile=profile)
    state = RobotState.load(HERE / 'robot_states/robot_state.husky_swappable.json', context=context)
    print('Robot:', state.robot_id)
    print('Reported attachment:', state.attachments)
    # This is a synthetic *document* edit, NOT a new robot observation.
    state.set_attachments([{'mount_id': 'base_platform', 'status': 'EMPTY',
                            'observed_at': state.to_dict()['timestamp']}], context=context)
    with TemporaryDirectory(prefix='robot_state_demo_') as d:
        path = Path(d) / 'offline_state.json'
        state.save(path, context=context)
        reread = RobotState.load(path, context=context)
        print('Manually edited attachment:', reread.attachments)
        print('Document:', reread.validate(context=context).decision)

if __name__ == '__main__':
    main()
