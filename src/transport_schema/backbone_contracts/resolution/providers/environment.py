"""Resolve declared zone/topology associations; never authorize navigation.
"""
from __future__ import annotations

from ...validation.environment_checks import _ancestors, _candidate_resources

def resolve_zone_resources(zone_ref: str, semantic: dict,
                           resources: dict[str, dict], registrations: dict[str, dict] | None = None) -> dict:
    """Candidate assets in the zone's declared geometry frame; not TF proof."""
    zone = semantic['zones'].get(zone_ref)
    if zone is None:
        raise ValueError(f'unknown zone_ref: {zone_ref}')
    top_ref, frame_id = zone['topology_ref'], zone['geometry_frame_id']
    topology = semantic['topology']
    if top_ref not in topology:
        raise ValueError(f'{zone_ref}: unknown topology_ref {top_ref}')
    parents, errors = _ancestors(topology)
    if errors:
        raise ValueError('invalid topology: ' + '; '.join(errors))
    candidates = _candidate_resources(top_ref, topology, resources, parents)
    endpoint = zone['geometry_resource_ref']
    candidate_ids = {doc['environment_id'] for doc in candidates}
    registration_candidates = [
        {'registration_id': r['registration_id'], 'revision': r['revision'],
         'target': r['target'], 'registration_usable': False}
        for r in (registrations or {}).values()
        if r.get('source') == endpoint and r.get('target', {}).get('resource_type') == 'environment_resource'
        and r['target']['resource_id'] in candidate_ids
        and r['target']['resource_id'] in resources
        and resources[r['target']['resource_id']]['revision'] == r['target']['resource_revision']
        and r['target']['asset_id'] in resources[r['target']['resource_id']]['assets']
        and resources[r['target']['resource_id']]['assets'][r['target']['asset_id']].get('frame_id') == r['target']['frame_id']]
    return {'zone_ref': zone_ref, 'topology_ref': top_ref,
            'geometry_resource_ref': endpoint,
            'registration_candidates': sorted(registration_candidates,
                                              key=lambda r: (r['registration_id'], r['revision'])),
            'geometry_frame_id': frame_id,
            'associated_environment_refs': sorted(d['environment_id'] for d in candidates),
            'environment_revisions': {d['environment_id']: d['revision'] for d in candidates},
            'same_frame_assets': sorted(
                ({'resource_ref': {'environment_ref': d['environment_id'], 'asset_ref': aid},
                  'environment_revision': d['revision'], 'frame_id': a['frame_id']}
                 for d in candidates for aid, a in d['assets'].items()
                 if (endpoint['resource_type'] == 'environment_resource' and
                     d['environment_id'] == endpoint['resource_id'] and
                     d['revision'] == endpoint['resource_revision'] and
                     aid == endpoint['asset_id'] and a.get('frame_id') == frame_id)),
                key=lambda item: (item['resource_ref']['environment_ref'], item['resource_ref']['asset_ref']))}

def resolve_topology_resources(topology_ref: str, semantic: dict,
                               resources: dict[str, dict]) -> dict:
    """All candidate contexts for a topology entity; no automatic map selection."""
    topology = semantic['topology']
    if topology_ref not in topology:
        raise ValueError(f'unknown topology_ref: {topology_ref}')
    parents, errors = _ancestors(topology)
    if errors:
        raise ValueError('invalid topology: ' + '; '.join(errors))
    candidates = _candidate_resources(topology_ref, topology, resources, parents)
    return {'topology_ref': topology_ref,
            'associated_environment_refs': sorted(d['environment_id'] for d in candidates),
            'environment_revisions': {d['environment_id']: d['revision'] for d in candidates}}
