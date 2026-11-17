"""Offline semantic geometry and cross-file environment-resource checks.

All checks run after JSON Schema validation; they do not establish map registration.
"""
from __future__ import annotations

from collections import Counter
import math
from pathlib import Path, PurePosixPath

EPS = 1e-9
MAX_GEOMETRY_COORDINATE_M = 1e9  # Reject implausibly large input before unstable products.

def _cross2(a, b, c):
    return (b[0]-a[0]) * (c[1]-a[1]) - (b[1]-a[1]) * (c[0]-a[0])

def _intersection(a, b, c, d):
    def on_edge(p, q, r):
        return (abs(_cross2(p, q, r)) <= EPS and
                min(p[0], q[0])-EPS <= r[0] <= max(p[0], q[0])+EPS and
                min(p[1], q[1])-EPS <= r[1] <= max(p[1], q[1])+EPS)
    ac, ad, ca, cb = _cross2(a,b,c), _cross2(a,b,d), _cross2(c,d,a), _cross2(c,d,b)
    return ((ac * ad < -EPS and ca * cb < -EPS) or on_edge(a,b,c) or
            on_edge(a,b,d) or on_edge(c,d,a) or on_edge(c,d,b))

def _check_polygon(vertices, label):
    try:
        vertices = [tuple(p) for p in vertices]
        if any(len(p) != 2 or any(isinstance(x, bool) or not isinstance(x, (int, float))
                or not math.isfinite(x) or abs(x) > MAX_GEOMETRY_COORDINATE_M for x in p)
                for p in vertices):
            return [f'{label}: invalid/overflow-prone polygon coordinate']
    except (TypeError, ValueError, OverflowError):
        return [f'{label}: invalid polygon coordinate']
    n = len(vertices)
    if len(set(vertices)) != n:
        return [f'{label}: repeated polygon vertex']
    for i in range(n):
        a, b = vertices[i], vertices[(i+1) % n]
        if math.dist(a, b) <= EPS:
            return [f'{label}: zero-length polygon edge']
        for j in range(i+1, n):
            if j == (i+1) % n or i == (j+1) % n:
                continue
            c, d = vertices[j], vertices[(j+1) % n]
            if _intersection(a, b, c, d):
                return [f'{label}: self-intersecting polygon']
    area2 = sum(vertices[i][0]*vertices[(i+1) % n][1] -
                vertices[(i+1) % n][0]*vertices[i][1] for i in range(n))
    return [f'{label}: zero-area polygon'] if abs(area2) <= EPS else []

def _cross3(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])

def _check_mesh(vertices, faces, label):
    try:
        v = [tuple(p) for p in vertices]
        if any(len(p) != 3 or any(isinstance(x, bool) or not isinstance(x, (int, float))
                or not math.isfinite(x) or abs(x) > MAX_GEOMETRY_COORDINATE_M for x in p)
                for p in v):
            return [f'{label}: invalid/overflow-prone mesh coordinate']
    except (TypeError, ValueError, OverflowError):
        return [f'{label}: invalid mesh coordinate']
    if len(v) != len(set(v)):
        return [f'{label}: duplicate mesh vertices']
    edges, directions, used = Counter(), Counter(), set()
    volume6 = 0.0
    for face in faces:
        if len(set(face)) != 3 or any(i >= len(v) or i < 0 for i in face):
            return [f'{label}: invalid triangle vertex indices']
        used.update(face)
        a, b, c = (v[i] for i in face)
        ab, ac = tuple(b[k]-a[k] for k in range(3)), tuple(c[k]-a[k] for k in range(3))
        if math.dist(_cross3(ab, ac), (0.0, 0.0, 0.0)) <= EPS:
            return [f'{label}: degenerate triangle']
        volume6 += sum(a[k]*_cross3(b,c)[k] for k in range(3))
        for start, end in ((face[0],face[1]),(face[1],face[2]),(face[2],face[0])):
            edges[tuple(sorted((start,end)))] += 1
            directions[(start,end)] += 1
    if len(used) != len(v):
        return [f'{label}: unused mesh vertex']
    for (a,b), count in edges.items():
        if count != 2 or directions[(a,b)] != 1 or directions[(b,a)] != 1:
            return [f'{label}: mesh not closed or inconsistently oriented']
    if volume6 <= EPS:
        return [f'{label}: mesh nonpositive signed volume (degenerate or inward-facing)']
    # Even a consistently oriented closed mesh may still self-intersect.
    return []

def check_geometry(extent: dict, zone_id: str) -> list[str]:
    """Additional checks after a successful zone_extent JSON Schema validation."""
    kind = extent['geometry_type']
    if kind in ('polygon_2d', 'extruded_polygon'):
        result = _check_polygon(extent['footprint_xy_m'], zone_id)
        if kind == 'extruded_polygon' and not extent['z_min_m'] < extent['z_max_m']:
            result.append(f'{zone_id}: invalid extrusion z_min_m/z_max_m')
        return result
    return _check_mesh(extent['vertices_xyz_m'], extent['faces'], zone_id)

def _safe_uri(uri: str) -> bool:
    """Root-relative local asset path; no external/network URIs or traversal."""
    path = PurePosixPath(uri)
    raw_segments = uri.split('/')
    return (not path.is_absolute() and len(raw_segments) >= 3 and
            raw_segments[0] == 'assets' and all(p not in ('..', '.', '') for p in raw_segments) and
            '\\' not in uri and ':' not in uri)

def _ancestors(topology: dict) -> tuple[dict[str,str], list[str]]:
    parent, errors = {}, []
    for tid, node in topology.items():
        for child in node['contains_refs']:
            if child not in topology:
                errors.append(f'topology {tid}: unknown child {child}')
                continue
            if child in parent:
                errors.append(f'topology {child}: multiple containment parents {parent[child]} and {tid}')
            else:
                parent[child] = tid
    for tid in topology:
        visited, current = set(), tid
        while current in parent:
            if current in visited:
                errors.append(f'topology containment cycle at {tid}')
                break
            visited.add(current)
            current = parent[current]
    return parent, errors

def _is_descendant(child: str, ancestor: str, parent: dict[str,str]) -> bool:
    visited = set()
    while child not in visited:
        if child == ancestor:
            return True
        visited.add(child)
        if child not in parent:
            return False
        child = parent[child]
    return False

def _candidate_resources(topology_ref: str, topology: dict, resources: dict[str, dict],
                         parents: dict[str, str]) -> list[dict]:
    """Discover contextual associations; no geometry, TF or navigation proof."""
    return [doc for doc in resources.values()
            if any(_is_descendant(topology_ref, ref, parents)
                   for ref in doc['topology_refs'])]

def cross_check_environment_resources(semantic: dict, resources: dict[str, dict],
                                      root: Path | None = None) -> tuple[list[str], list[str]]:
    """Cross-file consistency after schema validation; no admission/registration."""
    errors, warnings = [], []
    topology, zones = semantic['topology'], semantic['zones']
    parents, parent_errors = _ancestors(topology)
    errors.extend(parent_errors)
    if set(topology) & set(zones):
        errors.append('topology and operational zone IDs must not collide')
    for resource_key, doc in resources.items():
        if doc['environment_id'] != resource_key:
            errors.append(f'environment key/id mismatch: {resource_key} != {doc["environment_id"]}')
        for top_ref in doc['topology_refs']:
            if top_ref not in topology:
                errors.append(f'{resource_key}: unknown topology_ref {top_ref}')
        assets = doc['assets']
        for aid, asset in assets.items():
            uri = asset['uri']
            if not _safe_uri(uri):
                errors.append(f'{resource_key}/{aid}: unsafe asset URI {uri!r}')
            elif root is not None and not (root / uri).is_file():
                warnings.append(f'{resource_key}/{aid}: asset not shipped ({uri}); resolve before runtime use')
            for source in asset.get('derived_from_refs', []):
                if source not in assets:
                    errors.append(f'{resource_key}/{aid}: unknown derived_from_refs asset {source}')
                if source == aid:
                    errors.append(f'{resource_key}/{aid}: self-referencing asset provenance')
        active, done = set(), set()
        def visit(aid):
            if aid in active:
                errors.append(f'{resource_key}: asset provenance cycle at {aid}')
                return
            if aid in done:
                return
            active.add(aid)
            for ref in assets[aid].get('derived_from_refs', []):
                if ref in assets:
                    visit(ref)
            active.remove(aid)
            done.add(aid)
        for aid in assets:
            visit(aid)
    for zid, zone in zones.items():
        top_ref, frame_id = zone['topology_ref'], zone['geometry_frame_id']
        if top_ref not in topology:
            errors.append(f'{zid}: unknown zone topology_ref {top_ref}')
            continue
        errors.extend(check_geometry(zone['extent'], zid))
        from .spatial_registration_validator import check_endpoint
        endpoint = zone['geometry_resource_ref']
        if endpoint['frame_id'] != frame_id:
            errors.append(f'{zid}: geometry_frame_id differs from geometry_resource_ref.frame_id')
        errors.extend(f'{zid}: {message}' for message in check_endpoint(
            endpoint, resources=resources, bim_context=semantic.get('bim_context')))
        candidates = _candidate_resources(top_ref, topology, resources, parents)
        if endpoint['resource_type'] == 'environment_resource':
            if endpoint['resource_id'] not in {doc['environment_id'] for doc in candidates}:
                errors.append(f'{zid}: geometry resource is not associated with its topology')
        else:
            warnings.append(f'{zid}: BIM geometry requires independently verified BIM-to-navigation registration')
    if not semantic['validated']:
        warnings.append('semantic_zones: validated=false; topology/geometry are illustrative and not admitted')
    frames = {asset['frame_id'] for doc in resources.values()
              for asset in doc['assets'].values() if 'frame_id' in asset}
    if len(frames) > 1:
        warnings.append('environment_resources: distinct spatial asset frames; no cross-map navigation transitions are supported')
    if semantic.get('bim_context'):
        warnings.append('semantic_zones: BIM model/revision refs are declarations, not verified entity/coordinate mappings')
    return sorted(set(errors)), sorted(set(warnings))

def check_robot_zone_refs(robot_id: str, context: dict, semantic: dict) -> list[str]:
    """Validate declared robot room/zone references, NOT their dynamic authorization."""
    errors = []
    topo, zones = semantic['topology'], semantic['zones']
    parent, _ = _ancestors(topo)
    for rid in context['allowed_room_refs']:
        if rid not in topo or topo[rid]['class'] != 'bot:Space':
            errors.append(f'{robot_id}: unknown/non-room allowed_room_ref {rid}')
    for zid in context['authorized_zone_refs']:
        if zid not in zones:
            errors.append(f'{robot_id}: unknown authorized_zone_ref {zid}')
        elif context['allowed_room_refs'] and not any(
                _is_descendant(zones[zid]['topology_ref'], rid, parent)
                for rid in context['allowed_room_refs']):
            errors.append(f'{robot_id}: authorized zone {zid} not inside an allowed room')
    return errors
