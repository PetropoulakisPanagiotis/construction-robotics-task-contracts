"""Domain-local consistency checks usable without referenced documents.

These follow JSON Schema validation. Missing cross-file dependencies remain
unassessed, and neither local nor cross-file checks authorize execution.
"""
from __future__ import annotations

from typing import Any, Mapping

from ..types.enums import Severity
from .environment_checks import (_ancestors, _check_polygon, _safe_uri,
                                 check_geometry)
from .profile_checks import cyclic_dependencies
from .result import ValidationReport


def check_capability_local(document: Mapping[str, Any]) -> ValidationReport:
    report = ValidationReport()
    profiles = document['capability_profiles']
    for error in cyclic_dependencies(profiles):
        report.add('consistency', Severity.ERROR.value, 'CAPABILITY.DEPENDENCY',
                   error, blocking=True)
    inspection = profiles.get('inspection')
    if inspection:
        source_ids = [source['source_id'] for source in inspection['data_sources']]
        if len(source_ids) != len(set(source_ids)):
            report.add('consistency', Severity.ERROR.value, 'CAPABILITY.INSPECTION_SOURCE_ID',
                       'Inspection source_id values must be unique', blocking=True)
    nav = profiles.get('navigation')
    if nav:
        footprint = nav['navigation_footprint'].get('polygon_xy_m')
        if footprint is not None:
            for message in _check_polygon(footprint, 'navigation_footprint'):
                report.add('consistency', Severity.ERROR.value, 'CAPABILITY.FOOTPRINT',
                           message, blocking=True)
    return report


def check_semantic_local(document: Mapping[str, Any]) -> ValidationReport:
    report = ValidationReport()
    topology, zones = document['topology'], document['zones']
    _, errors = _ancestors(topology)
    if set(topology) & set(zones):
        errors.append('Topology and operational zone IDs collide')
    for zone_id, zone in zones.items():
        if zone['geometry_frame_id'] != zone['geometry_resource_ref']['frame_id']:
            errors.append(f'{zone_id}: geometry frame disagrees with resource-bound frame')
        if zone['topology_ref'] not in topology:
            errors.append(f'{zone_id}: missing topology_ref {zone["topology_ref"]}')
        errors.extend(check_geometry(zone['extent'], zone_id))
    for message in errors:
        report.add('consistency', Severity.ERROR.value, 'SEMANTIC.LOCAL',
                   message, blocking=True)
    return report


def check_resource_local(document: Mapping[str, Any]) -> ValidationReport:
    report = ValidationReport()
    assets = document['assets']
    for name, asset in assets.items():
        if not _safe_uri(asset['uri']):
            report.add('consistency', Severity.ERROR.value, 'ENVIRONMENT.ASSET_URI',
                       f'{name}: unsafe asset URI', name, True)
        for ref in asset.get('derived_from_refs', []):
            if ref not in assets or ref == name:
                report.add('consistency', Severity.ERROR.value, 'ENVIRONMENT.ASSET_REF',
                           f'{name}: unknown or self-referencing source {ref}', name, True)
    active, done = set(), set()

    def visit(name):
        if name in active:
            report.add('consistency', Severity.ERROR.value, 'ENVIRONMENT.ASSET_CYCLE',
                       f'Asset provenance cycle at {name}', name, True)
            return
        if name in done:
            return
        active.add(name)
        for ref in assets[name].get('derived_from_refs', []):
            if ref in assets:
                visit(ref)
        active.remove(name)
        done.add(name)

    for name in assets:
        visit(name)
    return report
