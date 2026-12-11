"""Local render records. Standard library only; never serializes tensor/model objects."""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import math
import os
import platform
import re
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

VERSION = "0.3.0"
LOG = logging.getLogger("diffusedframes.render_recorder")
SECRET = re.compile(r"(^|[_\-.])(api[_-]?key|auth(?:orization)?(?:[_-]?token)?|access[_-]?token|refresh[_-]?token|token|password|passwd|secret(?:[_-]?key)?|cookie|credentials?|client[_-]?secret|bearer)(?:$|[_\-.])", re.I)
TEXT = re.compile(r"prompt|text|caption|positive|negative|instruction", re.I)
SETTING = re.compile(r"seed|steps|sampler|scheduler|guidance|cfg|width|height|length|duration|frame|fps|strength|denoise|precision|dtype", re.I)
MODEL = re.compile(r"ckpt|checkpoint|unet|transformer|clip_name|vae_name|lora_name|model_name|model_file|text_encoder|audio_vae|video_vae|upscale_model", re.I)
HIDDEN = {"extra_pnginfo", "dynprompt", "execution_list", "unique_id", "comfy_usage_source"}


def now():
    return datetime.now(timezone.utc).isoformat()


def safe_component(value):
    value = str(value)
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", value)[:90].strip(".") or "job"
    if cleaned != value:
        cleaned += "-" + hashlib.sha256(value.encode()).hexdigest()[:12]
    return cleaned


def sanitize(value, key="", depth=0, runtime=False):
    """Only plain JSON-like values. Do not call repr, tensor methods or tolist."""
    if SECRET.search(str(key)):
        return "[REDACTED]"
    if depth > 40:
        return "[NOT CAPTURED: nesting limit]"
    if value is None or type(value) in (str, bool):
        if runtime and isinstance(value, str) and len(value) > 200000:
            return value[:200000] + "\n[TRUNCATED: text capture limit]"
        return value
    if type(value) is int:
        return str(value) if runtime and "seed" in str(key).lower() else value
    if type(value) is float:
        return value if math.isfinite(value) else str(value)
    if type(value) in (list, tuple):
        items = value[:512] if runtime else value
        result = [sanitize(item, key, depth + 1, runtime) for item in items]
        if len(items) != len(value):
            result.append("[NOT CAPTURED: list limit]")
        return result
    if type(value) is dict:
        return {str(k): sanitize(v, str(k), depth + 1, runtime) for k, v in value.items()}
    return "[NOT CAPTURED: " + type(value).__name__ + "]"


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def text_rows(nodes, source):
    rows = []
    for node_id, node in nodes.items():
        node_type = str(node.get("class_type", "unknown"))
        invocations = node.get("invocations", [node.get("inputs", {})])
        for invocation, inputs in enumerate(invocations):
            for name, value in inputs.items():
                if SECRET.search(name):
                    continue
                if not (TEXT.search(name) or (name == "value" and "string" in node_type.lower())):
                    continue
                values = value if source == "resolved_node_input" and isinstance(value, list) else [value]
                for index, item in enumerate(values):
                    if isinstance(item, str) and item and not item.startswith("[NOT CAPTURED:"):
                        rows.append({"node_id": str(node_id), "class_type": node_type, "input": name, "invocation_index": invocation, "list_index": index, "text": item, "source": source})
    return rows


def indexed_values(nodes, pattern, source):
    return [{"node_id": str(node_id), "class_type": node.get("class_type", "unknown"), "input": name, "value": sanitize(value, name, runtime=True), "source": source, "invocation_index": invocation}
            for node_id, node in nodes.items() for invocation, inputs in enumerate(node.get("invocations", [node.get("inputs", {})])) for name, value in inputs.items()
            if pattern.search(name) and not SECRET.search(name)]


def output_files(outputs, root):
    """Only attach records to reported existing files inside the configured output root."""
    found = {}
    root = Path(root).resolve()

    def walk(value, node_id):
        if isinstance(value, dict):
            if value.get("type") == "output" and isinstance(value.get("filename"), str):
                subfolder = value.get("subfolder", "")
                if isinstance(subfolder, str):
                    path = (root / subfolder / value["filename"]).resolve()
                    if path.is_relative_to(root) and path.is_file():
                        rel = path.relative_to(root).as_posix()
                        found[(str(node_id), rel)] = {"node_id": str(node_id), "relative_output_path": rel, "size_bytes": path.stat().st_size}
            for item in value.values():
                walk(item, node_id)
        elif isinstance(value, list):
            for item in value:
                walk(item, node_id)

    for node_id, values in outputs.items():
        walk(values, node_id)
    return list(found.values())


def cached_nodes(history):
    result = set()
    for message in (history.get("status") or {}).get("messages", []):
        if isinstance(message, (list, tuple)) and len(message) > 1 and message[0] == "execution_cached" and isinstance(message[1], dict):
            result.update(str(item) for item in message[1].get("nodes", []))
    return result


def environment():
    data = {"python": platform.python_version(), "platform": platform.platform(), "recorder_version": VERSION}
    core_version = sys.modules.get("comfyui_version")
    data["comfyui_version"] = getattr(core_version, "__version__", None)
    torch = sys.modules.get("torch")
    if torch is not None:
        data["torch_version"] = str(getattr(torch, "__version__", "unknown"))
        data["cuda_runtime"] = getattr(getattr(torch, "version", None), "cuda", None)
        try:
            if torch.cuda.is_initialized():
                data["gpu"] = torch.cuda.get_device_name(torch.cuda.current_device())
        except Exception:
            pass
    return data


class Recorder:
    def __init__(self, output_root, config=None, env=None):
        self.output_root = Path(output_root).resolve()
        self.root = self.output_root / "df_render_records"
        self.config = {"enabled": True, "capture_resolved_inputs": True, "write_adjacent_sidecars": True, **(config or {})}
        self.environment = env if env is not None else environment()
        self.jobs = {}
        self.lock = threading.RLock()
        self.completed_count = 0
        self.last_record = None

    def begin(self, prompt_id, prompt, extra_data):
        if not self.config["enabled"]:
            return
        prompt_id = str(prompt_id)
        started = now()
        record_id = uuid.uuid4().hex[:12]
        directory = self.root / started[:10] / safe_component(prompt_id)
        if directory.exists():
            directory = directory.with_name(directory.name + "-" + record_id)
        job = {"prompt_id": prompt_id, "record_id": record_id, "started_at": started, "clock": time.monotonic(),
               "directory": directory,
               "prompt": sanitize(prompt), "runtime": {}, "custom_nodes": {}, "capture_errors": [],
               "record_status": "running", "last_checkpoint": 0.0}
        extra = extra_data.get("extra_pnginfo", {}) if isinstance(extra_data, dict) else {}
        workflow = extra.get("workflow") if isinstance(extra, dict) else None
        with self.lock:
            self.jobs[prompt_id] = job
            atomic_json(job["directory"] / "api-prompt.json", job["prompt"])
            if workflow is not None:
                atomic_json(job["directory"] / "workflow.json", sanitize(workflow))
            job["has_workflow"] = workflow is not None
            self._write(job)

    def capture(self, prompt_id, node_id, obj, inputs, function):
        if not self.config["capture_resolved_inputs"] or function != getattr(obj, "FUNCTION", None):
            return
        with self.lock:
            job = self.jobs.get(str(prompt_id))
            if job is None:
                return
            node_id = str(node_id)
            if node_id not in job["runtime"] and len(job["runtime"]) >= 2000:
                if "Runtime node limit reached" not in job["capture_errors"]:
                    job["capture_errors"].append("Runtime node limit reached")
                return
            class_name = obj.__name__ if isinstance(obj, type) else type(obj).__name__
            class_type = job["prompt"].get(node_id, {}).get("class_type", class_name)
            values = {name: sanitize(value, name, runtime=True) for name, value in inputs.items()
                      if name not in HIDDEN and not (name == "prompt" and isinstance(value, list) and value and not isinstance(value[0], str))}
            existing = job["runtime"].get(node_id)
            if existing is None:
                job["runtime"][node_id] = {"class_type": class_type, "inputs": values, "invocation_count": 1, "invocations": [values]}
            else:
                existing["invocation_count"] += 1
                existing["inputs"] = values
                if len(existing["invocations"]) < 128:
                    existing["invocations"].append(values)
                else:
                    existing["capture_note"] = "Invocation capture capped at 128; inputs holds the latest invocation."
                    warning = "Invocation limit reached for node " + node_id
                    if warning not in job["capture_errors"]:
                        job["capture_errors"].append(warning)
            module_name = getattr(obj, "__module__", "unknown")
            module = sys.modules.get(module_name)
            module_file = getattr(module, "__file__", None)
            if module_file and "custom_nodes" in Path(module_file).parts:
                parts = Path(module_file).parts
                pack_name = parts[parts.index("custom_nodes") + 1]
                # ComfyUI may use an absolute path as a module's import name.
                # Store only the module file relative to custom_nodes.
                relative_module = "/".join(parts[parts.index("custom_nodes") + 1:])
                job["custom_nodes"][pack_name] = {"module_file_relative_to_custom_nodes": relative_module, "package_version": getattr(module, "__version__", None), "version_status": "Version may be unavailable; preserve your environment snapshot."}
            # Keep useful resolved text/settings before a potentially long or failing model call.
            if time.monotonic() - job["last_checkpoint"] >= 2 or text_rows({node_id: job["runtime"][node_id]}, "resolved_node_input"):
                atomic_json(job["directory"] / "resolved-inputs.json", job["runtime"])
                job["last_checkpoint"] = time.monotonic()

    def _record(self, job):
        submitted = text_rows(job["prompt"], "submitted_node_input")
        resolved = text_rows(job["runtime"], "resolved_node_input")
        return {
            "schema_version": 1, "recorder_version": VERSION, "record_status": job["record_status"],
            "prompt_id": job["prompt_id"], "record_id": job["record_id"], "started_at": job["started_at"], "finished_at": job.get("finished_at"),
            "execution_observation_seconds": job.get("elapsed"),
            "files": {"api_prompt": "api-prompt.json", "ui_workflow": "workflow.json" if job.get("has_workflow") else None,
                      "resolved_inputs": "resolved-inputs.json", "history": "history.json" if job.get("finished_at") else None, "prompts": "prompts.txt"},
            "text_inputs": {"submitted": submitted, "resolved": resolved},
            "settings": {"submitted": indexed_values(job["prompt"], SETTING, "submitted_node_input"),
                         "resolved": indexed_values(job["runtime"], SETTING, "resolved_node_input")},
            "model_file_inputs": {"submitted": indexed_values(job["prompt"], MODEL, "submitted_node_input"),
                                  "resolved": indexed_values(job["runtime"], MODEL, "resolved_node_input")},
            "environment": self.environment, "observed_custom_nodes": job["custom_nodes"],
            "cached_node_ids": job.get("cached", []), "outputs": job.get("outputs", []), "capture_errors": job["capture_errors"],
            "scope": ["Text fields are indexed by node and input, not automatically identified as the final conditioning prompt.",
                      "Resolved inputs are captured when a node executes. Cached nodes may have submitted settings only.",
                      "Object/tensor payloads are omitted; node invocations are capped at 128, scalar lists at 512, text at 200000 characters, and nesting at 40.",
                      "Model filenames are recorded; weights, model hashes and referenced input files are not copied.",
                      "Known named credential fields are redacted; review all records before sharing, including positional workflow widgets.",
                      "An unfinished running record may indicate a crash; it does not establish a successful render."]}

    def _write(self, job):
        record = self._record(job)
        atomic_json(job["directory"] / "run-record.json", record)
        atomic_json(job["directory"] / "resolved-inputs.json", job["runtime"])
        sections = []
        for kind in ("submitted", "resolved"):
            sections.append(kind.upper() + " TEXT INPUTS (node / input / list index)\n")
            for row in record["text_inputs"][kind]:
                sections.append(f"[{row['node_id']}] {row['class_type']} / {row['input']} / invocation {row['invocation_index']} / list {row['list_index']}\n{row['text']}\n")
        (job["directory"] / "prompts.txt").write_text("\n".join(sections), encoding="utf-8")
        return record

    def finish(self, prompt_id, history):
        with self.lock:
            job = self.jobs.get(str(prompt_id))
            if job is None:
                return
            try:
                status = (history.get("status") or {}).get("status_str", "unknown")
                job.update(record_status="completed_" + status, finished_at=now(), elapsed=round(time.monotonic() - job["clock"], 6))
                job["cached"] = sorted(cached_nodes(history))
                job["outputs"] = output_files(history.get("outputs", {}), self.output_root)
                for artifact in job["outputs"]:
                    artifact["node_cached"] = artifact["node_id"] in job["cached"]
                atomic_json(job["directory"] / "history.json", sanitize(history))
                record = self._write(job)
                if self.config["write_adjacent_sidecars"]:
                    short_id = job["record_id"]
                    for artifact in job["outputs"]:
                        path = self.output_root / artifact["relative_output_path"]
                        sidecar = path.with_name(path.name + ".df-" + short_id + ".json")
                        adjacent = {**record, "record_directory_relative_to_sidecar": os.path.relpath(job["directory"], path.parent).replace(os.sep, "/"),
                                    "this_output": artifact["relative_output_path"]}
                        atomic_json(sidecar, adjacent)
                self.completed_count += 1
                self.last_record = str(job["directory"])
                LOG.info("[DF Render Recorder] Saved %s (%s, %d output file(s))", job["directory"], status, len(job["outputs"]))
            finally:
                self.jobs.pop(str(prompt_id), None)
