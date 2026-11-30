"""Import the exported GLB into a fresh background Blender scene. Dimensions are reported in mm."""
import json
from pathlib import Path
import sys
import bpy
from mathutils import Vector

source,scene,report=map(Path,sys.argv[sys.argv.index("--")+1:])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(source))
meshes=[obj for obj in bpy.context.scene.objects if obj.type=="MESH"]
if not meshes:
    raise ValueError("The board exchange did not contain a mesh")
points=[obj.matrix_world@Vector(point) for obj in meshes for point in obj.bound_box]
bounds=[(max(p[i] for p in points)-min(p[i] for p in points))*1000 for i in range(3)]
bpy.context.scene.unit_settings.system="METRIC"
bpy.ops.wm.save_as_mainfile(filepath=str(scene),compress=True)
report.write_text(json.dumps({"blender_version":bpy.app.version_string,"mesh_objects":len(meshes),
                              "bounds_mm":bounds,"source":source.name},indent=2),encoding="utf-8")
