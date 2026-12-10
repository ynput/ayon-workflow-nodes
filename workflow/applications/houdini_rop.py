""" plugin.workflow.applications.houdini_rop
"""
from typing import Optional, Union

from ayon_workflow.datatypes import ContextItem, FrameRange
from ayon_workflow.utils import remap_input
from ayon_workflow.plugin_system import (
    InputAttribute,
    OutputAttribute,
    WorkflowTaskNode,
)

from . import _base


_HYTHON_SCRIPT = """
# Default Python script from ayon-workflow.
import argparse

import hou

# Output parameter of the common ROPs: Geometry, Alembic, FBX, USD,
# USD Render, Karma, OpenGL, Mantra.
OUTPUT_PARMS = (
    "sopoutput", "filename", "lopoutput", "outputimage", "picture",
    "vm_picture",
)

parser = argparse.ArgumentParser()
parser.add_argument("--hip_file", required=True)
parser.add_argument("--rop_path", required=True)
parser.add_argument("--output_path", required=True)
parser.add_argument("--start", type=int)
parser.add_argument("--end", type=int)
args = parser.parse_args()

hou.hipFile.load(
    args.hip_file,
    suppress_save_prompt=True,
    ignore_load_warnings=True,
)

rop = hou.node(args.rop_path)
if rop is None:
    raise ValueError(f"Unknown ROP node: {args.rop_path}")

parm = next(
    (rop.parm(name) for name in OUTPUT_PARMS if rop.parm(name)),
    None,
)
if parm is None:
    raise ValueError(f"Unknown output parameter for {args.rop_path}")
parm.set(args.output_path.replace("\\\\", "/"))

options = {"verbose": True, "output_progress": True}
if args.start is not None:
    options["frame_range"] = (args.start, args.end, 1)
rop.render(**options)
"""


class HoudiniROP(WorkflowTaskNode):
    """ Render a ROP of a Houdini scene: simulation cache, geometry,
    Alembic, FBX or USD export, or a render.

    The output path may use Houdini variables like $F4, it is returned
    as is.
    """
    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="context",
            description="The ROP context.",
        ),
        InputAttribute(
            name="hip_path",
            description="The path to the Houdini scene.",
            widget={
                "name": "filepath",
                "caption": "Select a Houdini scene file",
                "filter": "Houdini Scene (*.hip *.hiplc *.hipnc)",
            },
        ),
        InputAttribute(
            name="rop_path",
            description="The ROP node to render, e.g. /out/geometry1.",
        ),
        InputAttribute(
            name="output_path",
            description="The ROP output path, e.g. /cache/sim.$F4.bgeo.sc.",
        ),
        InputAttribute(
            name="frame_range",
            description="Frame range to render, the ROP one if empty.",
        ),
        InputAttribute(
            name="houdini_application_variant",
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
            name="output_path",
            description="The ROP output path.",
        ),
    ]

    def execute(
        self,
        context: ContextItem,
        hip_path: str,
        rop_path: str,
        output_path: str,
        frame_range: Optional[Union[dict, FrameRange]] = None,
        houdini_application_variant: Optional[str] = None,
        log_file: Optional[str] = None,
        restrict_to_task: Optional[bool] = False,
    ) -> str:
        hip_path = remap_input(
            hip_path,
            project_name=context.project_name,
        )
        temp_dir, hython_script_path = _base.get_temp_python_script_path(
            context.project_name,
            default_content=_HYTHON_SCRIPT,
            suffix_name="houdini_rop",
        )

        output_path = remap_input(
            output_path,
            project_name=context.project_name,
        )
        app_args = [
            hython_script_path,
            "--hip_file", hip_path,
            "--rop_path", rop_path,
            "--output_path", output_path,
        ]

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
            "houdini",
            context,
            app_args=app_args,
            app_application_variant=houdini_application_variant,
            log_file=log_file,
            temporary_directory=temp_dir,
            restrict_to_task=restrict_to_task,
            executable_name="hython",
            log=self.log,
        )

        return output_path
