import json
import sys
import tempfile
from pathlib import Path
from unittest import IsolatedAsyncioTestCase

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "diffusedframes_render_recorder"))
from dashboard import Archive, mount_routes, local_headers


class DashboardTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.output = Path(self.tmp.name)
        self.key = "2026-12-11/test-job"
        self.directory = self.output / "df_render_records" / self.key
        self.directory.mkdir(parents=True)
        self.record = {"prompt_id": "test-job", "record_status": "completed_success", "started_at": "2026-12-11T13:00:00Z",
                       "text_inputs": {"submitted": [{"text": "<img src=x onerror=alert(1)> a calm sea"}], "resolved": []},
                       "model_file_inputs": {"submitted": []}, "settings": {"submitted": [{"input": "seed", "value": "18446744073709551615"}]},
                       "outputs": [{"relative_output_path": "image.png", "node_id": "1"}]}
        (self.directory / "run-record.json").write_text(json.dumps(self.record))
        (self.directory / "prompts.txt").write_text("Fixture text")
        (self.output / "image.png").write_bytes(b"fixture-image")
        self.app = web.Application(middlewares=[local_headers])
        table = web.RouteTableDef()
        mount_routes(table, Archive(self.output), lambda: {"active": True})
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
