""" plugin.workflow.applications.maya_export
"""
import os

from typing import List, Optional, Union

from ayon_workflow.datatypes import ContextItem, FrameRange
from ayon_workflow.utils import remap_input
from ayon_workflow.plugin_system import (
    InputAttribute,
    OutputAttribute,
    WorkflowTaskNode,
)

from . import _base


_MAYAPY_SCRIPT = """
# Default Python script from ayon-workflow.
import argparse
import os

import maya.standalone
maya.standalone.initialize()

from maya import cmds, mel

parser = argparse.ArgumentParser()
parser.add_argument("--maya_file", required=True)
parser.add_argument("--export_path", required=True)
parser.add_argument("--nodes", nargs="*", default=[])
parser.add_argument("--start", type=int)
parser.add_argument("--end", type=int)
args = parser.parse_args()

cmds.file(args.maya_file, open=True, force=True)

path = args.export_path.replace("\\\\", "/")
ext = os.path.splitext(path)[1].lower()
animated = args.start is not None

if ext == ".abc":
    cmds.loadPlugin("AbcExport", quiet=True)
    job = f'-file "{path}" -uvWrite -worldSpace -dataFormat ogawa'
    if animated:
        job += f" -frameRange {args.start} {args.end}"
    for node in args.nodes:
        job += f" -root {node}"
    cmds.AbcExport(jobArg=job)

elif ext in (".usd", ".usda", ".usdc"):
    cmds.loadPlugin("mayaUsdPlugin", quiet=True)
    options = {"file": path}
    if args.nodes:
        options["exportRoots"] = args.nodes
    if animated:
        options["frameRange"] = (args.start, args.end)
    cmds.mayaUSDExport(**options)

elif ext == ".fbx":
    cmds.loadPlugin("fbxmaya", quiet=True)
    mel.eval("FBXResetExport")
    if animated:
        mel.eval("FBXExportBakeComplexAnimation -v true")
        mel.eval(f"FBXExportBakeComplexStart -v {args.start}")
        mel.eval(f"FBXExportBakeComplexEnd -v {args.end}")
    if args.nodes:
        cmds.select(args.nodes, replace=True)
        mel.eval(f'FBXExport -f "{path}" -s')
    else:
        mel.eval(f'FBXExport -f "{path}"')

else:
    raise ValueError(f"Unsupported export extension: {ext}")

maya.standalone.uninitialize()
"""


class MayaExport(WorkflowTaskNode):
    """ Export nodes of a Maya scene to Alembic, USD or FBX.

    The format comes from the output path extension.
    """
    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="context",
            description="The export context.",
        ),
        InputAttribute(
            name="maya_scene_path",
            description="The path to the Maya scene.",
            widget={
                "name": "filepath",
                "caption": "Select a Maya scene file",
                "filter": "Maya Scene (*.ma *.mb)",
            },
        ),
        InputAttribute(
            name="output_path",
            description="The exported file (.abc, .usd, .usda, .usdc, .fbx).",
        ),
        InputAttribute(
            name="nodes",
            description="Nodes to export, the whole scene if empty.",
        ),
        InputAttribute(
            name="frame_range",
            description="Frame range to export, a static export if empty.",
        ),
        InputAttribute(
            name="maya_application_variant",
            description="An application variant to use.",
        ),
        InputAttribute(
            name="log_file",
            description="Path to output logs.",
        ),
        InputAttribute(
            name="restrict_to_task",
            description="Raises if context is not a Task.",
        ),
    ]
    outputs = [
        OutputAttribute(
            name="exported_path",
            description="The exported file.",
        ),
    ]

    def execute(
        self,
        context: ContextItem,
        maya_scene_path: str,
        output_path: str,
        nodes: Optional[List[str]] = None,
        frame_range: Optional[Union[dict, FrameRange]] = None,
        maya_application_variant: Optional[str] = None,
        log_file: Optional[str] = None,
        restrict_to_task: Optional[bool] = False,
    ) -> str:
        maya_scene_path = remap_input(
            maya_scene_path,
            project_name=context.project_name,
        )
        output_path = remap_input(
            output_path,
            project_name=context.project_name,
        )
        temp_dir, mayapy_script_path = _base.get_temp_python_script_path(
            context.project_name,
            default_content=_MAYAPY_SCRIPT,
            suffix_name="maya_export",
        )

        app_args = [
            mayapy_script_path,
            "--maya_file", maya_scene_path,
            "--export_path", output_path,
        ]

        if nodes:
            app_args.extend(["--nodes", *nodes])

        if frame_range:
            if isinstance(frame_range, dict):
                frame_range = FrameRange(**frame_range)
            app_args.extend([
                "--start", str(frame_range.first_frame),
                "--end", str(frame_range.last_frame),
            ])

        if log_file:
            log_file = remap_input(
                log_file,
                project_name=context.project_name,
            )

        # Start application.
        _ = _base.run_application(
            "maya",
            context,
            app_args=app_args,
            app_application_variant=maya_application_variant,
            log_file=log_file,
            temporary_directory=temp_dir,
            restrict_to_task=restrict_to_task,
            executable_name="mayapy",
            log=self.log,
        )

        if not os.path.exists(output_path):
            raise RuntimeError(f"Expected export {output_path} is missing.")

        return output_path
