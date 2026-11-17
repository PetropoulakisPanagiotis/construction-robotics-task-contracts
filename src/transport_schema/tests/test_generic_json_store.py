"""JSON storage is independent of the robot-state document implementation."""
from __future__ import annotations

from pathlib import Path

import pytest

from backbone_contracts.base import ContractModel
from backbone_contracts.errors import ContractValidationError
from backbone_contracts.storage.json_store import JsonStore
from backbone_contracts.validation.result import ValidationReport


class SampleValidator:
    def check(self, data, *, context=None):
        report = ValidationReport()
        if data.get('kind') != 'sample':
            report.add('structure', 'ERROR', 'SAMPLE.KIND', 'Wrong document type', blocking=True)
        if not isinstance(data.get('value'), int) or isinstance(data.get('value'), bool):
            report.add('structure', 'ERROR', 'SAMPLE.VALUE', 'Expected integer', blocking=True)
        if context is not None and context != 'allowed':
            report.add('semantic', 'ERROR', 'SAMPLE.CONTEXT', 'Wrong validation context', blocking=True)
        return report


class SampleContract(ContractModel):
    pass


def test_non_robot_contract_create_read_edit(tmp_path: Path):
    store = JsonStore(SampleValidator())
    target = tmp_path / 'sample.json'
    store.save(target, {'kind': 'sample', 'value': 1}, context='allowed')
    assert store.read(target, context='allowed')['value'] == 1
    store.edit(target, {'value': 2}, model_cls=SampleContract, context='allowed')
    assert store.read(target, context='allowed')['value'] == 2

    prior = target.read_bytes()
    with pytest.raises(ContractValidationError):
        store.edit(target, {'value': 'bad'}, model_cls=SampleContract, context='allowed')
    assert target.read_bytes() == prior

    with pytest.raises(ContractValidationError):
        store.read(target, context='denied')


def test_missing_validator_does_not_silently_skip_validation(tmp_path: Path):
    store = JsonStore()
    target = tmp_path / 'sample.json'
    with pytest.raises(ValueError, match='contract-specific validator'):
        store.save(target, {'kind': 'sample', 'value': 1})
    assert not target.exists()
    with pytest.raises(ValueError, match='contract-specific validator'):
        store.edit(target, {'value': 2}, model_cls=SampleContract)
    store_with_validator = JsonStore(SampleValidator())
    store_with_validator.save(target, {'kind': 'sample', 'value': 1})
    assert store.read(target, validate=False)['value'] == 1
    with pytest.raises(ValueError, match='contract-specific validator'):
        store.read(target)


def test_edit_requires_model_type(tmp_path: Path):
    store = JsonStore(SampleValidator())
    target = tmp_path / 'sample.json'
    store.save(target, {'kind': 'sample', 'value': 1})
    with pytest.raises(TypeError, match='ContractModel subclass'):
        store.edit(target, {'value': 2}, model_cls=dict)
    assert store.read(target)['value'] == 1
