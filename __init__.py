"""ComfyUI entry point when this repository is cloned into custom_nodes.

The release ZIP flattens the implementation into its install folder instead.
"""
from .diffusedframes_render_recorder import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS, __version__

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "__version__"]
