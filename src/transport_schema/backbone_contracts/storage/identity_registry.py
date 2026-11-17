"""
Local create-only identity registry. Never generates IDs for received updates.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import UUID, uuid4
from typing import Callable

from .registry_paths import RegistryPaths


class IdentifierAllocator:
    def __init__(self, root: Path | str, *, uuid_factory: Callable = uuid4):
        self.paths = RegistryPaths(Path(root))
        self.uuid_factory = uuid_factory

    def create(self, kind: str, *, max_attempts: int = 5) -> str:
        """
        Allocate once for a NEW entity, with exclusive disk registration.

        Uniqueness enforced within this registry root and kind (not worldwide).
        Caller must persist/reuse ID in the logical entity; never call on retry.
        """
        if type(max_attempts) is not int or not 1 <= max_attempts <= 100:
            raise ValueError('max_attempts must be in 1..100')

        directory = self.paths.allocated_ids(kind)
        directory.mkdir(parents=True, exist_ok=True)

        for _ in range(max_attempts):
            value = str(self.uuid_factory())
            try:
                parsed = UUID(value)
            except (ValueError, TypeError, AttributeError) as exc:
                raise ValueError('UUID factory supplied an invalid identifier') from exc

            if parsed.version != 4 or str(parsed) != value:
                raise ValueError('Identifier must be a canonical UUID4')

            target = directory / f'{value}.json'
            try:
                with target.open('x', encoding='utf-8') as handle:
                    try:
                        json.dump({'kind':kind,'id':value},handle,allow_nan=False)
                        handle.write('\n')
                        handle.flush()
                        os.fsync(handle.fileno())
                    except BaseException:
                        handle.close()
                        target.unlink(missing_ok=True)
                        raise

                fd = os.open(directory, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)

                return value

            except FileExistsError:
                continue

        # Registration failed #
        raise RuntimeError('UUID4 registration collision: retry budget exhausted')
