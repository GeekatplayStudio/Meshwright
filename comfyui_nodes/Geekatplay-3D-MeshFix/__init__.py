"""
Meshwright Studio for ComfyUI: repair, reduce, prepare, colour and save 3D models for
printing, inside a workflow. The work is done by the Meshwright on this computer (bridge.py).

Geekatplay Studio - Vladimir Chopine - geekatplay.com
"""
# Send to Meshwright needs nothing but Python itself, so it is loaded first and on its
# own: if the other nodes cannot load (a library missing in this ComfyUI), it still works.
from .send_node import SEND_NODE_CLASS_MAPPINGS, SEND_NODE_DISPLAY_NAME_MAPPINGS

NODE_CLASS_MAPPINGS = dict(SEND_NODE_CLASS_MAPPINGS)
NODE_DISPLAY_NAME_MAPPINGS = dict(SEND_NODE_DISPLAY_NAME_MAPPINGS)

try:
    from .nodes import NODE_CLASS_MAPPINGS as _MESH
    from .nodes import NODE_DISPLAY_NAME_MAPPINGS as _MESH_NAMES
    from .texture_nodes import TEXTURE_NODE_CLASS_MAPPINGS, TEXTURE_NODE_DISPLAY_NAME_MAPPINGS
    NODE_CLASS_MAPPINGS.update({**_MESH, **TEXTURE_NODE_CLASS_MAPPINGS})
    NODE_DISPLAY_NAME_MAPPINGS.update({**_MESH_NAMES, **TEXTURE_NODE_DISPLAY_NAME_MAPPINGS})
except Exception as e:
    print(f"[Meshwright] The mesh nodes could not be loaded ({e}); Send to Meshwright still works.")

WEB_DIRECTORY = "./web"

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]
