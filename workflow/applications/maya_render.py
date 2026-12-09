""" plugin.workflow.applications.maya_render
"""
import os

from typing import Optional, Union

from ayon_workflow.datatypes import (
    ContextItem,
    FrameRange,
    ImageSequence,
)
from ayon_workflow.utils import remap_input
from ayon_workflow.plugin_system import (
    InputAttribute,
    OutputAttribute,
    WorkflowTaskNode,
)

from . import _base


class MayaRender(WorkflowTaskNode):
    """ Renders a Maya scene with Maya's command line renderer.

    Frames are named <head><frame><tail>, with head ending with a dot.
    Maya renders a render setup layer in a <directory>/<layer> folder.
    """
    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="context",
            description="The render context.",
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
            name="output_media",
            description="The output media",
        ),
        InputAttribute(
            name="frame_range",
            description="Restrictive frame range.",
        ),
        InputAttribute(
            name="renderer",
            description="Renderer to use, the scene one if empty.",
        ),
        InputAttribute(
            name="camera",
            description="Camera to render, the scene one if empty.",
        ),
        InputAttribute(
            name="render_layer",
            description="Render setup layer to render.",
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
            name="rendered_media",
            description="The rendered media output.",
        ),
    ]

    def execute(
        self,
        context: ContextItem,
        maya_scene_path: str,
        output_media: ImageSequence,
        frame_range: Optional[Union[dict, FrameRange]] = None,
        renderer: Optional[str] = None,
        camera: Optional[str] = None,
        render_layer: Optional[str] = None,
        maya_application_variant: Optional[str] = None,
        log_file: Optional[str] = None,
        restrict_to_task: Optional[bool] = False,
    ) -> ImageSequence:
        frame_range = frame_range or output_media.frame_range
        if isinstance(frame_range, dict):
            frame_range = FrameRange(**frame_range)
        if frame_range:
            output_media.frame_range = frame_range

        remapped_output_media = remap_input(
            output_media,
            project_name=context.project_name,
        )
        if not remapped_output_media.head.endswith("."):
            raise ValueError("Maya needs an output media head ending with '.'")

        app_args = [
            "-rd", remapped_output_media.directory,
            "-im", remapped_output_media.head.rstrip("."),
            "-fnc", "name.#.ext",
            "-pad", str(remapped_output_media.padding),
            "-of", remapped_output_media.tail.lstrip("."),
        ]

        if frame_range:
            app_args.extend([
                "-s", str(frame_range.first_frame),
                "-e", str(frame_range.last_frame),
            ])

        if renderer:
            app_args.extend(["-r", renderer])

        if camera:
            app_args.extend(["-cam", camera])

        if render_layer:
            app_args.extend(["-rl", render_layer])

        maya_scene_path = remap_input(
            maya_scene_path,
            project_name=context.project_name,
        )
        app_args.append(maya_scene_path)

        if log_file:
            # Ensure logfile is unique per frame chunk.
            if frame_range:
                log_file = (
                    f"{log_file}._chunk{frame_range.first_frame}"
                    f"_{frame_range.last_frame}"
                )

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
            restrict_to_task=restrict_to_task,
            executable_name="Render",
            log=self.log,
        )

        if render_layer:
            for media in (output_media, remapped_output_media):
                media.directory = os.path.join(media.directory, render_layer)

        # Ensure expected output_media exists.
        for path in remapped_output_media:
            if not os.path.exists(path):
                raise RuntimeError(f"Expected frame {path} does not exists.")

        return output_media
