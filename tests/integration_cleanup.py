"""Destructive metadata tests ONLY for a fresh, disposable ComfyUI test output."""
import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlparse


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-directory", required=True, type=Path)
    parser.add_argument("--base-url", default="http://127.0.0.1:8190")
    parser.add_argument("--confirm-disposable-test-output", action="store_true", required=True)
    args = parser.parse_args()
    if urlparse(args.base_url).hostname not in {"127.0.0.1", "localhost", "::1"}:
        parser.error("Loopback test server required")
    root = args.output_directory.resolve()
    if not (root.parent / ".df-cleanup-test-only").is_file():
        parser.error("A separately prepared disposable runtime marker is required")
    def request(path, data=None):
        req = Request(args.base_url + "/df-render-recorder/api/" + path,
                      data=json.dumps(data).encode() if data is not None else None,
                      headers={"Content-Type": "application/json", "X-DF-Recorder-Client": "dashboard"})
        with urlopen(req, timeout=30) as response:
            return json.load(response)
    rows = request("runs")["runs"]
    assert len(rows) == 3, "Expected exactly the three synthetic jobs from integration_local.py"
    files = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in root.rglob("*") if path.suffix in {".png", ".mp4"}}
    assert len(files) == 3
    key = next(row["key"] for row in rows if row["outputs"])
    inside = root / "df_render_records" / key / "original-kept.png"
    inside.write_bytes(next(p for p in files if p.suffix == ".png").read_bytes())
    files[inside] = hashlib.sha256(inside.read_bytes()).hexdigest()
    extra = root / "unrelated.json"
    extra.write_text('{"keep": true}')
    plan = request("deletion/prepare", {"scope": "record", "key": key})
    first = request("deletion/execute", {"token": plan["token"], "confirmation": "DELETE RECORD"})
    assert first["deleted_records"] == 1 and not first["failed_records"]
    bulk = request("deletion/prepare", {"scope": "all"})
    final = request("deletion/execute", {"token": bulk["token"], "confirmation": "DELETE ALL RECORDS"})
    assert final["deleted_records"] == 2 and not final["failed_records"] and not final["skipped_records"]
    assert request("runs")["counts"]["all"] == 0
    assert not list(root.rglob("*.df-*.json"))
    assert extra.read_text() == '{"keep": true}'
    assert all(path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest for path, digest in files.items())
    print(json.dumps({"single_delete": True, "delete_all": True, "remaining_records": 0,
                      "unchanged_original_media": len(files), "unrelated_json_preserved": True,
                      "runtime": "fresh disposable CPU-only test output; no user records deleted"}, indent=2))


if __name__ == "__main__":
    main()
