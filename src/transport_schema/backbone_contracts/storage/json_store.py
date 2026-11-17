"""
Validated offline JSON persistence for any explicitly configured contract.

The caller supplies the contract validator (and model class for edits).
Atomic replacement and advisory POSIX locks protect local file transactions.
Registered runtime robot-state acceptance remains owned by RobotStateService,
not this generic offline store. This is not a robot motion/safety mechanism.
"""
from __future__ import annotations

import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Mapping, Iterator, Callable

from ..errors import ContractValidationError
from ..base import ContractModel, ContractValidator

try:
    import fcntl
except ImportError as exc:
    raise RuntimeError("This storage implementation requires POSIX fcntl (Ubuntu/Linux)") from exc


from .json_codec import strict_json_loads, strict_json_dumps


class JsonStore:
    def __init__(self, validator: ContractValidator | None = None):
        # No default robot-state validator: a generic store must not guess #
        # which contract schema or semantic rules apply.                   #
        self.validator = validator

    def _require_validator(self) -> ContractValidator:
        if self.validator is None:
            raise ValueError("A contract-specific validator is required for validated JSON storage")

        return self.validator

    @staticmethod
    def _write_atomic(path: Path, doc: Mapping[str, Any]) -> None:
        payload = strict_json_dumps(doc) # to json
        path.parent.mkdir(parents=True, exist_ok=True)

        temporary: str | None = None

        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                             dir=path.parent, prefix=f".{path.name}.",
                                             suffix=".tmp", delete=False) as handle:
                temporary = handle.name

                # New files use 0600 to avoid unexpectedly exposing site data. #
                os.chmod(temporary, 0o600)
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())

            os.replace(temporary, path)
            temporary = None

            # Best-effort directory durability (Linux filesystem semantics). #
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

        # Something failed - clean-up #
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass

    @staticmethod
    def _require_offline_target(path: Path) -> None:
        """
        Block generic writes to the canonical latest registered robot state.

        Only RobotStateService.accept() may commit that snapshot through this
        API. The guard prevents accidental bypass, not direct OS-level edits.
        """
        parts = path.resolve(strict=False).parts
        if (len(parts) >= 4 and parts[-1] == 'latest.json' and parts[-3] == 'robot_state' and parts[-4] == 'runtime'):
            raise ValueError('Registered robot-state latest.json may only be committed '
                             'through RobotStateService.accept()')

    @staticmethod
    def _require_offline_edit_target(path: Path) -> None:
        """Keep canonical immutable registries out of generic document editing."""
        JsonStore._require_offline_target(path)
        # A registry record is: <root>/<family>/<identity>/<revision>.json.
        families = {'robot_profile', 'capabilities', 'operating_context',
                    'semantic_zones', 'environment_resource', 'verification_rule'}
        if path.suffix == '.json' and len(path.parts) >= 4 and path.parts[-3] in families:
            raise ValueError('Registered contract revisions are immutable; edit a draft '
                             'and register a new revision')

    @contextmanager
    def _locked(self, target: Path) -> Iterator[None]:
        target.parent.mkdir(parents=True, exist_ok=True)

        with (target.parent / (target.name + ".lock")).open("a+b") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            try:
                yield # Return control
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def read(self, path: str | Path, *, validate: bool = True, context: Any = None) -> dict[str, Any]:
        target = Path(path)

        content = strict_json_loads(target.read_text(encoding="utf-8"))
        if validate:
            report = self._require_validator().check(content, context=context)
            if not report.valid:
                raise ContractValidationError(report)

        return content


    def save(self, path: str | Path, doc: Mapping[str, Any], *,
             overwrite: bool = False, context: Any = None,
             before_write: Callable[[Path], Any] | None = None) -> Path:
        """
        Save a standalone OFFLINE document, only after validation.

        overwrite=True is intended for deliberate offline edits, NOT for
        accepting physical snapshots. For registered state use RobotStateService.accept().
        """
        report = self._require_validator().check(doc, context=context)
        if not report.valid:
            raise ContractValidationError(report)

        target = Path(path)
        self._require_offline_target(target)
        if overwrite:
            self._require_offline_edit_target(target)

        with self._locked(target):
            if target.exists() and not overwrite:
                raise FileExistsError(f"Refusing to overwrite {target}; pass overwrite=True")

            if target.exists() and before_write is not None:
                before_write(target)
            self._write_atomic(target, doc)

        return target

    def edit(self, path: str | Path, changes: Mapping[str, Any], *,
             model_cls: type[ContractModel], create: bool = False,
             context: Any = None,
             before_write: Callable[[Path], Any] | None = None) -> Path:
        """
        Edit an offline contract under one read/validate/write file lock.

        The caller supplies the appropriate ContractModel subclass, while this
        store supplies its explicitly configured contract-specific validator.
        Construct the model from disk *under* the lock to avoid stale edits.
        """
        if not isinstance(model_cls, type) or not issubclass(model_cls, ContractModel):
            raise TypeError("model_cls must be a ContractModel subclass")

        validator = self._require_validator()
        target = Path(path)
        self._require_offline_edit_target(target)

        with self._locked(target):
            model = model_cls.from_dict(
                self.read(target, context=context),
                validator=validator,
                context=context,
            )
            model.update(changes, create=create, context=context)
            if before_write is not None:
                before_write(target)
            self._write_atomic(target, model.to_dict())

        return target

    def delete(self, path: str | Path, field: str, *,
               model_cls: type[ContractModel], context: Any = None,
               before_write: Callable[[Path], Any] | None = None) -> Path:
        """Delete a field transactionally from an offline document under a lock."""
        validator = self._require_validator()
        target = Path(path)
        self._require_offline_edit_target(target)

        with self._locked(target):
            model = model_cls.from_dict(
                self.read(target, context=context),
                validator=validator,
                context=context,
            )
            model.delete_value(field)
            if before_write is not None:
                before_write(target)
            self._write_atomic(target, model.to_dict())

        return target

    def patch(self, path: str | Path, operations: list[dict[str, Any]], *,
              model_cls: type[ContractModel], context: Any = None,
              output: str | Path | None = None, dry_run: bool = False,
              before_write: Callable[[Path], Any] | None = None) -> dict[str, Any]:
        """Apply an atomic, validated offline JSON Patch; return the candidate.

        Test failures, schema violations or inconsistency leave the source intact.
        A different output path creates a new draft without overwriting it.
        """
        validator = self._require_validator()
        source = Path(path)
        target = Path(output) if output is not None else source
        self._require_offline_edit_target(target)
        self._require_offline_edit_target(source)
        with self._locked(source):
            model = model_cls(self.read(source, context=context), validator=validator,
                              context=context)
            model.apply_patch(operations, context=context)
            candidate = model.to_dict()
            if not dry_run:
                if target == source:
                    if before_write is not None:
                        before_write(source)
                    self._write_atomic(source, candidate)
                else:
                    self.save(target, candidate, context=context)
            return candidate
