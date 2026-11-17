"""Explicit, fail-closed registry of IMPLEMENTED resolution contracts.

Reserved YAML catalogs are not registrations. To add a document family, implement
its validator, reviewed rules/paths/context binding, sources, and consistency tests,
then explicitly register it here.
"""
from types import MappingProxyType
from ...errors import ConfigurationError
from .base import ResolutionContract
from .robot_state import ROBOT_STATE
from .domain import domain_contract

CONTRACTS = MappingProxyType({'robot_state': ROBOT_STATE,
    **{family: domain_contract(family) for family in (
        'robot_profile', 'capabilities', 'operating_context',
        'semantic_zones', 'environment_resource', 'spatial_registration', 'verification_rule',
        'task', 'command', 'feedback', 'issue_policies', 'verification_policy',
        'evidence_record', 'composite_execution')}})


def get_contract(document_type: str) -> ResolutionContract:
    try:
        return CONTRACTS[document_type]
    except (KeyError, TypeError) as exc:
        raise ConfigurationError(f'Unsupported resolution document type: {document_type}') from exc


__all__ = ['CONTRACTS', 'ResolutionContract', 'get_contract']
