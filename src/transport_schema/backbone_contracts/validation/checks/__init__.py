"""Approved, reusable mathematical checks for offline information contracts.

Only registered Python functions may run. YAML selects bindings and parameters;
it cannot supply executable expressions or override robot-local safety controls.
"""
from .registry import CheckDefinition, CheckRegistry, CheckOutcome
from .config import CheckBinding, check_bindings_from_document
from .runner import CheckRunner

__all__ = ['CheckDefinition', 'CheckRegistry', 'CheckOutcome', 'CheckBinding',
           'check_bindings_from_document', 'CheckRunner']
