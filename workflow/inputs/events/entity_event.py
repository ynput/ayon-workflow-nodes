import functools
from typing import Any, Dict, List, Optional, Tuple

import ayon_api

from ayon_workflow.datatypes import Entity
from ayon_workflow.plugin_system import (
    InputAttribute,
    OutputAttribute,
    SkipWorkflowInput,
)

from ayon_workflow.plugins.workflow.essentials import _utils
from .base import EventTrigger


ENTITY_TYPES = ("folder", "task", "product", "version")
ANY = "any"

# change: (event topic suffix, entity types that have it)
CHANGES = {
    "status changed": ("status_changed", ENTITY_TYPES),
    "created": ("created", ENTITY_TYPES),
    # the status a new entity starts with, or a changed one
    "status set": (("created", "status_changed"), ENTITY_TYPES),
    "attributes changed": ("attrib_changed", ENTITY_TYPES),
    "tags changed": ("tags_changed", ENTITY_TYPES),
    "assignees changed": ("assignees_changed", ("task",)),
}
CHANGED_BY = ["anyone", "people", "workflows"]

# Events of workflows are sent with this sender type when the runner sets
# it, otherwise they are told apart by the user of the runner.
WORKFLOW_SENDER_TYPE = "workflow"


@functools.lru_cache(maxsize=1)
def _runner_user() -> Optional[str]:
    try:
        return (ayon_api.get_user() or {}).get("name")
    except Exception:
        return None


def is_workflow_change(event: Dict[str, Any]) -> bool:
    """ Whether a workflow (this runner's user) made the change of the event.
    """
    if event.get("senderType") == WORKFLOW_SENDER_TYPE:
        return True
    user = _runner_user()
    return bool(user) and event.get("user") == user


def _lower_list(values: Any) -> List[str]:
    if isinstance(values, str):
        values = values.split(",")
    return [str(v).strip().lower() for v in values or [] if str(v).strip()]


class OnEntityEvent(EventTrigger):
    """Trigger node: when a folder, task, product or version is created or
    its status, attributes, tags or assignees change, with filters on the
    project, the statuses, the attributes and who made the change."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="event_id",
            description="The id of the event to inject.",
        ),
        InputAttribute(
            name="change",
            description="What happens to the entity.",
            widget={"name": "choice", "options": list(CHANGES)},
        ),
        InputAttribute(
            name="entity_type",
            description="Only for this entity type.",
            widget={"name": "choice", "options": [ANY, *ENTITY_TYPES]},
        ),
        InputAttribute(
            name="projects",
            description="Only in these projects, any project when empty.",
        ),
        InputAttribute(
            name="to_status",
            description=(
                "Only when the status is now one of these (not case "
                "sensitive), any status when empty. For 'status changed', "
                "'created' and 'status set'."
            ),
            widget={"name": "status"},
        ),
        InputAttribute(
            name="from_status",
            description=(
                "Only when the status was one of these before, any status "
                "when empty. For 'status changed' and 'status set' (a new "
                "entity has no status before)."
            ),
            widget={"name": "status"},
        ),
        InputAttribute(
            name="attributes",
            description=(
                "Only when one of these attributes changed, any attribute "
                "when empty. For 'attributes changed'."
            ),
            widget={"name": "attribute"},
        ),
        InputAttribute(
            name="changed_by",
            description=(
                "people: skip the changes made by workflows, so that "
                "workflows do not trigger each other. workflows: only those."
            ),
            widget={"name": "choice", "options": CHANGED_BY},
        ),
    ]
    outputs = [
        OutputAttribute(
            name="entity",
            description="The folder, task, product or version.",
        ),
        OutputAttribute(
            name="new_value",
            description=(
                "The new status (the status of a created entity), the "
                "changed attributes with their new values, the new tags or "
                "assignees."
            ),
        ),
        OutputAttribute(
            name="old_value",
            description="The value before, None for a created entity.",
        ),
        OutputAttribute(
            name="event",
            description="The event: topic, summary, payload, user...",
        ),
    ]

    @classmethod
    def get_event_topics(cls, execute_values: Dict[str, Any]) -> List[str]:
        change = (execute_values.get("change") or "status changed").lower()
        if change not in CHANGES:
            return []
        suffixes, types = CHANGES[change]
        if isinstance(suffixes, str):
            suffixes = (suffixes,)
        entity_type = (execute_values.get("entity_type") or ANY).lower()
        if entity_type in ENTITY_TYPES:
            types = [t for t in types if t == entity_type]
        return [
            f"entity.{name}.{suffix}" for name in types for suffix in suffixes
        ]

    def execute(
        self,
        event_id: Optional[str] = None,
        change: str = "status changed",
        entity_type: str = ANY,
        projects: Optional[List[str]] = None,
        to_status: Optional[List[str]] = None,
        from_status: Optional[List[str]] = None,
        attributes: Optional[List[str]] = None,
        changed_by: str = "anyone",
    ) -> Tuple[Optional[Entity], Any, Any, Optional[Dict[str, Any]]]:
        """ Return the entity, its new and old value and the event, or skip
        the workflow when the event does not match the filters.
        """
        if event_id is None:
            return None, None, None, None

        event = super().execute(event_id)
        topic = event["topic"].split(".")
        changed_type = topic[1] if len(topic) > 2 else None
        project_name = event.get("project")
        entity_id = (event.get("summary") or {}).get("entityId")
        payload = event.get("payload") or {}

        wanted_projects = _lower_list(projects)
        if wanted_projects and (project_name or "").lower() not in (
            wanted_projects
        ):
            raise SkipWorkflowInput(f"project {project_name} is not wanted")

        if changed_by not in CHANGED_BY:
            raise ValueError(
                f"changed_by must be one of {', '.join(CHANGED_BY)}."
            )
        if changed_by != "anyone":
            by_workflow = is_workflow_change(event)
            if changed_by == "people" and by_workflow:
                raise SkipWorkflowInput("a workflow made the change")
            if changed_by == "workflows" and not by_workflow:
                raise SkipWorkflowInput(f"{event.get('user')} made the change")

        if not (project_name and entity_id and changed_type in ENTITY_TYPES):
            raise SkipWorkflowInput(f"{event['topic']} has no entity")

        new_value = payload.get("newValue")
        old_value = payload.get("oldValue")
        entity = None
        suffix = topic[-1]
        if suffix == "created":
            entity = _utils.get_entity_item(
                project_name, changed_type, entity_id
            )
            data = _utils.get_entity_data(entity, fields={"status"})
            new_value, old_value = data.get("status"), None

        if suffix in ("created", "status_changed"):
            wanted = _lower_list(to_status)
            if wanted and (new_value or "").lower() not in wanted:
                raise SkipWorkflowInput(f"the status is {new_value}")
            wanted = _lower_list(from_status)
            if wanted and (old_value or "").lower() not in wanted:
                raise SkipWorkflowInput(f"the status was {old_value}")

        if suffix == "attrib_changed":
            wanted = _lower_list(attributes)
            changed = [str(key).lower() for key in (new_value or {})]
            if wanted and not set(wanted) & set(changed):
                raise SkipWorkflowInput(
                    f"changed {', '.join(changed) or 'nothing'}"
                )

        if entity is None:
            entity = _utils.get_entity_item(
                project_name, changed_type, entity_id
            )
        return entity, new_value, old_value, event
