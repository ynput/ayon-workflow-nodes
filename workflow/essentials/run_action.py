from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode

import ayon_api

from ayon_workflow.plugin_system import (
    InputAttribute,
    OutputAttribute,
    WorkflowTaskNode,
)

from ayon_workflow.plugins.workflow.conditions._branching import as_list
from . import _entity_data
from .lists import EntityList


VARIANTS = ["production", "staging"]


def addon_version_of(addon_name: str, variant: str) -> str:
    """ The version of an addon in the production or staging bundle.
    """
    bundles = ayon_api.get_bundles()
    key = "productionBundle" if variant == "production" else "stagingBundle"
    bundle_name = bundles.get(key)
    for bundle in bundles.get("bundles") or []:
        if bundle["name"] == bundle_name:
            version = (bundle.get("addons") or {}).get(addon_name)
            if version:
                return version
    raise ValueError(f"{addon_name} is not in the {variant} bundle.")


def _contexts(targets: List[Any]) -> List[Dict[str, Any]]:
    """ Action contexts: one per list, one per project and entity type.
    """
    contexts = []
    groups: Dict[Tuple[str, str], List[Any]] = defaultdict(list)
    for target in targets:
        if isinstance(target, EntityList):
            contexts.append({
                "projectName": target.project_name,
                "entityType": "list",
                "entityIds": [target.list_id],
                "entitySubtypes": [target.item_type],
            })
            continue
        entity_type = getattr(target, "entity_type", None)
        if entity_type not in ("folder", "task", "product", "version"):
            raise ValueError(f"Cannot run an action on {target}.")
        groups[(target.project_name, entity_type)].append(target)

    for (project_name, entity_type), entities in groups.items():
        records = _entity_data.fetch_records(entities)
        subtypes = set()
        for entity in entities:
            record = records.get(entity.id) or {}
            kind = {"folder": "folder", "task": "task"}.get(entity_type)
            if kind:
                subtype = _entity_data.type_of(entity, record, kind)
                if subtype:
                    subtypes.add(subtype)
        contexts.append({
            "projectName": project_name,
            "entityType": entity_type,
            "entityIds": [entity.id for entity in entities],
            "entitySubtypes": sorted(subtypes),
        })
    return contexts


def _auth_headers() -> Dict[str, str]:
    """ The action endpoint reads the Authorization header: an API key for a
    service, the session token for a user.
    """
    con = ayon_api.get_server_api_connection()
    headers = dict(con.get_headers())
    token = con.access_token
    if ayon_api.is_service_user():
        headers["Authorization"] = f"ApiKey {token}"
    else:
        headers["Authorization"] = f"Bearer {token}"
    return headers


class RunAction(WorkflowTaskNode):
    """Run a server action of an addon (the actions of the web UI menus) on
    entities or lists."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="targets",
            description=(
                "The folders, tasks, products, versions or lists to run the "
                "action on."
            ),
            allow_multi_connection=True,
        ),
        InputAttribute(
            name="addon_name",
            description="The addon of the action, for example review.",
        ),
        InputAttribute(
            name="identifier",
            description="The identifier of the action.",
        ),
        InputAttribute(
            name="addon_version",
            description=(
                "The addon version, the one of the bundle of the variant when "
                "empty."
            ),
        ),
        InputAttribute(
            name="variant",
            description="The bundle to take the addon version from.",
            widget={"name": "choice", "options": VARIANTS},
        ),
        InputAttribute(
            name="form_data",
            description=(
                "Answers to the form of an action that asks for one, by "
                "field name, for example {\"label\": \"Client delivery\"}."
            ),
        ),
    ]
    outputs = [
        OutputAttribute(
            name="responses",
            description="What the action returned, one per context.",
        ),
    ]

    def execute(
        self,
        targets: Any,
        addon_name: str,
        identifier: str,
        addon_version: Optional[str] = None,
        variant: str = "production",
        form_data: Optional[dict] = None,
    ) -> List[Dict[str, Any]]:
        if not addon_name or not identifier:
            raise ValueError("Set the addon name and the action identifier.")
        items = [t for t in as_list(targets) if t is not None]
        if not items:
            self.log.info("Nothing to run %s on.", identifier)
            return []
        version = addon_version or addon_version_of(addon_name, variant)
        query = urlencode({
            "addonName": addon_name,
            "addonVersion": version,
            "identifier": identifier,
            "variant": variant,
        })
        con = ayon_api.get_server_api_connection()
        responses = []
        for context in _contexts(items):
            if form_data:
                context["formData"] = form_data
            response = con.raw_post(
                f"actions/execute?{query}",
                json=context,
                headers=_auth_headers(),
            )
            response.raise_for_status()
            data = response.data or {}
            if not data.get("success", True):
                raise RuntimeError(
                    f"{identifier} failed: {data.get('message')}"
                )
            if data.get("type") == "form":
                # nobody is there to fill it in: the action did nothing
                fields = (data.get("payload") or {}).get("fields") or []
                names = [f.get("name") for f in fields if f.get("name")]
                raise RuntimeError(
                    f"{identifier} asks for a form ({', '.join(names)}): "
                    "answer it in form data."
                )
            self.log.info(
                "%s on %s %s: %s", identifier, context["entityType"],
                context["entityIds"], data.get("message"),
            )
            responses.append(data)
        return responses
