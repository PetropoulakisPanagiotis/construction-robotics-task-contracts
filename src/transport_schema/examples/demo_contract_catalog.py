"""Offline fixture-only registry and resource-resolution demonstration.

Run from transport_schema/: python3 examples/demo_contract_catalog.py
No hardware, ROS, real map registration, or execution admission is involved.
"""
from pathlib import Path
from tempfile import TemporaryDirectory

from backbone_contracts import (ContractCatalog, RobotProfile, RobotCapabilities,
                                SemanticZones, VerificationRule)
from backbone_contracts.storage.json_codec import strict_json_loads


root = Path(__file__).resolve().parent / 'contract_bundle'
profile = RobotProfile.load(root / 'robot_profiles/husky_base_01/robot_profile.json')
capabilities = RobotCapabilities.load(
    root / 'robot_profiles/husky_base_01/assets/capabilities/capabilities.json')
semantic = SemanticZones.load(root / 'semantic_zones/semantic_zones.json')
rule = VerificationRule.load(root / 'verification_rules/navigation.example.json')
resources = {}
for path in (root / 'environment_resources').glob('*.json'):
    document = strict_json_loads(path.read_text(encoding='utf-8'))
    resources[document['environment_id']] = document

print('Profile/capability static consistency:', profile.check_consistency(capabilities.to_dict()).decision)
print('Zone/environment static consistency:', semantic.check_consistency(resources).decision)
print('Navigation rule static consistency:', rule.check_consistency(capabilities.to_dict()).decision)
print('Zone resource candidates:', semantic.candidates('MATERIAL_ZONE_00', resources))
print('Declared verification providers:', rule.candidates(capabilities.to_dict()))

# Temporary registry avoids making an illustrative fixture a production profile. #
with TemporaryDirectory(prefix='offline_contracts_') as temp:
    catalog = ContractCatalog(temp)
    receipt = catalog.register('robot_profile', profile.to_dict())
    print('Offline historical revision:', receipt)
    assert catalog.revision('robot_profile', profile.robot_id,
                            profile.profile_revision) == profile.to_dict()
