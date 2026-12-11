import asyncio
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "diffusedframes_render_recorder"))
from recorder import Recorder, sanitize, output_files
from hooks import install_hooks


class Encoder:
    FUNCTION = "encode"


class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.recorder = Recorder(self.root, env={"comfyui_version": "test"})

    def tearDown(self):
        self.tmp.cleanup()

    def begin(self, prompt_id="job-1"):
        prompt = {"1": {"class_type": "Encoder", "inputs": {"text": ["2", 0], "seed": 18446744073709551615, "api_key": "never-save-this"}},
                  "2": {"class_type": "PrimitiveString", "inputs": {"value": "Original prompt"}}}
        self.recorder.begin(prompt_id, prompt, {"extra_pnginfo": {"workflow": {"nodes": [], "secretKey": "never-save-this"}}, "auth_token_comfy_org": "never-save-this"})
        return self.recorder.jobs[prompt_id]["directory"]

    def test_submitted_and_resolved_inputs_and_large_seeds_are_distinct(self):
        directory = self.begin()
        self.recorder.capture("job-1", "1", Encoder(), {"text": ["Enhanced prompt"], "seed": [18446744073709551615], "api_key": ["never-save-this"]}, "encode")
        self.recorder.capture("job-1", "1", Encoder(), {"text": ["Second invocation"], "seed": [42]}, "encode")
        self.recorder.finish("job-1", {"outputs": {}, "status": {"status_str": "success", "messages": []}})
        record = json.loads((directory / "run-record.json").read_text())
        self.assertEqual([row["text"] for row in record["text_inputs"]["resolved"]], ["Enhanced prompt", "Second invocation"])
        self.assertEqual(record["settings"]["resolved"][0]["value"], ["18446744073709551615"])
        api = json.loads((directory / "api-prompt.json").read_text())
        self.assertEqual(api["1"]["inputs"]["seed"], 18446744073709551615)
        self.assertEqual(api["1"]["inputs"]["api_key"], "[REDACTED]")
        self.assertNotIn("never-save-this", "".join(path.read_text() for path in directory.iterdir()))
        self.assertEqual(record["record_status"], "completed_success")

    def test_completion_and_cached_output_sidecars_never_overwrite_an_earlier_record(self):
        file = self.root / "video" / "test.mp4"
        file.parent.mkdir()
        file.write_bytes(b"not-a-real-video-fixture")
        outputs = {"3": {"gifs": [{"filename": file.name, "subfolder": "video", "type": "output"}]}}
        first = self.begin()
        self.recorder.finish("job-1", {"outputs": outputs, "status": {"status_str": "success", "messages": []}})
        second = self.begin()
        self.recorder.finish("job-1", {"outputs": outputs, "status": {"status_str": "success", "messages": [["execution_cached", {"nodes": ["3"]}]]}})
        self.assertNotEqual(first, second)
        self.assertEqual(len(list(file.parent.glob("test.mp4.df-*.json"))), 2)
        self.assertTrue(json.loads((second / "run-record.json").read_text())["outputs"][0]["node_cached"])
        self.assertEqual(file.read_bytes(), b"not-a-real-video-fixture")

    def test_failure_retains_the_archive_without_claiming_success(self):
        directory = self.begin()
        self.recorder.finish("job-1", {"outputs": {}, "status": {"status_str": "error", "messages": []}})
        self.assertEqual(json.loads((directory / "run-record.json").read_text())["record_status"], "completed_error")
        self.assertEqual(self.recorder.jobs, {})

    def test_running_record_exists_before_a_render_can_crash(self):
        directory = self.begin()
        self.assertEqual(json.loads((directory / "run-record.json").read_text())["record_status"], "running")

    def test_only_existing_reported_output_paths_inside_root_are_accepted(self):
        good = self.root / "valid.png"
        good.write_bytes(b"fixture")
        outside = self.root.parent / (self.root.name + "-outside.png")
        outside.write_bytes(b"fixture")
        try:
            values = {"1": {"images": [
                {"filename": "valid.png", "subfolder": "", "type": "output"},
                {"filename": "valid.png", "subfolder": "", "type": "temp"},
                {"filename": str(outside), "type": "output"},
                {"filename": "missing.png", "type": "output"},
            ]}}
            self.assertEqual([row["relative_output_path"] for row in output_files(values, self.root)], ["valid.png"])
        finally:
            outside.unlink()

    def test_objects_are_never_converted_or_copied(self):
        class TensorLike:
            def __repr__(self):
                raise AssertionError("must not inspect tensor data")
            def tolist(self):
                raise AssertionError("must not copy tensor data")
        self.assertEqual(sanitize(TensorLike()), "[NOT CAPTURED: TensorLike]")
        for key in ["api_key", "apiKey", "auth_token_comfy_org", "accessToken", "token", "password", "secretKey", "Authorization"]:
            self.assertEqual(sanitize("never-save-this", key), "[REDACTED]")

    def test_disabled_config_writes_nothing(self):
        disabled = Recorder(self.root, {"enabled": False}, env={})
        disabled.begin("job", {}, {})
        self.assertFalse(disabled.root.exists())


class HookTests(unittest.IsolatedAsyncioTestCase):
    def engine(self):
        class Executor:
            async def execute_async(self, prompt, prompt_id, extra_data={}, execute_outputs=[]):
                return "original-execution-result"
        class Queue:
            def __init__(self):
                self.mutex = threading.RLock()
                self.currently_running = {7: (0, "job", {}, {}, [])}
                self.history = {}
            def task_done(self, item_id, history_result, status=None, process_item=None):
                self.currently_running.pop(item_id)
                self.history["job"] = history_result
                return "original-completion-result"
            def get_history(self, prompt_id):
                return {prompt_id: self.history[prompt_id]}
        async def node_map(prompt_id, unique_id, obj, input_data_all, func, allow_interrupt=False, **kwargs):
            if func == "fail":
                raise ValueError("original-node-error")
            return ["original-node-result"]
        return SimpleNamespace(PromptExecutor=Executor, PromptQueue=Queue, _async_map_node_over_list=node_map)

    async def test_observer_failures_never_replace_render_results_or_exceptions(self):
        class BrokenRecorder:
            def begin(self, *args): raise OSError("disk-full")
            def capture(self, *args): raise OSError("disk-full")
            def finish(self, *args): raise OSError("disk-full")
        engine = self.engine()
        self.assertTrue(install_hooks(engine, BrokenRecorder())[0])
        self.assertEqual(await engine.PromptExecutor().execute_async({}, "job"), "original-execution-result")
        self.assertEqual(await engine._async_map_node_over_list("job", "1", Encoder(), {}, "encode"), ["original-node-result"])
        with self.assertRaisesRegex(ValueError, "original-node-error"):
            await engine._async_map_node_over_list("job", "1", Encoder(), {}, "fail")
        self.assertEqual(engine.PromptQueue().task_done(7, {}), "original-completion-result")
        self.assertFalse(install_hooks(engine, BrokenRecorder())[0])

    async def test_unknown_execution_apis_are_left_unmodified(self):
        engine = self.engine()
        original = engine.PromptExecutor.execute_async
        engine._async_map_node_over_list = lambda *args: None
        self.assertFalse(install_hooks(engine, object())[0])
        self.assertIs(engine.PromptExecutor.execute_async, original)


if __name__ == "__main__":
    unittest.main()
