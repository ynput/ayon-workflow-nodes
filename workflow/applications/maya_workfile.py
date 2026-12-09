""" plugin.workflow.applications.maya_workfile
"""
from typing import Optional

from ayon_workflow.datatypes import ContextItem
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
import runpy

import maya.standalone
maya.standalone.initialize()

from maya import cmds

parser = argparse.ArgumentParser()
parser.add_argument("--maya_file", required=True)
parser.add_argument("--script", required=True)
parser.add_argument("--output_workfile", required=True)
parser.add_argument("--input_path")
args = parser.parse_args()

cmds.file(args.maya_file, open=True, force=True)

runpy.run_path(
    args.script,
    init_globals={"input_path": args.input_path},
    run_name="__main__",
)

cmds.file(rename=args.output_workfile)
is_ascii = args.output_workfile.endswith(".ma")
file_type = "mayaAscii" if is_ascii else "mayaBinary"
cmds.file(save=True, force=True, type=file_type)

maya.standalone.uninitialize()
"""


class MayaWorkfile(WorkflowTaskNode):
    """ Edit a Maya scene from a script and save it as a new workfile.

    The script runs in the opened scene, with `input_path` in its globals.
    """
    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="context",
            description="The workfile context.",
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
            name="python_script_path",
            description="The path to a python script.",
            widget={
                "name": "filepath",
                "caption": "Select a Python file",
                "filter": "Python Script (*.py)",
            },
        ),
        InputAttribute(
            name="output_workfile",
            description="The output workfile (.ma or .mb).",
        ),
        InputAttribute(
            name="input_resource_path",
            description="A path to an input resource",
            widget={"name": "filepath"},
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
            name="maya_workfile",
            description="The output workfile",
        ),
    ]

    def execute(
        self,
        context: ContextItem,
        maya_scene_path: str,
        python_script_path: str,
        output_workfile: str,
        input_resource_path: Optional[str] = None,
        maya_application_variant: Optional[str] = None,
        log_file: Optional[str] = None,
        restrict_to_task: Optional[bool] = False,
    ) -> str:
        python_script_path = _base.check_python_script_path(
            context.project_name,
            python_script_path,
        )
        maya_scene_path = remap_input(
            maya_scene_path,
            project_name=context.project_name,
        )
        output_workfile = remap_input(
            output_workfile,
            project_name=context.project_name,
        )
        temp_dir, mayapy_script_path = _base.get_temp_python_script_path(
            context.project_name,
            default_content=_MAYAPY_SCRIPT,
            suffix_name="maya_workfile",
        )

        app_args = [
            mayapy_script_path,
            "--maya_file", maya_scene_path,
            "--script", python_script_path,
            "--output_workfile", output_workfile,
        ]

        if input_resource_path:
            input_resource_path = remap_input(
                input_resource_path,
                project_name=context.project_name,
            )
            app_args.extend(["--input_path", input_resource_path])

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

        return output_workfile
