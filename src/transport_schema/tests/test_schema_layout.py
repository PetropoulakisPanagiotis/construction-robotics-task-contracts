"""Regression checks: folder organization must not change contract semantics."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from backbone_contracts import SchemaRegistry


ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ROOT / "schema"
EXAMPLES = ROOT / "examples" / "robot_states"


def test_canonical_entrypoint_composes_local_typed_subsystems():
    r = SchemaRegistry()
    root = r.schemas["robot_state.schema.json"]
    assert root["$id"] == "robot_state/robot_state.schema.json"
    assert root["properties"]["subsystems"]["properties"]["mobile_base"]["$ref"] == "subsystems/mobile_base.schema.json"
    assert root["properties"]["attachments"]["items"]["$ref"] == "attachments/attachment.schema.json"
    assert {
        "common.schema.json", "robot_state.schema.json", "mobile_base.schema.json",
        "manipulator.schema.json", "gripper.schema.json", "power.schema.json",
        "attachment.schema.json", "robot_state_profile_context.schema.json",
        "resolution_sources.schema.json", "resolution_defaults.schema.json",
        "robot_state_sources.schema.json", "robot_state_defaults.schema.json",
        "resolution_policy.schema.json", "resolution_policy_catalog.schema.json", "resolution_rules.schema.json",
        "resolution_policy_selection.schema.json",
        "resolution_contract_binding.schema.json",
        "robot_state_validation_config.schema.json",
    }.issubset(set(r.schemas))
    assert "robot_profile.schema.json" in r.schemas
    assert "robot_operating_context.schema.json" in r.schemas


def test_explicit_schema_directory_equivalent_to_packaged_registry():
    implicit, explicit = SchemaRegistry(), SchemaRegistry(SCHEMAS)
    assert implicit.schemas == explicit.schemas
    for file in EXAMPLES.glob("robot_state.*.json"):
        obj = json.loads(file.read_text())
        assert not implicit.validate_errors(obj, 'robot_state.schema.json'), file
        assert not explicit.validate_errors(obj, 'robot_state.schema.json'), file


def test_nested_ref_constraints_enforced():
    r = SchemaRegistry()
    obj = json.loads((EXAMPLES / "robot_state.fixed_arm.json").read_text())
    invalid = deepcopy(obj)
    invalid["subsystems"]["manipulators"][0]["joint_state_status"] = "INVENTED"
    assert r.validate_errors(invalid, 'robot_state.schema.json'), "Nested manipulator must not bypass $ref validation"
    invalid2 = deepcopy(obj)
    invalid2["subsystems"]["power"] = {"status": "OK"}
    assert r.validate_errors(invalid2, 'robot_state.schema.json'), "Old nested power report must be rejected"


def test_schema_registry_rejects_duplicate_logical_names(tmp_path):
    # Different folders with the same basename would otherwise silently collide.
    for directory in (tmp_path / "one", tmp_path / "two"):
        directory.mkdir()
        (directory / "same.schema.json").write_text(json.dumps({
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$id": f"{directory.name}/same.schema.json", "type": "object",
        }))
    with pytest.raises(ValueError, match="Duplicate schema name"):
        SchemaRegistry(tmp_path)
