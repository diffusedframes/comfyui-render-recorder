import json
import sys
import tempfile
import threading
import os
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "diffusedframes_render_recorder"))
from dashboard import Archive, mount_routes, local_headers
from deletion import RecordDeletion


class DashboardTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.output = Path(self.tmp.name)
        self.key = "2026-12-11/test-job"
        self.directory = self.output / "df_render_records" / self.key
        self.directory.mkdir(parents=True)
        self.record = {"prompt_id": "test-job", "record_id": "012345abcdef", "record_status": "completed_success", "started_at": "2026-12-11T13:00:00Z",
                       "text_inputs": {"submitted": [{"text": "<img src=x onerror=alert(1)> a calm sea"}], "resolved": []},
                       "model_file_inputs": {"submitted": []}, "settings": {"submitted": [{"input": "seed", "value": "18446744073709551615"}]},
                       "outputs": [{"relative_output_path": "image.png", "node_id": "1"}]}
        (self.directory / "run-record.json").write_text(json.dumps(self.record))
        (self.directory / "prompts.txt").write_text("Fixture text")
        (self.output / "image.png").write_bytes(b"fixture-image")
        self.app = web.Application(middlewares=[local_headers])
        table = web.RouteTableDef()
        self.recorder = SimpleNamespace(lock=threading.RLock(), jobs={}, last_record=str(self.directory))
        self.deletion = RecordDeletion(Archive(self.output), self.recorder)
        mount_routes(table, Archive(self.output), lambda: {"active": True, "deletion_available": True}, self.deletion)
        self.app.add_routes(table)
        self.client = TestClient(TestServer(self.app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.tmp.cleanup()

    async def test_dashboard_and_assets_are_local_and_content_restricted(self):
        response = await self.client.get("/df-render-recorder/")
        self.assertEqual(response.status, 200)
        self.assertIn("Your renders, recorded", await response.text())
        self.assertIn("script-src 'self'", response.headers["Content-Security-Policy"])
        self.assertEqual((await self.client.get("/df-render-recorder/assets/config.json")).status, 404)
        js = await (await self.client.get("/df-render-recorder/assets/app.js")).text()
        self.assertNotIn("innerHTML", js)
        self.assertNotIn("https://", js)

    async def test_search_filters_and_large_seed_remain_exact(self):
        response = await self.client.get("/df-render-recorder/api/runs", params={"q": "18446744073709551615", "kind": "images"})
        data = await response.json()
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["counts"], {"all": 1, "images": 1, "videos": 0})
        self.assertEqual(data["runs"][0]["settings"][0]["value"], "18446744073709551615")
        self.assertEqual((await (await self.client.get("/df-render-recorder/api/runs", params={"q": "missing"})).json())["total"], 0)
        self.assertEqual((await (await self.client.get("/df-render-recorder/api/runs", params={"kind": "videos"})).json())["total"], 0)
        self.assertEqual((await (await self.client.get("/df-render-recorder/api/runs", params={"state": "completed_error"})).json())["total"], 0)

    async def test_exact_record_download_and_safe_media(self):
        r = await self.client.get("/df-render-recorder/api/file", params={"key": self.key, "name": "run-record.json"})
        self.assertEqual(r.status, 200)
        self.assertEqual(await r.read(), (self.directory / "run-record.json").read_bytes())
        self.assertIn("attachment", r.headers["Content-Disposition"])
        r = await self.client.get("/df-render-recorder/api/media", params={"key": self.key, "index": "0"})
        self.assertEqual(await r.read(), b"fixture-image")
        self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")

    async def test_traversal_and_arbitrary_output_files_are_blocked(self):
        for key in ["../../", "2026-12-11/../test-job", "C:/Windows", "2026-12-11/test-job/other"]:
            r = await self.client.get("/df-render-recorder/api/run", params={"key": key})
            self.assertEqual(r.status, 404)
        for name in ["../config.json", "config.json", "../../image.png"]:
            r = await self.client.get("/df-render-recorder/api/file", params={"key": self.key, "name": name})
            self.assertEqual(r.status, 404)
        for path in ["../outside.png", "unsafe.html"]:
            self.record["outputs"][0]["relative_output_path"] = path
            (self.directory / "run-record.json").write_text(json.dumps(self.record))
            self.assertEqual((await self.client.get("/df-render-recorder/api/media", params={"key": self.key})).status, 404)
        self.assertEqual((await self.client.get("/df-render-recorder/api/media", params={"key": self.key, "index": "-1"})).status, 400)

    async def test_unavailable_records_do_not_break_the_library(self):
        broken = self.output / "df_render_records/2026-12-11/broken"
        broken.mkdir()
        (broken / "run-record.json").write_text("{")
        data = await (await self.client.get("/df-render-recorder/api/runs")).json()
        self.assertEqual(data["counts"]["all"], 1)
        self.assertEqual(data["unavailable"], 1)
        self.assertEqual((await self.client.get("/df-render-recorder/api/file", params={"key": self.key, "name": "workflow.json"})).status, 404)

    async def test_foreign_host_and_mutations_are_rejected(self):
        self.assertEqual((await self.client.get("/df-render-recorder/", headers={"Host": "example.com"})).status, 403)
        self.assertEqual((await self.client.post("/df-render-recorder/api/file", json={})).status, 405)

    def sidecar(self, directory=None, record=None):
        directory, record = directory or self.directory, record or self.record
        path = self.output / ("image.png.df-" + record["record_id"] + ".json")
        path.write_text(json.dumps({**record, "this_output": "image.png", "record_directory_relative_to_sidecar": os.path.relpath(directory, self.output).replace(os.sep, "/")}))
        return path

    async def post(self, action, payload, headers=None):
        return await self.client.post("/df-render-recorder/api/deletion/" + action, json=payload, headers={"X-DF-Recorder-Client": "dashboard", **(headers or {})})

    async def plan(self, scope="record"):
        r = await self.post("prepare", {"scope": scope, "key": self.key})
        self.assertEqual(r.status, 200, await r.text())
        return await r.json()

    async def test_preparing_or_cancelling_a_delete_does_not_change_files(self):
        adjacent = self.sidecar()
        before = {p: p.read_bytes() for p in self.output.rglob("*") if p.is_file()}
        plan = await self.plan()
        self.assertEqual(plan["records"], 1)
        self.assertEqual(plan["adjacent_json_files"], 1)
        self.assertTrue(adjacent.exists())
        self.assertEqual(before, {p: p.read_bytes() for p in self.output.rglob("*") if p.is_file()})
        self.assertEqual((await self.post("execute", {"token": "invalid", "confirmation": "DELETE RECORD"})).status, 409)

    async def test_single_delete_preserves_original_media_unknown_files_and_other_sidecars(self):
        own = self.sidecar()
        unrelated = self.output / "image.png.df-ffffffffffff.json"
        unrelated.write_text("unrelated metadata")
        video = self.output / "original.mp4"
        video.write_bytes(b"original-video-bytes")
        inside = self.directory / "original.png"
        inside.write_bytes(b"original-inside-archive")
        notes = self.directory / "notes.txt"
        notes.write_text("keep these notes")
        before = {p: p.read_bytes() for p in [self.output / "image.png", video, inside, notes, unrelated]}
        plan = await self.plan()
        result = await (await self.post("execute", {"token": plan["token"], "confirmation": "DELETE RECORD"})).json()
        self.assertEqual(result["deleted_records"], 1)
        self.assertEqual(result["original_media_deleted"], 0)
        self.assertFalse(own.exists())
        self.assertFalse((self.directory / "run-record.json").exists())
        self.assertEqual(self.recorder.last_record, None)
        self.assertEqual(before, {p: p.read_bytes() for p in before})

    async def test_delete_all_uses_confirmed_snapshot_and_preserves_a_new_record(self):
        self.sidecar()
        second = self.output / "df_render_records/2026-12-11/second"
        second.mkdir()
        r = {**self.record, "prompt_id": "second", "record_id": "abcdef123456"}
        (second / "run-record.json").write_text(json.dumps(r))
        own_second = self.sidecar(second, r)
        plan = await self.plan("all")
        self.assertEqual(plan["records"], 2)
        newer = self.output / "df_render_records/2026-12-11/newer"
        newer.mkdir()
        (newer / "run-record.json").write_text(json.dumps({**self.record, "record_id": "111111111111"}))
        self.assertEqual((await self.post("execute", {"token": plan["token"], "confirmation": "DELETE RECORD"})).status, 400)
        result = await (await self.post("execute", {"token": plan["token"], "confirmation": "DELETE ALL RECORDS"})).json()
        self.assertEqual(result["deleted_records"], 2)
        self.assertTrue((newer / "run-record.json").exists())
        self.assertFalse(own_second.exists())
        self.assertEqual((self.output / "image.png").read_bytes(), b"fixture-image")
        self.assertEqual((await self.post("execute", {"token": plan["token"], "confirmation": "DELETE ALL RECORDS"})).status, 409)

    async def test_changed_metadata_invalidates_delete_before_any_file_is_removed(self):
        adjacent = self.sidecar()
        plan = await self.plan()
        (self.directory / "prompts.txt").write_text("changed after confirmation was prepared")
        self.assertEqual((await self.post("execute", {"token": plan["token"], "confirmation": "DELETE RECORD"})).status, 409)
        self.assertTrue(adjacent.exists())
        self.assertTrue((self.directory / "run-record.json").exists())

    async def test_active_recording_blocks_prepare_and_execute(self):
        self.recorder.jobs["active"] = {}
        self.assertEqual((await self.post("prepare", {"scope": "all"})).status, 409)
        self.recorder.jobs.clear()
        plan = await self.plan()
        self.recorder.jobs["active"] = {}
        self.assertEqual((await self.post("execute", {"token": plan["token"], "confirmation": "DELETE RECORD"})).status, 409)
        self.assertTrue((self.directory / "run-record.json").exists())

    async def test_unmatched_sidecar_is_preserved_and_prevents_deletion(self):
        adjacent = self.sidecar()
        adjacent.write_text(json.dumps({"record_id": "not-the-same-record"}))
        self.assertEqual((await self.post("prepare", {"scope": "record", "key": self.key})).status, 409)
        self.assertTrue(adjacent.exists())
        self.assertTrue((self.directory / "run-record.json").exists())

    async def test_deletion_rejects_cross_origin_and_unconfirmed_requests(self):
        self.assertEqual((await self.post("prepare", {"scope": "all"}, {"Origin": "https://example.com"})).status, 403)
        self.assertEqual((await self.post("prepare", {"scope": "all"}, {"Sec-Fetch-Site": "cross-site"})).status, 403)
        self.assertEqual((await self.client.post("/df-render-recorder/api/deletion/prepare", json={"scope": "all"})).status, 403)
        self.assertEqual((await self.client.post("/df-render-recorder/api/deletion/prepare", data="scope=all")).status, 403)
        plan = await self.plan()
        self.deletion.plans[plan["token"]]["expires"] = time.monotonic() - 1
        self.assertEqual((await self.post("execute", {"token": plan["token"], "confirmation": "DELETE RECORD"})).status, 409)

    async def test_delete_all_reports_corrupt_records_without_deleting_them(self):
        broken = self.output / "df_render_records/2026-12-11/broken"
        broken.mkdir()
        (broken / "run-record.json").write_text("{")
        plan = await self.plan("all")
        self.assertEqual(plan["skipped_records"], 1)
        result = await (await self.post("execute", {"token": plan["token"], "confirmation": "DELETE ALL RECORDS"})).json()
        self.assertEqual(result["skipped_records"], 1)
        self.assertTrue((broken / "run-record.json").exists())

    async def test_linked_metadata_and_directory_aliases_are_preserved(self):
        target = self.output / "original-video.mp4"
        target.write_bytes(b"keep-video")
        path = self.directory / "workflow.json"
        try:
            path.symlink_to(target)
        except OSError:
            self.skipTest("Symlink creation unavailable on this platform")
        self.assertEqual((await self.post("prepare", {"scope": "record", "key": self.key})).status, 409)
        self.assertTrue(target.is_file())
        self.assertTrue(path.is_symlink())

    async def test_failed_unlink_keeps_main_record_for_retry_and_preserves_media(self):
        adjacent = self.sidecar()
        plan = await self.plan()
        original = Path.unlink
        def guarded_unlink(path, *args, **kwargs):
            if path.resolve() == adjacent.resolve():
                raise PermissionError("controlled test")
            return original(path, *args, **kwargs)
        with patch.object(Path, "unlink", guarded_unlink):
            result = await (await self.post("execute", {"token": plan["token"], "confirmation": "DELETE RECORD"})).json()
        self.assertEqual(result["deleted_records"], 0)
        self.assertEqual(result["failed_records"], 1)
        self.assertTrue((self.directory / "run-record.json").exists())
        self.assertEqual((self.output / "image.png").read_bytes(), b"fixture-image")
