""" plugin.workflow.applications.houdini_workfile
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


_HYTHON_SCRIPT = """
# Default Python script from ayon-workflow.
import argparse
import runpy

import hou

parser = argparse.ArgumentParser()
parser.add_argument("--hip_file", required=True)
parser.add_argument("--script", required=True)
parser.add_argument("--output_workfile", required=True)
parser.add_argument("--input_path")
args = parser.parse_args()

hou.hipFile.load(
    args.hip_file,
    suppress_save_prompt=True,
    ignore_load_warnings=True,
)

runpy.run_path(
    args.script,
    init_globals={"input_path": args.input_path},
    run_name="__main__",
)

hou.hipFile.save(args.output_workfile)
"""


class HoudiniWorkfile(WorkflowTaskNode):
    """ Edit a Houdini scene from a script and save it as a new workfile.

    The script runs in the loaded scene, with `input_path` in its globals.
    """
    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="context",
            description="The workfile context.",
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
            description="The output workfile.",
        ),
        InputAttribute(
            name="input_resource_path",
            description="A path to an input resource",
            widget={"name": "filepath"},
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
            name="houdini_workfile",
            description="The output workfile",
        ),
    ]

    def execute(
        self,
        context: ContextItem,
        hip_path: str,
        python_script_path: str,
        output_workfile: str,
        input_resource_path: Optional[str] = None,
        houdini_application_variant: Optional[str] = None,
        log_file: Optional[str] = None,
        restrict_to_task: Optional[bool] = False,
    ) -> str:
        python_script_path = _base.check_python_script_path(
            context.project_name,
            python_script_path,
        )
        hip_path = remap_input(
            hip_path,
            project_name=context.project_name,
        )
        output_workfile = remap_input(
            output_workfile,
            project_name=context.project_name,
        )
        temp_dir, hython_script_path = _base.get_temp_python_script_path(
            context.project_name,
            default_content=_HYTHON_SCRIPT,
            suffix_name="houdini_workfile",
        )

        app_args = [
            hython_script_path,
            "--hip_file", hip_path,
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

        return output_workfile
