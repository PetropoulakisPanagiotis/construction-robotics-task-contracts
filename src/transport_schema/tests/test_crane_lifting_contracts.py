"""Focused offline crane-contract fixtures; these do not drive crane actuators."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import json
import unittest

from backbone_contracts.schema_registry import SchemaRegistry
from backbone_contracts.validation.robot_profile_validator import RobotProfileValidator
from backbone_contracts.validation.task_contract_validator import TaskContractValidator


_DEMO = Path(__file__).resolve().parents[1] / 'demo'


def _fixture(path: str) -> dict:
    return json.loads((_DEMO / path).read_text())


class CraneLiftingContractsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schemas = SchemaRegistry()
        cls.profile = _fixture('robot_profile/crane_sim_01.json')
        cls.capabilities = _fixture('capabilities/crane_sim_01.json')
        cls.task = _fixture('tasks/lifting.json')

    def test_crane_profile_and_capability_references(self):
        self.assertFalse(self.schemas.validate_errors(self.profile, 'robot_profile.schema.json'))
        self.assertFalse(self.schemas.validate_errors(self.capabilities, 'capabilities.schema.json'))
        report = RobotProfileValidator().check(self.profile, capabilities=self.capabilities)
        self.assertTrue(report.valid, str(report))

    def test_all_four_examples_have_valid_task_structure(self):
        for file in ('lifting.json', 'lifting_cartesian.json',
                     'lifting_single_joint.json', 'lifting_hook_pose.json'):
            with self.subTest(file=file):
                task = _fixture('tasks/' + file)
                self.assertFalse(self.schemas.validate_errors(task, 'task.schema.json'))

    def test_trajectory_mode_is_rejected(self):
        task = deepcopy(self.task)
        task['lifting']['motion_target'] = {
            'target_type': 'joint_trajectory',
            'waypoints': [{'time_from_start_s': 0.0, 'joints': []}],
        }
        self.assertTrue(self.schemas.validate_errors(task, 'task.schema.json'))

    def test_unknown_lifting_limit_cannot_be_admitted(self):
        report = TaskContractValidator().check(
            self.task, profile=self.profile, capabilities=self.capabilities)
        self.assertEqual(report.decision, 'REVIEW_REQUIRED', str(report))
        self.assertTrue(any(f.severity == 'UNKNOWN' for f in report.findings))

    def test_cartesian_goal_requires_declared_motion_capability(self):
        task = _fixture('tasks/lifting_cartesian.json')
        report = TaskContractValidator().check(
            task, profile=self.profile, capabilities=self.capabilities)
        self.assertFalse(report.valid)
        self.assertTrue(any(f.code == 'TASK.LIFT_GOAL_MODE' for f in report.findings))

    def test_crane_state_context_tracks_declared_crane(self):
        from backbone_contracts.validation.robot_state_validator import RobotStateProfileContext
        context = RobotStateProfileContext.from_profile(self.profile)
        self.assertEqual(context.data['subsystems']['cranes'], ['crane_subsystem_01'])
        self.assertEqual(
            len(context.data['crane_joints'][0]['joint_definitions']), 3)

    def test_uncommandable_or_duplicate_joints_are_not_accepted(self):
        profile = deepcopy(self.profile)
        joints = profile['subsystems']['crane']['joint_definitions']
        profile['subsystems']['crane']['joint_definitions'].append(deepcopy(joints[0]))
        report = RobotProfileValidator().check(profile)
        self.assertFalse(report.valid)
        self.assertTrue(any(f.code == 'PROFILE.DUPLICATE_JOINT' for f in report.findings))


if __name__ == '__main__':
    unittest.main()
