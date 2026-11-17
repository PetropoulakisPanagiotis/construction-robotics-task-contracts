"""Registered acceptance is owned by the service; observed values stay evidence-based."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from backbone_contracts import RobotState, RobotStateValidator, RobotStateProfileContext, StateContext
from backbone_contracts.errors import ContractValidationError, SnapshotConflictError
from backbone_contracts.state.service import RobotStateService
from backbone_contracts.storage.json_store import JsonStore
from backbone_contracts.storage.registry_paths import RegistryPaths
from backbone_contracts.storage.profile_repository import ProfileRepository

EX = Path(__file__).resolve().parents[1] / "examples" / "robot_states"


def fixture(name):
    return json.loads((EX / name).read_text(encoding="utf-8"))


def register_context(root: Path, name: str):
    profile = RobotStateProfileContext.load(EX / "profile_contexts" / f"{name}.profile_context.json")
    ProfileRepository(root).register_revision(profile)
    return profile


def test_offline_jsonstore_has_no_registered_acceptance_api():
    assert not hasattr(JsonStore(), "accept_snapshot")


def test_registered_acceptance_rejects_unregistered_profile_even_with_offline_context(tmp_path):
    doc = fixture("robot_state.fixed_arm.json")
    offline_profile = RobotStateProfileContext.load(EX / "profile_contexts/fixed_arm.profile_context.json")
    service = RobotStateService.for_registered_robot(tmp_path, doc["robot_id"])
    with pytest.raises(FileNotFoundError):
        service.accept(RobotState.from_dict(doc, context=StateContext(profile=offline_profile)))
    assert not service.path.exists()


def test_joint_id_profile_mismatch_rejected_without_optional_coverage(tmp_path):
    doc = fixture("robot_state.fixed_arm.json")
    profile = register_context(tmp_path, "fixed_arm")
    doc["subsystems"]["manipulators"][0]["joints"][0]["joint_name"] = "ghost_joint"
    report = RobotStateValidator().check(doc, context=StateContext(profile=profile))
    assert not report.valid
    assert any(f.code == "STATE.UNREGISTERED_JOINT" and f.blocking for f in report.findings)
    service = RobotStateService.for_registered_robot(tmp_path, doc["robot_id"])
    with pytest.raises(ContractValidationError):
        service.accept(RobotState.from_dict(doc))
    assert not service.path.exists()


def test_partial_known_joint_list_is_allowed_when_names_are_registered(tmp_path):
    doc = fixture("robot_state.fixed_arm.json")
    profile = register_context(tmp_path, "fixed_arm")
    assert RobotStateValidator().check(doc, context=StateContext(profile=profile)).valid


def test_known_velocity_requires_observed_at_but_unknown_velocity_does_not():
    doc = fixture("robot_state.husky_fixed.json")
    vel = doc["subsystems"]["mobile_base"]["velocity"]
    vel.pop("observed_at")
    assert not RobotStateValidator().check(doc).valid
    vel.clear()
    vel["status"] = "UNKNOWN"
    assert RobotStateValidator().check(doc).valid


def test_registered_acceptance_checks_order_under_lock(tmp_path):
    doc = fixture("robot_state.husky_fixed.json")
    register_context(tmp_path, "husky_fixed")
    service = RobotStateService.for_registered_robot(tmp_path, doc["robot_id"])
    service.accept(RobotState.from_dict(doc))
    with pytest.raises(SnapshotConflictError):
        service.accept(RobotState.from_dict(doc))
    later = deepcopy(doc)
    later["sequence"] += 1
    later["timestamp"] = "2026-10-19T12:00:01Z"
    service.accept(RobotState.from_dict(later))
    assert service.current().sequence == later["sequence"]


def test_resolution_requests_real_velocity_timestamp_without_fabricating_one():
    from backbone_contracts.resolution import ResolutionEngine
    doc = fixture("robot_state.husky_fixed.json")
    doc["subsystems"]["mobile_base"]["velocity"].pop("observed_at")
    result = ResolutionEngine("ASSISTED", document_type='robot_state').resolve(doc)
    assert result.snapshot_outcome == "REJECT_SNAPSHOT"
    assert any(a.action == "REQUEST_SOURCE" and
               a.path == "subsystems.mobile_base.velocity.observed_at" for a in result.actions)
    assert "observed_at" not in result.candidate["subsystems"]["mobile_base"]["velocity"]


def test_offline_store_cannot_write_registered_runtime_path(tmp_path):
    doc = fixture("robot_state.husky_fixed.json")
    path = RegistryPaths(tmp_path).latest_robot_state(doc["robot_id"])
    store = JsonStore(RobotStateValidator())
    with pytest.raises(ValueError, match="RobotStateService.accept"):
        store.save(path, doc, overwrite=True)
    with pytest.raises(ValueError, match="RobotStateService.accept"):
        store.edit(path, {"operational_state": "PAUSED"}, model_cls=RobotState)
    assert not path.exists()
    # Ordinary offline file persistence remains available.
    offline = tmp_path / "scratch.json"
    store.save(offline, doc)
    assert offline.exists()
