"""Field inspection preserves references, formats, and intersecting allOf constraints."""
import json

import pytest

from backbone_contracts.resolution.schema_index import SchemaPathIndex
from backbone_contracts.schema_registry import SchemaRegistry


def write_schema(root, name, contents):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        '$schema': 'https://json-schema.org/draft/2020-12/schema', '$id': name, **contents,
    }))


@pytest.fixture
def composed_index(tmp_path):
    write_schema(tmp_path, 'common/text.schema.json', {
        '$defs': {'label': {'type': 'string', 'minLength': 3}},
    })
    write_schema(tmp_path, 'metadata/header.schema.json', {
        'type': 'object', 'required': ['label', 'revision'],
        '$defs': {'revision': {'type': 'string', 'pattern': '^r[0-9]+$'}},
        'properties': {
            'label': {'$ref': '../common/text.schema.json#/$defs/label'},
            'revision': {'$ref': '#/$defs/revision'},
            'created': {'type': 'string', 'format': 'date-time'},
        },
    })
    write_schema(tmp_path, 'map.schema.json', {
        'type': 'object',
        'allOf': [
            {'properties': {
                'header': {'$ref': 'metadata/header.schema.json'},
                'sealed': {'allOf': [{'$ref': 'metadata/header.schema.json'}], 'unevaluatedProperties': False},
                'labels': {'type': 'array', 'items': {'$ref': 'metadata/header.schema.json'}},
                'label': {'$ref': 'common/text.schema.json#/$defs/label', 'maxLength': 5},
                'status': {'enum': ['READY', 'UNKNOWN']},
            }, 'required': ['header', 'label']},
            {'properties': {'label': {'pattern': '^A'}, 'status': {'enum': ['UNKNOWN']}}},
        ],
    })
    return SchemaPathIndex(SchemaRegistry(tmp_path), 'map.schema.json')


def test_object_references_keep_relative_and_local_scopes(composed_index):
    assert composed_index.accepts('header', {'label': 'Alpha', 'revision': 'r2'})
    assert not composed_index.accepts('header', {'label': 'A', 'revision': 'r2'})
    assert not composed_index.accepts('header', {'label': 'Alpha', 'revision': 'bad'})
    assert not composed_index.accepts('header', {
        'label': 'Alpha', 'revision': 'r2', 'created': '2026-02-30T12:00:00Z',
    })
    assert composed_index.accepts('labels[].revision', 'r3')
    assert not composed_index.accepts('labels[].revision', 'bad')


def test_allof_intersects_field_constraints_and_ref_siblings(composed_index):
    assert composed_index.accepts('label', 'Alpha')
    for value in ('Al', 'Alphabeta', 'Bravo', 5):
        assert not composed_index.accepts('label', value)
    assert composed_index.node('status').schema['enum'] == ['UNKNOWN']
    assert not composed_index.condition_values_are_valid('status', ['READY'])


def test_allof_validation_keeps_evaluated_property_annotations(composed_index):
    value = {'label': 'Alpha', 'revision': 'r2'}
    assert composed_index.accepts('sealed', value)
    assert not composed_index.accepts('sealed', {**value, 'extra': True})


def test_composed_required_fields_are_reviewed_and_cannot_be_removed(composed_index):
    assert composed_index.required_paths() == {
        'header', 'header.label', 'header.revision', 'label', 'labels[].label', 'labels[].revision',
        'sealed.label', 'sealed.revision',
    }
    assert not composed_index.removable_in_condition('label', {})
    assert not composed_index.removable_in_condition('header.revision', {})


def test_referenced_condition_keeps_scope_when_checking_removal(tmp_path):
    write_schema(tmp_path, 'conditional.schema.json', {
        '$defs': {'ready': {'properties': {'status': {'const': 'READY'}}, 'required': ['status']}},
        'type': 'object', 'properties': {'status': {'type': 'string'}, 'detail': {'type': 'string'}},
        'allOf': [{'if': {'$ref': '#/$defs/ready'}, 'then': {'required': ['detail']}}],
    })
    index = SchemaPathIndex(SchemaRegistry(tmp_path), 'conditional.schema.json')
    assert not index.removable_in_condition('detail', {'when': {'path': 'status', 'in': ['READY']}})
    assert index.removable_in_condition('detail', {'when': {'path': 'status', 'in': ['UNKNOWN']}})


def test_cyclic_reference_fails_with_a_clear_error(tmp_path):
    write_schema(tmp_path, 'cycle.schema.json', {
        '$defs': {'loop': {'$ref': '#/$defs/loop'}},
        'properties': {'value': {'$ref': '#/$defs/loop'}},
    })
    index = SchemaPathIndex(SchemaRegistry(tmp_path), 'cycle.schema.json')
    with pytest.raises(ValueError, match='Cyclic'):
        index.node('value')
