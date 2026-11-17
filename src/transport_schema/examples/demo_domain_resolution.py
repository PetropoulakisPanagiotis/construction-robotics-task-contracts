"""Offline domain resolver: no robot control, map activation or evidence acceptance."""
from __future__ import annotations

from backbone_contracts.cli_contracts.examples import example_document
from backbone_contracts.resolution import ResolutionEngine
from backbone_contracts.validation.document_validator import RelatedDocumentValidator


def main() -> None:
    for family, fixture in (
        ('robot_profile', 'husky_base_01_profile'),
        ('capabilities', 'husky_base_01_capabilities'),
        ('operating_context', 'husky_base_01_operating_context'),
        ('semantic_zones', 'semantic_zones'),
        ('environment_resource', 'env_lab'),
        ('verification_rule', 'navigation_verification_rule'),
    ):
        document, _ = example_document(fixture)
        report = RelatedDocumentValidator(family).check(document)
        result = ResolutionEngine(document_type=family).resolve(document)
        print(f'{family}: structure={report.decision}, '
              f'resolution_snapshot={result.snapshot_outcome}, '
              f'requests={sum(action.outcome == "REQUIRED_SOURCE" for action in result.actions)}')


if __name__ == '__main__':
    main()
