from typing import Any, Dict, List, Optional

import ayon_api

from ayon_workflow.plugin_system import (
    InputAttribute,
    OutputAttribute,
    WorkflowTaskNode,
)


SETTINGS_PREFIX = "ayon+settings://"
VARIANTS = ["production", "staging"]


def _paths(text: Any) -> List[List[str]]:
    """ [addon, key, key...] per settings path, one path per line.
    """
    if isinstance(text, str):
        lines = text.splitlines()
    else:
        lines = list(text or [])
    paths = []
    for line in lines:
        line = str(line).strip()
        if line.startswith(SETTINGS_PREFIX):
            line = line[len(SETTINGS_PREFIX):]
        # a settings URI may carry ?project=... or a #fragment
        line = line.split("?", 1)[0].split("#", 1)[0].strip("/")
        parts = [part for part in line.split("/") if part]
        if len(parts) >= 2:
            paths.append(parts)
    return paths


def _bundle_addons(variant: str) -> Dict[str, str]:
    bundles = ayon_api.get_bundles()
    key = "productionBundle" if variant == "production" else "stagingBundle"
    name = bundles.get(key)
    for bundle in bundles.get("bundles") or []:
        if bundle["name"] == name:
            return bundle.get("addons") or {}
    return {}


class PinProjectSettings(WorkflowTaskNode):
    """Pin studio settings into the overrides of a project, so that later
    studio changes do not reach it."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="project_name",
            description=(
                "The project name, or the event of a created project."
            ),
        ),
        InputAttribute(
            name="settings_paths",
            description=(
                "One settings path per line, as copied from the settings "
                "page: ayon+settings://core/tools/publish/template_name_profiles"
            ),
            widget={"name": "text"},
        ),
        InputAttribute(
            name="variants",
            description="The bundles whose settings are pinned.",
        ),
    ]
    outputs = [
        OutputAttribute(
            name="pinned",
            description="The settings paths pinned, per variant.",
        ),
    ]

    def execute(
        self,
        project_name: Any,
        settings_paths: str = "",
        variants: Optional[List[str]] = None,
    ) -> Dict[str, List[str]]:
        if isinstance(project_name, dict):
            # the event of a created project
            project_name = project_name.get("project")
        if not project_name:
            raise ValueError("No project to pin the settings of.")
        paths = _paths(settings_paths)
        if not paths:
            raise ValueError("No settings path to pin.")
        variants = [v for v in (variants or ["production"]) if v]

        pinned: Dict[str, List[str]] = {}
        for variant in variants:
            addons = _bundle_addons(variant)
            pinned[variant] = []
            for addon_name, *path in paths:
                version = addons.get(addon_name)
                if not version:
                    self.log.info(
                        "%s is not in the %s bundle, %s not pinned.",
                        addon_name, variant, "/".join(path),
                    )
                    continue
                response = ayon_api.raw_post(
                    f"addons/{addon_name}/{version}/overrides/{project_name}"
                    f"?variant={variant}",
                    json={"action": "pin", "path": path},
                )
                response.raise_for_status()
                pinned[variant].append("/".join([addon_name, *path]))
                self.log.info(
                    "Pinned %s/%s for %s (%s).",
                    addon_name, "/".join(path), project_name, variant,
                )
        return pinned
