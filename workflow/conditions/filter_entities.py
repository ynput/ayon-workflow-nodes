from typing import Any, List, Optional, Tuple

from taskflow.engines.action_engine import engine

from ayon_workflow.plugin_system import (
    ConditionOutputAttribute,
    InputAttribute,
    WorkflowConditionTaskNode,
)

from ayon_workflow.plugins.workflow.essentials import _entity_data
from ._branching import as_list, follow_only, same_shape, split_values


class FilterEntities(WorkflowConditionTaskNode):
    """Keep the entities of some projects, types or statuses, and branch on
    what is kept and what is left."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="entities",
            description="A folder, task, product or version, or a list.",
            allow_multi_connection=True,
        ),
        InputAttribute(
            name="projects",
            description="Only in these projects, any project when empty.",
            widget={"name": "project"},
        ),
        InputAttribute(
            name="folder_types",
            description=(
                "Only these folder types (of the folder itself, or the folder "
                "of a task, product or version), any when empty."
            ),
            widget={"name": "folder_type"},
        ),
        InputAttribute(
            name="task_types",
            description=(
                "Only these task types (of a task, or the task a version was "
                "published from), any when empty."
            ),
            widget={"name": "task_type"},
        ),
        InputAttribute(
            name="product_types",
            description=(
                "Only these product types (of a product or a version), any "
                "when empty."
            ),
            widget={"name": "product_type"},
        ),
        InputAttribute(
            name="statuses",
            description="Only with one of these statuses, any when empty.",
            widget={"name": "status"},
        ),
        InputAttribute(
            name="exclude",
            description=(
                "Keep the entities that do not match instead (a deny list). "
                "Without any filter, every entity is kept."
            ),
        ),
    ]
    outputs = [
        ConditionOutputAttribute(
            name="kept",
            description=(
                "The entities that match, the same shape as the input: one "
                "entity or a list. Skipped when nothing is kept."
            ),
        ),
        ConditionOutputAttribute(
            name="left",
            description="The other entities. Skipped when none is left.",
        ),
    ]

    def execute(
        self,
        entities: Any,
        projects: Optional[List[str]] = None,
        folder_types: Optional[List[str]] = None,
        task_types: Optional[List[str]] = None,
        product_types: Optional[List[str]] = None,
        statuses: Optional[List[str]] = None,
        exclude: bool = False,
        _engine: Optional[engine.ActionEngine] = None,
        _backend_directory: Optional[str] = None,
        _main_flow_id: Optional[str] = None,
    ) -> Tuple[Any, Any]:
        items = [item for item in as_list(entities) if item is not None]
        wanted_projects = split_values(projects)
        wanted_types = {
            "folder": split_values(folder_types),
            "task": split_values(task_types),
            "product": split_values(product_types),
        }
        wanted_statuses = split_values(statuses)

        needs_records = wanted_statuses or any(
            wanted_types[kind] for kind in ("product",)
        ) or (wanted_types["folder"] or wanted_types["task"])
        records = _entity_data.fetch_records(items) if needs_records else {}

        def matches(item: Any) -> bool:
            if wanted_projects and item.project_name.lower() not in [
                p.lower() for p in wanted_projects
            ]:
                return False
            record = records.get(item.id) or {}
            for kind, wanted in wanted_types.items():
                if not wanted:
                    continue
                value = _entity_data.type_of(item, record, kind)
                if (value or "").lower() not in wanted:
                    return False
            if wanted_statuses and (
                (record.get("status") or "").lower() not in wanted_statuses
            ):
                return False
            return True

        has_filters = wanted_projects or wanted_statuses or any(
            wanted_types.values()
        )
        kept, left = [], []
        for item in items:
            if not has_filters:
                kept.append(item)
            elif matches(item) != bool(exclude):
                kept.append(item)
            else:
                left.append(item)

        self.log.info("Kept %d, left %d.", len(kept), len(left))
        follow = [
            name for name, group in (("kept", kept), ("left", left)) if group
        ]
        follow_only(self, follow, _engine, _backend_directory, _main_flow_id)
        return same_shape(entities, kept), same_shape(entities, left)
