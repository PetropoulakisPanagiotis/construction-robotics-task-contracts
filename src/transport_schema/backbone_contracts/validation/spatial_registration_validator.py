"""Structural and resource-bound spatial registration checks; never trust status text."""
from __future__ import annotations

import math
from typing import Any, Mapping

from ..types.enums import Severity
from .result import ValidationReport
from .schema_validator import SchemaValidator


SPATIAL_ASSET_TYPES = frozenset({'2d_occupancy_grid', '3d_pointcloud', '3d_octomap'})


def check_endpoint(endpoint: Mapping[str, Any], *, resources: Mapping[str, Mapping[str, Any]],
                   bim_context: Mapping[str, Any] | None = None) -> list[str]:
    """Check an endpoint against supplied resource metadata, not physical coordinates."""
    if endpoint['resource_type'] == 'bim_model':
        if bim_context is None or (endpoint['resource_id'], endpoint['resource_revision']) != (
                bim_context.get('model_ref'), bim_context.get('revision_ref')):
            return [f"BIM model/revision {endpoint['resource_id']}/{endpoint['resource_revision']} not declared in semantic BIM context"]
        if endpoint['frame_id'] != bim_context.get('frame_id'):
            return ['BIM coordinate frame does not match the declared model frame']
        # BIM model references are declarations; there is no authoritative BIM asset registry here.
        return []
    environment_id = endpoint['resource_id']
    environment = resources.get(environment_id)
    if environment is None:
        return [f'Unknown environment resource {environment_id}']
    if environment['revision'] != endpoint['resource_revision']:
        return [f'{environment_id}: environment revision mismatch']
    asset_id = endpoint['asset_id']
    asset = environment['assets'].get(asset_id)
    if asset is None:
        return [f'{environment_id}: unknown asset {asset_id}']
    errors = []
    if asset['type'] not in SPATIAL_ASSET_TYPES:
        errors.append(f'{environment_id}/{asset_id}: not a registered spatial map asset type')
    if asset.get('frame_id') != endpoint['frame_id']:
        errors.append(f'{environment_id}/{asset_id}: coordinate frame mismatch')
    return errors


def check_transform(document: Mapping[str, Any]) -> list[str]:
    """Check transform numerics independently of JSON Schema, including finite floats."""
    transform = document['transform']
    xyz, quat = transform['translation_m'], transform['rotation_xyzw']
    if not all(type(x) in (float, int) and math.isfinite(x) for x in (*xyz, *quat)):
        return ['Transform must contain only finite numeric values']
    norm = math.sqrt(sum(x*x for x in quat))
    if not math.isfinite(norm) or abs(norm - 1.0) > 1e-5:
        return ['Rotation quaternion must be unit-normalized']
    if document['source'] == document['target']:
        return ['Source and target must be different resource-bound endpoints']
    return []


class SpatialRegistrationValidator:
    """Validate declarations; external authenticated evidence is needed for acceptance."""

    def __init__(self, schemas: SchemaValidator | None = None):
        self.schemas = schemas or SchemaValidator()

    def check(self, document: Mapping[str, Any], *,
              resources: Mapping[str, Mapping[str, Any]] | None = None,
              bim_context: Mapping[str, Any] | None = None,
              local_only: bool = False) -> ValidationReport:
        report = self.schemas.check(document, 'spatial_registration.schema.json')
        if not report.valid:
            return report
        for message in check_transform(document):
            report.add('consistency', Severity.ERROR.value, 'REGISTRATION.TRANSFORM', message, blocking=True)
        metrics = document['verification'].get('metrics', {})
        for name, value in metrics.items():
            if name != 'independent_check_count' and not math.isfinite(value):
                report.add('consistency', Severity.ERROR.value, 'REGISTRATION.METRICS',
                           f'{name} must be finite', blocking=True)
        if ('rms_position_error_m' in metrics and 'max_position_error_m' in metrics and
                metrics['rms_position_error_m'] > metrics['max_position_error_m']):
            report.add('consistency', Severity.ERROR.value, 'REGISTRATION.METRICS',
                       'RMS positional error cannot exceed maximum positional error', blocking=True)
        if local_only:
            return report
        if resources is not None:
            for doc in resources.values():
                report.extend(self.schemas.check(doc, 'environment_resource.schema.json'))
            if not report.valid:
                return report
            for name in ('source', 'target'):
                endpoint = document[name]
                if endpoint['resource_type'] == 'bim_model' and bim_context is None:
                    report.add('reference', Severity.UNKNOWN.value, 'REGISTRATION.BIM_UNRESOLVED',
                               'BIM model/frame declaration not independently resolved')
                    continue
                for message in check_endpoint(endpoint, resources=resources, bim_context=bim_context):
                    report.add('reference', Severity.ERROR.value, 'REGISTRATION.RESOURCE',
                               f'{name}: {message}', blocking=True)
        else:
            report.add('reference', Severity.UNKNOWN.value, 'REGISTRATION.RESOURCES_UNCHECKED',
                       'Registration endpoints not checked against supplied resources')
        report.add('verification', Severity.UNKNOWN.value, 'REGISTRATION.EVIDENCE_UNTRUSTED',
                   'Status, quality metrics and evidence_refs are declarations only; an independent '
                   'trusted registration assessment is required before using this transform')
        return report
