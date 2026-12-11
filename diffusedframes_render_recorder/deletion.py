"""Confirmed metadata deletion. Never recursively deletes a directory or media."""
from __future__ import annotations

import hashlib
import secrets
import threading
import time
from pathlib import Path

from aiohttp import web

ARCHIVE_FILES = ("api-prompt.json", "workflow.json", "resolved-inputs.json", "history.json", "prompts.txt", "run-record.json")


def alias(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def fingerprint(path):
    stat = path.stat()
    if stat.st_size > 32 * 1024 * 1024:
        raise web.HTTPConflict(text="A metadata file is too large to verify safely.")
    return (stat.st_size, stat.st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())


class RecordDeletion:
    def __init__(self, archive, recorder):
        self.archive = archive
        self.recorder = recorder
        self.lock = threading.RLock()
        self.plans = {}

    def idle(self):
        if self.recorder.jobs:
            raise web.HTTPConflict(text="A render is in progress. Wait for it to finish before deleting records.")

    def safe_file(self, path, boundary):
        path, boundary = Path(path), Path(boundary)
        resolved = path.resolve()
        if not resolved.is_relative_to(boundary.resolve()) or not resolved.is_relative_to(self.archive.output):
            raise web.HTTPConflict(text="A metadata path is outside the archive or output folder.")
        current = path
        while current != self.archive.output:
            if alias(current):
                raise web.HTTPConflict(text="Linked metadata paths are preserved. Review this record manually.")
            if current == current.parent:
                raise web.HTTPConflict(text="Invalid metadata path.")
            current = current.parent
        if not path.is_file():
            raise web.HTTPConflict(text="A metadata file is missing or changed. Refresh and try again.")

    def collect(self, key):
        directory = self.archive.directory(key)
        record = self.archive.record(key)
        record_id, prompt_id = record.get("record_id"), record.get("prompt_id")
        import re
        if not isinstance(record_id, str) or not re.fullmatch(r"[a-f0-9]{12}", record_id) or not isinstance(prompt_id, str):
            raise web.HTTPConflict(text="This record has no verifiable identity and was preserved.")
        outputs = record.get("outputs", [])
        if not isinstance(outputs, list) or not all(isinstance(item, dict) for item in outputs):
            raise web.HTTPConflict(text="Invalid recorded outputs; this record was preserved.")
        targets, sidecars = [], []
        for output in outputs:
            relative = output.get("relative_output_path")
            if not isinstance(relative, str):
                raise web.HTTPConflict(text="Invalid recorded output path.")
            media = self.archive.output / relative
            sidecar = media.with_name(media.name + ".df-" + record_id + ".json")
            if not sidecar.exists() and not alias(sidecar):
                continue
            self.safe_file(sidecar, self.archive.output)
            try:
                saved = self.archive.read(sidecar)
                linked = (sidecar.parent / saved["record_directory_relative_to_sidecar"]).resolve()
                valid = saved.get("record_id") == record_id and saved.get("prompt_id") == prompt_id and saved.get("this_output") == relative and linked == directory
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                valid = False
            if not valid:
                raise web.HTTPConflict(text="An adjacent JSON file does not match this record and was preserved.")
            sidecars.append(sidecar)
        for name in ARCHIVE_FILES:
            path = directory / name
            if path.exists() or alias(path):
                self.safe_file(path, directory)
                targets.append(path)
        # Delete only the recorder's fixed metadata filenames and verified sidecars.
        paths = list(dict.fromkeys(sidecars + targets))
        return {"key": key, "directory": directory, "paths": paths,
                "fingerprints": {path: fingerprint(path) for path in paths}, "sidecars": len(set(sidecars)),
                "output_names": [item.get("relative_output_path") for item in outputs]}

    def prepare(self, scope, key=None):
        with self.lock, self.recorder.lock:
            self.idle()
            if scope not in {"record", "all"}:
                raise web.HTTPBadRequest(text="Choose one record or all records.")
            keys = [key] if scope == "record" else [row["key"] for row in self.archive.list()[0]]
            groups, skipped = [], []
            for candidate in keys:
                try:
                    groups.append(self.collect(candidate))
                except (web.HTTPException, OSError, ValueError, TypeError) as error:
                    if scope == "record":
                        raise web.HTTPConflict(text="This record could not be verified and was preserved. Refresh or review its files.") from error
                    skipped.append(candidate)
            unavailable = self.archive.list()[1] if scope == "all" else 0
            token = secrets.token_urlsafe(32)
            self.plans = {k: v for k, v in self.plans.items() if v["expires"] > time.monotonic()}
            if len(self.plans) >= 8:
                self.plans.pop(next(iter(self.plans)))
            self.plans[token] = {"scope": scope, "groups": groups, "skipped": skipped, "unavailable": unavailable, "expires": time.monotonic() + 300}
            return {"token": token, "scope": scope, "records": len(groups), "metadata_files": sum(len(g["paths"]) for g in groups),
                    "adjacent_json_files": sum(g["sidecars"] for g in groups), "skipped_records": len(skipped) + unavailable,
                    "original_media_deleted": 0, "expires_in_seconds": 300,
                    "output_names": groups[0]["output_names"] if scope == "record" and groups else []}

    def execute(self, token, confirmation):
        with self.lock, self.recorder.lock:
            self.idle()
            plan = self.plans.get(token) if isinstance(token, str) else None
            if not plan or plan["expires"] <= time.monotonic():
                raise web.HTTPConflict(text="The confirmation expired. Open the delete dialog again.")
            phrase = "DELETE ALL RECORDS" if plan["scope"] == "all" else "DELETE RECORD"
            if confirmation != phrase:
                raise web.HTTPBadRequest(text="Deletion was not confirmed.")
            self.plans.pop(token)
            # Validate the entire snapshot before any unlink; a new record is never added to this plan.
            for group in plan["groups"]:
                if self.archive.directory(group["key"]) != group["directory"]:
                    raise web.HTTPConflict(text="The archive changed. Open the delete dialog again.")
                for path, expected in group["fingerprints"].items():
                    self.safe_file(path, group["directory"] if path.parent == group["directory"] else self.archive.output)
                    if fingerprint(path) != expected:
                        raise web.HTTPConflict(text="A metadata file changed. Open the delete dialog again.")
            deleted, failed, removed = [], [], 0
            for group in plan["groups"]:
                try:
                    for path in group["paths"]:
                        # Recheck containment immediately before deleting this exact metadata file.
                        self.safe_file(path, group["directory"] if path.parent == group["directory"] else self.archive.output)
                        if fingerprint(path) != group["fingerprints"][path]:
                            raise web.HTTPConflict(text="Metadata changed during cleanup; the remaining record was preserved.")
                        path.unlink()
                        removed += 1
                    deleted.append(group["key"])
                    if self.recorder.last_record and Path(self.recorder.last_record).resolve() == group["directory"]:
                        self.recorder.last_record = None
                    # Empty folders only; images, videos, notes and unknown files are never removed.
                    for folder in (group["directory"], group["directory"].parent):
                        try:
                            folder.rmdir()
                        except OSError:
                            pass
                except (OSError, web.HTTPException):
                    failed.append(group["key"])
            return {"deleted_records": len(deleted), "deleted_keys": deleted, "deleted_metadata_files": removed,
                    "failed_records": len(failed), "skipped_records": len(plan["skipped"]) + plan["unavailable"],
                    "original_media_deleted": 0}
