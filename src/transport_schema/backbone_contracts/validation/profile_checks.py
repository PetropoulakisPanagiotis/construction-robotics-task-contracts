"""Static robot profile and capability cross-file consistency.

Declaration does not prove installed hardware or execution readiness.
"""
from __future__ import annotations

from functools import lru_cache
import ipaddress
from pathlib import PurePosixPath

from ..schema_registry import SchemaRegistry
from .environment_checks import _check_polygon

VISUAL_METHODS = {'vlm_assessment', 'object_counting', 'rgbd_geometry', 'rgbd_payload_assessment'}
VISUAL_CANNOT_ESTABLISH = {'unit_mass', 'material', 'payload_secured',
                           'payload_at_destination', 'destination_handover',
                           'payload_hazard_class', 'payload_carrier_compatibility'}

@lru_cache(maxsize=1)
def check_vocabulary():
    """Resolve canonical check names from the registered schema, not fixtures."""
    schema = SchemaRegistry().schemas['check_ids.schema.json']
    return {name: set(item['enum']) for name, item in schema['$defs'].items()}

def artifacts_in(value):
    if isinstance(value, dict):
        if 'artifacts' in value:
            yield from value['artifacts']
        for key, child in value.items():
            if key != 'artifacts':
                yield from artifacts_in(child)
    elif isinstance(value, list):
        for child in value:
            yield from artifacts_in(child)

def cyclic_dependencies(capabilities: dict):
    graph = {name: set(item.get('requires_capabilities', [])) |
             ({item['provided_by']} if 'provided_by' in item else set())
             for name, item in capabilities.items()}
    active, done, errors = set(), set(), []
    def visit(v, chain):
        if v in active:
            errors.append('capability dependency cycle: ' + ' -> '.join(chain + [v]))
            return
        if v in done or v not in graph:
            return
        active.add(v)
        for w in graph[v]:
            visit(w, chain + [v])
        active.remove(v)
        done.add(v)
    for name in graph:
        visit(name, [])
    return errors

def cross_check(profile: dict, capabilities: dict):
    errors=[]
    robot=profile['robot_id']
    if capabilities['robot_id'] != robot:
        errors.append('robot_id mismatch between profile and capabilities')
    if capabilities['profile_revision'] != profile['profile_revision']:
        errors.append('profile_revision mismatch')
    refs=[a for a in profile['artifacts'] if a['kind']=='capability_profile']
    if len(refs) != 1 or refs[0].get('uri') != 'assets/capabilities/capabilities.json':
        errors.append('profile must point to exactly one local capabilities.json artifact')
    elif refs[0].get('revision') != capabilities['capability_revision']:
        errors.append('capabilities artifact revision mismatch')
    sensor_ids=[s['sensor_id'] for s in profile['sensors']]
    compute_ids=[x['compute_id'] for x in profile['compute_systems']]
    for label, values in (('sensor_id',sensor_ids),('compute_id',compute_ids)):
        if len(values)!=len(set(values)):
            errors.append(f'duplicate {label}')
    # Network inventory is descriptive only. Reject invalid/duplicate IP literals;
    # no active ping, reachability, DNS or ROS graph discovery happens here.
    all_ips = set()
    for computer in profile['compute_systems']:
        names = set()
        for interface in computer['network_interfaces']:
            ifname = interface['interface_name']
            if ifname is not None:
                if ifname in names:
                    errors.append(f'{computer["compute_id"]}: duplicate network interface {ifname}')
                names.add(ifname)
            for address in interface['ip_addresses']:
                try:
                    parsed = str(ipaddress.ip_address(address))
                except ValueError:
                    errors.append(f'{computer["compute_id"]}: invalid IP address {address!r}')
                    continue
                if parsed in all_ips:
                    errors.append(f'{computer["compute_id"]}: duplicate IP address {address!r}')
                all_ips.add(parsed)
    installed=set(sensor_ids)
    computes=set(compute_ids)
    attachments = profile['attachments']
    carrier_ids = {key for key, item in attachments.items()
                   if item.get('type') in {'flat_platform', 'bucket'}
                   and 'payload_carrier' in item.get('roles', [])
                   and 'carrier_properties' in item}
    gripper_ids = {key for key, item in attachments.items()
                   if item.get('type') == 'parallel_gripper'
                   and 'end_effector' in item.get('roles', [])
                   and 'gripper_properties' in item}
    components = {'base'} if 'base' in profile['subsystems'] else set()
    crane = profile['subsystems'].get('crane')
    if crane:
        components.add(crane['crane_id'])
    arm = profile['subsystems'].get('manipulator')
    arm_id = arm['manipulator_id'] if arm else None
    if arm_id:
        components.add(arm_id)
    for key, item in attachments.items():
        if key != item['attachment_id']:
            errors.append(f'attachment key/id mismatch: {key}')
        if key in components:
            errors.append(f'attachment ID collides with subsystem: {key}')
    parents = {key: item['mount']['parent_ref'] for key, item in attachments.items()}
    for key, parent in parents.items():
        if parent not in components and parent not in attachments:
            errors.append(f'attachment {key}: unknown mount parent {parent}')
    # Detect cycles in nested physical attachment relationships. The parent_ref
    # is a physical inventory ID; this check does NOT establish an actual TF link.
    for key in attachments:
        seen = set()
        current = key
        while current in parents:
            if current in seen:
                errors.append(f'attachment mount cycle detected at {key}')
                break
            seen.add(current)
            current = parents[current]
    sensor_parents = components | set(attachments)
    for sensor in profile['sensors']:
        if sensor['mount']['parent_ref'] not in sensor_parents:
            errors.append(f'unknown mount parent: {sensor["sensor_id"]}')
    # Resolve a gripper's physical ancestry to the arm, rather than keeping a
    # duplicate manipulator_ref inside the attachment entry.
    def attached_to_arm(attachment_id):
        parent = parents.get(attachment_id)
        visited = {attachment_id}
        while parent in parents and parent not in visited:
            visited.add(parent)
            parent = parents[parent]
        return arm_id is not None and parent == arm_id
    cp=capabilities['capability_profiles']
    base = profile['subsystems'].get('base')
    if base:
        mobility = base['mobility']
        mobile_supported = set(mobility['supported_terrain_types'])
        mobile_unsupported = set(mobility['unsupported_terrain_types'])
        if mobile_supported & mobile_unsupported:
            errors.append('base.mobility: terrain cannot be both supported and unsupported')
        navigation = cp.get('navigation')
        if navigation:
            nav_supported = set(navigation['traversability']['supported_terrain_types'])
            if nav_supported - mobile_supported:
                errors.append(f'navigation.traversability: terrain not physically supported {sorted(nav_supported - mobile_supported)}')
            if nav_supported & mobile_unsupported:
                errors.append('navigation.traversability: terrain declared physically unsupported')
    elif 'navigation' in cp:
        errors.append('navigation: mobile base subsystem missing')
    vocab=check_vocabulary()
    # These are labels, not TF transforms. Detect only definite contradictory
    # declarations; runtime TF existence, connectivity and ownership are separate.
    base_frames = profile['subsystems'].get('base', {}).get('frames', {})
    localization_frames = cp.get('localization', {}).get('frames', {})
    named_frames = {
        'base_frame_id': base_frames.get('base_frame_id'),
        'footprint_frame_id': base_frames.get('footprint_frame_id'),
        'odom_frame_id': localization_frames.get('odom_frame_id'),
    }
    known_frames = [(name, frame) for name, frame in named_frames.items()
                    if frame is not None]
    for index, (name, frame) in enumerate(known_frames):
        for other, other_frame in known_frames[index+1:]:
            if frame == other_frame:
                errors.append(f'conflicting frame references: {name} and {other} both use {frame}')
    if 'manipulation' in cp and cp['manipulation']['manipulator_ref'] != arm_id:
        errors.append('manipulation: missing or mismatched physical manipulator')
    if 'lifting' in cp:
        lifting = cp['lifting']
        if not crane or lifting['crane_ref'] != crane['crane_id']:
            errors.append('lifting: missing or mismatched physical crane')
        attachment = attachments.get(lifting['lifting_interface_ref'])
        if (not attachment or attachment['type'] != 'lifting_hook' or
                'load_attachment_interface' not in attachment['roles'] or
                not crane or attachment['mount']['parent_ref'] != crane['crane_id']):
            errors.append('lifting: missing or mismatched hook attachment')
        if 'autonomous' in lifting['load_handling_modes']:
            errors.append('lifting: autonomous attachment requires independently verified actuator interface')
    if 'grasping' in cp:
        grasp = cp['grasping']
        if 'manipulation' not in grasp.get('requires_capabilities', []):
            errors.append('grasping: requires_capabilities must include manipulation')
        if grasp['manipulator_ref'] != arm_id:
            errors.append('grasping: missing or mismatched manipulator')
        gripper_ref = grasp['end_effector_ref']
        if gripper_ref not in gripper_ids:
            errors.append('grasping: missing or mismatched end effector attachment')
        if not arm or gripper_ref not in gripper_ids or not attached_to_arm(gripper_ref):
            errors.append('grasping: unresolved gripper/manipulator linkage')
    for name,cap in cp.items():
        for dep in cap.get('requires_capabilities', []):
            if dep not in cp:errors.append(f'{name}: missing required capability {dep}')
        if 'provided_by' in cap:
            producer=cap['provided_by']
            if producer not in cp or name not in cp[producer].get('provides', []):
                errors.append(f'{name}: invalid provided_by {producer}')
        for provided in cap.get('provides', []):
            if provided not in cp or cp[provided].get('provided_by') != name:
                errors.append(f'{name}: missing matching provided_by on {provided}')
        for carrier in cap.get('carrier_refs', []):
            if carrier not in carrier_ids:
                errors.append(f'{name}: carrier_ref {carrier} does not resolve to a payload_carrier attachment')
        if name=='material_transport' and set(cap['carrier_refs']) != set(cap['carrier_handling']):
            errors.append('material_transport: carrier_handling keys must match carrier_refs')
        providers=cap.get('verification_support',{}).get('evidence_providers',[])
        pids=[x['provider_id'] for x in providers]
        if len(pids)!=len(set(pids)):
            errors.append(f'{name}: duplicate provider_id')
        for label, node in [(name,cap)] + [(f'{name}/{x["provider_id"]}',x) for x in providers]:
            for binding in node.get('sensor_bindings', []):
                if binding['sensor_ref'] not in installed:
                    errors.append(f'{label}: unknown sensor reference: {binding["sensor_ref"]}')
            for binding in node.get('compute_bindings', []):
                if binding['compute_ref'] not in computes:
                    errors.append(f'{label}: unknown computer: {binding["compute_ref"]}')
        for provider in providers:
            for check in provider['supported_checks']:
                if check not in vocab.get(name, set()):
                    errors.append(f'{name}/{provider["provider_id"]}: undeclared check ID {check}')
            for dep in provider.get('requires_capabilities', []):
                if dep not in cp:errors.append(f'{name}/{provider["provider_id"]}: missing capability {dep}')
            if provider['method'] in VISUAL_METHODS:
                forbidden=VISUAL_CANNOT_ESTABLISH.intersection(provider['supported_checks'])
                if forbidden:
                    errors.append(f'{name}/{provider["provider_id"]}: visual method cannot independently establish {sorted(forbidden)}')
            if provider['method'] == 'rgbd_payload_assessment':
                bound_sensors = [b['sensor_ref'] for b in provider.get('sensor_bindings', [])]
                rgbd_sensors = {s['sensor_id'] for s in profile['sensors']
                                if s['type'] == 'rgbd_camera'}
                if not rgbd_sensors.intersection(bound_sensors):
                    errors.append(f'{name}/{provider["provider_id"]}: RGB-D payload assessment requires an rgbd_camera binding')
    # Sensor sources expose raw modalities; processing sources must declare
    # real sensor inputs, not claim a VLM or detector is physical hardware.
    sensor_types = {s['sensor_id']: s['type'] for s in profile['sensors']}
    modalities = {
        'rgb_camera': {'rgb'}, 'rgbd_camera': {'rgb', 'depth'},
        '2d_lidar': {'point_cloud'}, '3d_lidar': {'point_cloud'}
    }
    inspection = cp.get('inspection')
    if inspection:
        seen_sources = set()
        for source in inspection['data_sources']:
            source_id = source['source_id']
            if source_id in seen_sources:
                errors.append(f'inspection: duplicate source_id {source_id}')
            seen_sources.add(source_id)
            available = set()
            required = set(source.get('input_types', []))
            if source['source_type'] == 'sensor':
                required = set(source['output_types'])
            for sensor_ref in source['sensor_refs']:
                if sensor_ref not in sensor_types:
                    errors.append(f'inspection/{source_id}: unknown sensor {sensor_ref}')
                    continue
                supported = modalities.get(sensor_types[sensor_ref], set())
                available.update(supported)
                if not supported.intersection(required):
                    errors.append(f'inspection/{source_id}: sensor {sensor_ref} cannot supply required input')
            if not required.issubset(available):
                errors.append(f'inspection/{source_id}: incompatible sensor modalities {sorted(required-available)}')
    nav = cp.get('navigation')
    if nav:
        footprint = nav['navigation_footprint'].get('polygon_xy_m')
        if footprint is not None:
            errors.extend(_check_polygon(footprint, f'{robot}/navigation_footprint'))
        obstacles = nav['obstacle_handling']
        declared = set(obstacles['supported_behaviors']) & set(obstacles.get('unsupported_behaviors',[]))
        if declared:
            errors.append(f'navigation.obstacle_handling: contradictory behaviors {sorted(declared)}')
    errors.extend(cyclic_dependencies(cp))
    for artifact in list(artifacts_in(profile)) + list(artifacts_in(capabilities)):
        uri=artifact['uri']
        path=PurePosixPath(uri)
        if path.is_absolute() or path.parts[0]!='assets' or any(p in ('..','.') for p in path.parts):
            errors.append(f'unsafe artifact URI: {uri}')
    return errors
