"""Diffused Frames Render Recorder: automatic local records, no graph node required."""
import json
import logging
import os
from pathlib import Path

from .recorder import Recorder, VERSION
from .hooks import install_hooks

NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}
__version__ = VERSION
LOGGER = logging.getLogger("diffusedframes.render_recorder")


def load_config():
    config = {"enabled": True, "capture_resolved_inputs": True, "write_adjacent_sidecars": True}
    path = Path(__file__).with_name("config.json")
    if path.exists():
        saved = json.loads(path.read_text(encoding="utf-8-sig"))
        for key in config:
            if key in saved:
                if type(saved[key]) is not bool:
                    raise ValueError("Config flags must be booleans")
                config[key] = saved[key]
    if os.environ.get("DF_RENDER_RECORDER_DISABLED", "").lower() in ("1", "true", "yes"):
        config["enabled"] = False
    return config


def boot():
    import execution
    import folder_paths
    from comfy.cli_args import args
    from server import PromptServer
    from aiohttp import web

    config = load_config()
    if args.disable_metadata:
        config["enabled"] = False
    recorder = Recorder(folder_paths.get_output_directory(), config)
    if config["enabled"]:
        active, message = install_hooks(execution, recorder)
    else:
        active, message = False, "Disabled by config, environment or ComfyUI --disable-metadata."
    LOGGER.info("[DF Render Recorder %s] %s", VERSION, message)

    @PromptServer.instance.routes.get("/df-render-recorder/status")
    async def status(_request):
        if "text/html" in _request.headers.get("Accept", ""):
            raise web.HTTPFound("/df-render-recorder/")
        return web.json_response(current_status())

    def current_status():
        return {"version": VERSION, "active": active, "message": message,
                                  "records_directory": str(recorder.root), "completed_jobs_recorded": recorder.completed_count,
                                  "last_record_directory": recorder.last_record, "configuration": config, "deletion_available": True}

    try:
        from .dashboard import Archive, mount_routes
        from .deletion import RecordDeletion
        archive = Archive(folder_paths.get_output_directory())
        mount_routes(PromptServer.instance.routes, archive, current_status, RecordDeletion(archive, recorder))
    except Exception as error:
        LOGGER.warning("[DF Render Recorder] Dashboard unavailable (%s); recording configuration is unchanged", type(error).__name__)
    return recorder


try:
    RECORDER = boot()
except Exception as error:
    LOGGER.warning("[DF Render Recorder] Startup failed (%s); ComfyUI continues without recording", type(error).__name__)
    RECORDER = None
