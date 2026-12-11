"""Small guarded observation wrappers. No ComfyUI core file is modified."""
from __future__ import annotations
import functools
import inspect
import logging

LOG = logging.getLogger("diffusedframes.render_recorder")


def guarded(label, callback, *args):
    try:
        return callback(*args)
    except Exception as error:
        LOG.warning("[DF Render Recorder] %s failed (%s); recording may be incomplete", label, type(error).__name__)
        return None


def install_hooks(execution, recorder):
    execute_async = getattr(execution.PromptExecutor, "execute_async", None)
    node_map = getattr(execution, "_async_map_node_over_list", None)
    task_done = getattr(execution.PromptQueue, "task_done", None)
    if not (inspect.iscoroutinefunction(execute_async) and inspect.iscoroutinefunction(node_map) and callable(task_done)):
        return False, "Unsupported execution API; recorder disabled. ComfyUI 0.47.4 is the validated version."
    if list(inspect.signature(node_map).parameters)[:6] != ["prompt_id", "unique_id", "obj", "input_data_all", "func", "allow_interrupt"]:
        return False, "Unexpected node execution signature; recorder disabled."
    if getattr(execute_async, "_df_render_recorder", False):
        return False, "Recorder hooks already installed."

    @functools.wraps(execute_async)
    async def execute_wrapper(self, prompt, prompt_id, extra_data=None, *args, **kwargs):
        guarded("begin", recorder.begin, prompt_id, prompt, extra_data or {})
        return await execute_async(self, prompt, prompt_id, extra_data or {}, *args, **kwargs)

    @functools.wraps(node_map)
    async def node_wrapper(prompt_id, unique_id, obj, input_data_all, func, *args, **kwargs):
        guarded("capture", recorder.capture, prompt_id, unique_id, obj, input_data_all, func)
        return await node_map(prompt_id, unique_id, obj, input_data_all, func, *args, **kwargs)

    @functools.wraps(task_done)
    def done_wrapper(self, item_id, *args, **kwargs):
        prompt_id = None
        try:
            with self.mutex:
                item = self.currently_running.get(item_id)
                if item is not None:
                    prompt_id = item[1]
        except Exception:
            pass
        result = task_done(self, item_id, *args, **kwargs)
        if prompt_id is not None:
            def finish():
                history = self.get_history(prompt_id=prompt_id)
                if prompt_id in history:
                    recorder.finish(prompt_id, history[prompt_id])
            guarded("finish", finish)
        return result

    execute_wrapper._df_render_recorder = True
    node_wrapper._df_render_recorder = True
    done_wrapper._df_render_recorder = True
    execution.PromptExecutor.execute_async = execute_wrapper
    execution._async_map_node_over_list = node_wrapper
    execution.PromptQueue.task_done = done_wrapper
    return True, "Execution observation hooks installed."
