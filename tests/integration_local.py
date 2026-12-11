"""Explicit, CPU-only test against an isolated ComfyUI server on port 8190.

Requires fixture_nodes.py installed ONLY in that isolated server. No model loads.
"""
import json
from pathlib import Path
import subprocess
import time
import urllib.request
import uuid
import argparse

BASE = "http://127.0.0.1:8190"
ROOT = None
EVIDENCE = None
SEED = 18446744073709551615


def request(path, data=None):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(BASE + path, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)


def run(graph, workflow=None):
    data = {"prompt": graph, "client_id": "df-recorder-isolated-validation"}
    if workflow is not None:
        data["extra_data"] = {"extra_pnginfo": {"workflow": workflow}}
    result = request("/prompt", data)
    prompt_id = result["prompt_id"]
    for _ in range(120):
        history = request("/history/" + prompt_id)
        if prompt_id in history:
            # History is published just before the sidecars finish writing.
            for _ in range(100):
                directories = list((ROOT / "df_render_records").glob("*/" + prompt_id))
                if directories:
                    record = json.loads((directories[0] / "run-record.json").read_text(encoding="utf-8"))
                    if record["record_status"].startswith("completed_"):
                        time.sleep(0.1)
                        return directories[0], record, history[prompt_id]
                time.sleep(0.05)
        time.sleep(0.25)
    raise TimeoutError(prompt_id)


def main():
    assert request("/df-render-recorder/status")["active"]
    graph = {
        "1": {"class_type": "EmptyImage", "inputs": {"width": 64, "height": 64, "batch_size": 2, "color": int(uuid.uuid4().hex[:6], 16)}},
        "2": {"class_type": "DFRecorderFixtureText", "inputs": {"prompt": "Synthetic recorder validation; no client assets. " + uuid.uuid4().hex, "seed": SEED}},
        "3": {"class_type": "DFRecorderFixtureConsumer", "inputs": {"text": ["2", 0], "filename_prefix": "df_recorder_validation/image"}},
        "4": {"class_type": "SaveImage", "inputs": {"images": ["1", 0], "filename_prefix": ["3", 0]}},
        "5": {"class_type": "CreateVideo", "inputs": {"images": ["1", 0], "fps": 4}},
        "6": {"class_type": "SaveVideo", "inputs": {"video": ["5", 0], "filename_prefix": "df_recorder_validation/video", "format": "mp4"}},
    }
    workflow = {"version": 0.4, "nodes": [], "links": [], "groups": [], "config": {}, "extra": {"validation_fixture": True}}
    directory, record, history = run(graph, workflow)
    assert record["record_status"] == "completed_success", history["status"]
    assert json.loads((directory / "workflow.json").read_text()) == workflow
    assert json.loads((directory / "api-prompt.json").read_text())["2"]["inputs"]["seed"] == SEED
    assert any(row["text"].endswith("resolved locally | seed=" + str(SEED)) for row in record["text_inputs"]["resolved"])
    assert any(row["value"] == [str(SEED)] for row in record["settings"]["resolved"] if row["input"] == "seed")
    assert any(row["input"] == "fps" and row["value"] == [4.0] for row in record["settings"]["resolved"])
    assert not record["cached_node_ids"], "First validation graph must execute all nodes"
    paths = [ROOT / output["relative_output_path"] for output in record["outputs"]]
    assert len(paths) == 3, record["outputs"]
    from PIL import Image
    for path in paths:
        assert path.with_name(path.name + ".df-" + record["record_id"] + ".json").is_file(), path
        if path.suffix == ".png":
            with Image.open(path) as image:
                assert "prompt" in image.info and "workflow" in image.info
        elif path.suffix == ".mp4":
            probe = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)]))
            assert probe["streams"][0]["width"] == 64
            assert "prompt" in probe["format"]["tags"] and "workflow" in probe["format"]["tags"]
    _, cached, _ = run(graph, workflow)
    assert cached["record_status"] == "completed_success"
    assert cached["cached_node_ids"]
    assert len(cached["outputs"]) == 3
    assert all(item["node_cached"] for item in cached["outputs"])
    assert all(path.with_name(path.name + ".df-" + record["record_id"] + ".json").is_file() for path in paths)
    _, failure, _ = run({"1": {"class_type": "DFRecorderFixtureFailure", "inputs": {"text": "Controlled validation failure"}}})
    assert failure["record_status"] == "completed_error"
    assert not failure["outputs"]
    summary = {"comfyui_version": record["environment"]["comfyui_version"], "recorder_version": record["recorder_version"],
               "mode": "Isolated CPU utility graphs; no model inference or production workflows",
               "checks": ["Native PNG and MP4 sidecars", "Native embedded metadata retained", "Submitted workflow and API graph",
                          "Resolved linked text", "Exact unsigned 64-bit seed", "Cached output provenance", "Controlled execution failure"],
               "output_files": len(paths), "completed_jobs": request("/df-render-recorder/status")["completed_jobs_recorded"]}
    (EVIDENCE / "integration-result.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=BASE)
    parser.add_argument("--output-directory", required=True, type=Path, help="Output directory of an isolated CPU-only test server")
    parser.add_argument("--evidence-directory", required=True, type=Path)
    options = parser.parse_args()
    BASE = options.base_url.rstrip("/")
    from urllib.parse import urlparse
    if urlparse(BASE).hostname not in {"127.0.0.1", "localhost", "::1"}:
        parser.error("Use an isolated loopback test server")
    ROOT = options.output_directory.resolve()
    EVIDENCE = options.evidence_directory.resolve()
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    main()
