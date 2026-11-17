"""
Schema field-path inspection, independent of resolution policy and audit loading.

Only packaged, locally registered JSON Schemas are inspected. No robot state
is read or modified. Field checks retain local reference scopes and allOf constraints.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping
from urllib.parse import urljoin, unquote

from ..schema_registry import SchemaRegistry

# SchemaNode(
#    schema={
#        "type": "string",
#        "enum": ["VALID", "LOST", "UNKNOWN"]
#    },
#    resource_id="https://example.org/schemas/localization.schema.json"
#)
@dataclass(frozen=True)
class SchemaNode:
    schema: Mapping[str, Any]
    resource_id: str
    components: tuple[SchemaNode, ...] = ()  # Scoped constraints of a composed node.

# root = {
#    "$id": "https://example.org/robot_state.schema.json",
#    "type": "object",
#    "properties": {
#        "robot_id": {"type": "string"},
#        "status_message": {"type": "string"},
#        "subsystems": {
#            "$ref": "subsystems.schema.json"
#        }
#    }
#}
#  "$id": "https://example.org/common.schema.json",
#  "$defs": {
#    "pose": {
#      "type": "object",
#      "properties": {
#        "x": {"type": "number"},
#        "y": {"type": "number"}
#      }
#    }
#  }
#}

# Examine field definitions without reading or changing data #
class SchemaPathIndex:
    def __init__(self, schemas: SchemaRegistry, schema_name: str = 'robot_state.schema.json'):

        self.resources = {s['$id']: s for s in schemas.schemas.values()} # All schemas and their def
        self._validators = {s['$id']: schemas.validator(name) for name, s in schemas.schemas.items()}

        # Current one dict + id #
        root = schemas.schemas[schema_name]
        self.root = SchemaNode(root, root['$id'])

    def _reference(self, node: SchemaNode) -> SchemaNode:
        ref = node.schema['$ref']
        target, _, fragment = ref.partition('#')
        identifier = urljoin(node.resource_id, target) if target else node.resource_id
        if identifier not in self.resources:
            raise ValueError(f'Nonlocal or missing schema reference: {ref}')

        result: Any = self.resources[identifier]
        if fragment:
            fragment = unquote(fragment)
            if not fragment.startswith('/'):
                raise ValueError(f'Unsupported reference fragment: {ref}')
            # JSON Pointer tokens escape slashes and tildes in property names. #
            for token in fragment[1:].split('/'):
                result = result[token.replace('~1', '/').replace('~0', '~')]
        return self._child(SchemaNode({}, identifier), result)

    @staticmethod
    def _child(parent: SchemaNode, schema: Any) -> SchemaNode:
        if isinstance(schema, bool):
            schema = {} if schema else {'not': {}}
        if not isinstance(schema, Mapping):
            raise ValueError('Expected a schema object or boolean')
        return SchemaNode(schema, parent.resource_id)

    def _layers(self, node: SchemaNode, seen: frozenset = frozenset()):
        """Expand conjunctions without dropping reference siblings or their scope."""
        if node.components:
            for component in node.components:
                yield from self._layers(component, seen)
            return
        key = (node.resource_id, id(node.schema))
        if key in seen:
            raise ValueError('Cyclic schema reference or allOf')
        seen = seen | {key}
        if '$ref' in node.schema:
            yield from self._layers(self._reference(node), seen)
        local = {k: v for k, v in node.schema.items() if k not in ('$ref', 'allOf')}
        if local:
            yield SchemaNode(local, node.resource_id)
        for branch in node.schema.get('allOf', []):
            yield from self._layers(self._child(node, branch), seen)

    def dereference(self, node: SchemaNode) -> SchemaNode:
        layers = tuple(self._layers(node))
        if len(layers) == 1:
            return SchemaNode(layers[0].schema, layers[0].resource_id, (node,))
        schema: dict[str, Any] = {'allOf': [part.schema for part in layers]}
        # Expose intersected vocabulary/type metadata to existing policy checks. #
        for keyword in ('type', 'enum'):
            choices = [part.schema[keyword] for part in layers if keyword in part.schema]
            choices = [[v] if isinstance(v, str) else v for v in choices]
            if choices:
                common = [v for v in choices[0] if all(v in other for other in choices[1:])]
                schema[keyword] = common[0] if keyword == 'type' and len(common) == 1 else common
        return SchemaNode(schema, node.resource_id, (node,))

    def _properties(self, node: SchemaNode, token: str):
        layers = tuple(self._layers(node))
        if any(part.schema.get('type') == 'array' for part in layers):
            for part in layers:
                if 'items' in part.schema:
                    yield from self._properties(self._child(part, part.schema['items']), token)
            return
        for part in layers:
            properties = part.schema.get('properties', {})
            if token in properties:
                yield self._child(part, properties[token])
            # A dispatch-only root schema may select among task-specific rule
            # schemas. This discovers candidate fields, not their validity: the
            # complete document still goes through the original oneOf validator.
            if not properties and 'oneOf' in part.schema:
                for branch in part.schema['oneOf']:
                    yield from self._properties(self._child(part, branch), token)

    # Find a field across referenced/allOf definitions, including array items. #
    def node(self, path: str) -> SchemaNode:
        if not isinstance(path, str) or not path:
            raise KeyError(path)
        nodes = (self.root,)
        for token in path.replace('[]', '').split('.'):
            nodes = tuple(child for node in nodes for child in self._properties(node, token))
            if not nodes:
                raise KeyError(path)
        return self.dereference(SchemaNode({}, self.root.resource_id, nodes))

    def _valid(self, node: SchemaNode, value: Any) -> bool:
        if node.components:
            return all(self._valid(part, value) for part in node.components)
        # evolve retains the original registry, reference base, and format checker. #
        return self._validators[node.resource_id].evolve(schema=node.schema).is_valid(value)

    # Field checks enforce every allOf constraint; final validation checks the document. #
    def accepts(self, path: str, value: Any) -> bool:
        return self._valid(self.node(path), value)

    # Collect required and conditionally required fields for coverage review.    #
    # Example: status is always required; pose is required only if status=VALID. #
    #                                                                            #
    # {                                                                          #
    #   "required": ["status"],                                                  #
    #   "allOf": [{                                                              #
    #       "if": {"properties": {"status": {"const": "VALID"}}},                #
    #       "then": {"required": ["pose"]}                                       #
    #   }]                                                                       #
    # }                                                                          #
    #                                                                            #
    # Result: {"status", "pose"} -> UNION of possible required fields.           #
    def required_paths(self) -> set[str]:
        """
        Collect schema paths requiring producer or resolution coverage review.
        """

        required = set()  # Final collection of full field paths.
        active = set()    # Recursive contracts cannot have a finite path inventory.

        def walk(node: SchemaNode, prefix: str):
            key = (node.resource_id, id(node.schema))
            if key in active:
                raise ValueError('Recursive schema paths are not supported')
            active.add(key)
            try:
                for part in self._layers(node):
                    schema = part.schema
                    names = set(schema.get('required', []))
                    for dependencies in schema.get('dependentRequired', {}).values():
                        names.update(dependencies)
                    required.update(f'{prefix}.{name}' if prefix else name for name in names)

                    # Include required descendants in objects and array items. #
                    for name, child in schema.get('properties', {}).items():
                        target = f'{prefix}.{name}' if prefix else name
                        walk(self._child(part, child), target)
                    if 'items' in schema:
                        walk(self._child(part, schema['items']), prefix + '[]')

                    # Coverage is the union of all possible conditional requirements. #
                    branches = list(schema.get('anyOf', [])) + list(schema.get('oneOf', []))
                    branches += [schema[k] for k in ('then', 'else') if k in schema]
                    branches += list(schema.get('dependentSchemas', {}).values())
                    for branch in branches:
                        walk(self._child(part, branch), prefix)
            finally:
                active.remove(key)

        walk(self.root, '')
        return required

    # Validate all when.in values against the condition field's JSON Schema. #
    # Example: localization.status -> [LOST, UNKNOWN] -> True if both valid. #
    def condition_values_are_valid(self, path: str, values: list[str]) -> bool:
        try:
            # Every proposed condition value must satisfy the field schema #
            return all(self.accepts(path, value) for value in values)

        except (KeyError, ValueError):
            # Invalid field path or unsupported schema reference #
            return False

    # Check whether a rule can safely propose removing a field.    #
    # Example: localization.pose -> REMOVE_FIELD when status=LOST. #
    # Reject removal if the schema requires the field.             #
    # If any condition requires the field, return False.           #
    def removable_in_condition(self, path: str, rule: Mapping[str, Any]) -> bool:
        """
        Conservative schema-based removal eligibility check.
        """

        parent, _, key = path.rpartition('.')
        parent_node = self.node(parent) if parent else self.root
        guard = rule.get('when')
        if guard:
            guard_parent, _, guard_property = guard['path'].rpartition('.')
            if guard_parent != parent:
                return False

        def permits(node: SchemaNode) -> bool:
            for part in self._layers(node):
                schema = part.schema
                if key in schema.get('required', []) or any(
                    key in names for names in schema.get('dependentRequired', {}).values()
                ):
                    return False
                # Unknown alternative/dependency effects cannot authorize removal. #
                if any(k in schema for k in ('anyOf', 'oneOf', 'dependentSchemas')):
                    return False
                if 'if' in schema:
                    if not guard:
                        return False
                    for value in guard['in']:
                        matches = self._valid(self._child(part, schema['if']), {guard_property: value})
                        branch = schema.get('then' if matches else 'else', {})
                        if not permits(self._child(part, branch)):
                            return False
            return True

        return permits(parent_node)
