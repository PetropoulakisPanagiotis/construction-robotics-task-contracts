"""Small offline demonstration of candidate resolution and distinct persistence."""
from __future__ import annotations
from copy import deepcopy
from pathlib import Path
import json

from backbone_contracts.resolution import ResolutionEngine
from backbone_contracts.creation import IdentityService
from backbone_contracts.storage.registry_paths import RegistryPaths

ROOT=Path(__file__).resolve().parents[1]

def main():
    data=json.loads((ROOT/'examples/robot_states/robot_state.husky_fixed.json').read_text())
    draft=deepcopy(data)
    draft.pop('profile_revision')
    draft.pop('status_message')
    for mode in ('STRICT','ASSISTED','FLEXIBLE'):
        result=ResolutionEngine(mode, document_type='robot_state').resolve(draft,registry_root=ROOT)
        print(mode, result.snapshot_outcome,
              'profile_revision=', result.candidate.get('profile_revision'),
              'status_message=', result.candidate.get('status_message'))
    # Creation is an explicit operation, not part of robot-state resolution.
    # Use a temporary location for the demonstration, never modify registry examples.
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as temp:
        service=IdentityService(Path(temp))
        first=service.allocate_new('execution')
        second=service.allocate_new('execution')
        print('Allocated two independently registered execution IDs:',first,second)
        assert first!=second
        assert RegistryPaths(Path(temp)).allocated_ids('execution').joinpath(first+'.json').is_file()

if __name__=='__main__':main()
