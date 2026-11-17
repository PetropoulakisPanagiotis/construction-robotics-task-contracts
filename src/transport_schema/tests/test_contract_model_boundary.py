"""Contract-neutral document-model boundary and robot-state default validation."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest

from backbone_contracts import ContractValidationError, RobotState
from backbone_contracts.base import ContractModel
from backbone_contracts.validation.result import ValidationReport


class FixtureDocumentValidator:
    """Unrelated document validator; deliberately not a RobotStateValidator."""

    def __init__(self):
        self.contexts = []

    def check(self, data, *, context=None):
        self.contexts.append(context)
        report = ValidationReport()
        if 'name' not in data or not isinstance(data['name'], str):
            report.add('structure', 'ERROR', 'TEST.NAME', 'A name is required', 'name', True)
        return report


def test_base_requires_explicit_validator_even_when_validation_disabled():
    assert ContractModel.schema_name is None
    with pytest.raises(TypeError, match='requires an explicit validator'):
        ContractModel({'name': 'example'})
    with pytest.raises(TypeError, match='requires an explicit validator'):
        ContractModel({'name': 'example'}, validate=False)
    with pytest.raises(TypeError, match='requires an explicit validator'):
        ContractModel.from_dict({'name': 'example'})


def test_generic_base_works_with_non_robot_state_validator_and_context():
    validator = FixtureDocumentValidator()
    model = ContractModel.from_dict({'name': 'initial'}, validator=validator)
    assert model.schema_name is None
    assert model.to_dict() == {'name': 'initial'}

    ctx = {'kind': 'test-document'}
    model.update({'name': 'accepted'}, context=ctx)
    assert validator.contexts[-1] is ctx
    assert model.require_value('name') == 'accepted'
    assert model.clone().get_value('name') == 'accepted'

    with pytest.raises(ContractValidationError, match='TEST.NAME'):
        model.delete_value('name')
    assert model.get_value('name') == 'accepted'  # rejected edits are transactional
    with pytest.raises(ContractValidationError):
        ContractModel({'other': 1}, validator=validator)


def test_generic_base_has_no_robot_state_specific_imports():
    import backbone_contracts.base as base_module
    assert not hasattr(base_module, 'RobotStateValidator')
    assert not hasattr(base_module, 'StateContext')


def test_robot_state_explicitly_keeps_its_default_validator_and_model_api():
    path = Path(__file__).resolve().parents[1] / 'examples' / 'robot_states' / 'robot_state.husky_fixed.json'
    original = RobotState.load(path)
    from_dict = RobotState.from_dict(original.to_dict())
    clone = original.clone()

    for state in (original, from_dict, clone):
        assert type(state) is RobotState
        assert state.schema_name == 'robot_state.schema.json'
        assert state.validate().valid
    candidate = deepcopy(original.to_dict())
    candidate['robot_id'] = 4  # schema type error, even without explicit validator injection
    with pytest.raises(ContractValidationError):
        RobotState(candidate)
    with pytest.raises(ContractValidationError):
        from_dict.update({'robot_id': 4})
    assert from_dict.robot_id == original.robot_id


def test_robot_state_profile_binding_survives_edits_clone_save_and_roundtrip(tmp_path):
    from backbone_contracts.validation.robot_state_validator import StateContext, RobotStateProfileContext
    from backbone_contracts.errors import ContractValidationError
    root = Path(__file__).resolve().parents[1] / 'examples'
    profile = RobotStateProfileContext.load(root / 'robot_states/profile_contexts/husky_swappable.profile_context.json')
    ctx = StateContext(profile=profile)
    state = RobotState.load(root / 'robot_states/robot_state.husky_swappable.json', context=ctx)
    original = state.to_dict()
    # This formerly succeeded with context silently dropped.
    with pytest.raises(ContractValidationError, match='STATE.ATTACHMENT_MOUNT_SET'):
        state.set_attachments([{'mount_id': 'bogus', 'status': 'EMPTY', 'observed_at': '2026-10-19T12:00:00Z'}])
    assert state.to_dict() == original
    with pytest.raises(ContractValidationError):
        state.update({'attachments': [{'mount_id': 'bogus', 'status': 'EMPTY', 'observed_at': '2026-10-19T12:00:00Z'}]})
    with pytest.raises(ContractValidationError):
        state.delete_value('attachments')
    clone = state.clone()
    with pytest.raises(ContractValidationError):
        clone.set_attachments([{'mount_id': 'bogus', 'status': 'EMPTY', 'observed_at': '2026-10-19T12:00:00Z'}])
    # Explicitly replacing the context is not an implicit permission downgrade.
    with pytest.raises(ValueError, match='bound validation context'):
        state.update({'status_message': 'test'}, context=StateContext())
    state.set_attachments([{'mount_id': 'base_platform', 'status': 'EMPTY', 'observed_at': '2026-10-19T12:00:00Z'}])
    dest = tmp_path / 'offline.json'
    state.save(dest)
    reread = RobotState.load(dest, context=ctx)
    assert reread.attachments[0]['status'] == 'EMPTY'
    # Even if someone manages to stage mutated data, save validates bound context.
    state._data['attachments'] = [{'mount_id': 'bogus', 'status': 'EMPTY', 'observed_at': '2026-10-19T12:00:00Z'}]
    with pytest.raises(ContractValidationError):
        state.save(tmp_path / 'bad.json')
    assert not (tmp_path / 'bad.json').exists()


def test_context_can_be_bound_during_first_successful_edit_or_save(tmp_path):
    from backbone_contracts.validation.robot_state_validator import StateContext, RobotStateProfileContext
    root = Path(__file__).resolve().parents[1] / 'examples'
    ctx = StateContext(profile=RobotStateProfileContext.load(root / 'robot_states/profile_contexts/husky_swappable.profile_context.json'))
    original = RobotState.load(root / 'robot_states/robot_state.husky_swappable.json')
    original.update({'status_message': 'Offline change'}, context=ctx)
    with pytest.raises(ContractValidationError):
        original.update({'attachments': [{'mount_id': 'bogus', 'status': 'EMPTY', 'observed_at': '2026-10-19T12:00:00Z'}]})
    another = RobotState.load(root / 'robot_states/robot_state.husky_swappable.json')
    another.save(tmp_path / 'accepted.json', context=ctx)
    with pytest.raises(ContractValidationError):
        another.update({'attachments': [{'mount_id': 'bogus', 'status': 'EMPTY', 'observed_at': '2026-10-19T12:00:00Z'}]})


def test_unbound_model_remains_validatable_offline_without_profile():
    root = Path(__file__).resolve().parents[1] / 'examples'
    model = RobotState.load(root / 'robot_states/robot_state.husky_swappable.json')
    model.set_attachments([{'mount_id': 'bogus', 'status': 'EMPTY', 'observed_at': '2026-10-19T12:00:00Z'}])
    assert model.validate().valid  # structural validity only, not registered acceptance


def test_runtime_service_requires_registered_revision(tmp_path):
    import json
    from backbone_contracts.state.service import RobotStateService
    from backbone_contracts.storage.json_store import JsonStore
    from backbone_contracts.errors import ConfigurationError
    from backbone_contracts.storage.registry_paths import RegistryPaths
    root = Path(__file__).resolve().parents[1]
    fixture = json.loads((root / 'examples/robot_states/robot_state.husky_fixed.json').read_text())
    model = RobotState.from_dict(fixture)
    with pytest.raises(ConfigurationError, match='requires a profile repository'):
        RobotStateService(tmp_path / 'latest.json').accept(model)
    assert not hasattr(JsonStore(), 'accept_snapshot')
    assert not (tmp_path / 'latest.json').exists()
    from backbone_contracts.storage.profile_repository import ProfileRepository
    from backbone_contracts.validation.robot_state_validator import RobotStateProfileContext
    registered = RobotStateProfileContext.load(root / 'examples/robot_states/profile_contexts/husky_fixed.profile_context.json')
    ProfileRepository(tmp_path).register_revision(registered)
    service = RobotStateService.for_registered_robot(tmp_path, 'husky_01')
    accepted = service.accept(model)
    assert accepted.robot_id == 'husky_01'
    assert service.current().robot_id == 'husky_01'
    # Accepted objects cannot silently lose profile checks either.
    with pytest.raises(ContractValidationError):
        accepted.update({'subsystems.manipulators': [{'manipulator_id':'bogus',
                      'motion_state':'UNKNOWN','joint_state_status':'UNKNOWN'}]})
    wrong = model.to_dict()
    wrong['profile_revision'] = 'config_99'
    with pytest.raises(FileNotFoundError):
        service.accept(RobotState.from_dict(wrong))
