from typing import Any, List, Optional, Tuple

from taskflow.engines.action_engine import engine

from ayon_workflow.plugin_system import (
    ConditionOutputAttribute,
    InputAttribute,
    OutputAttribute,
    WorkflowConditionTaskNode,
)

from ayon_workflow.plugins.workflow.essentials import _entity_data
from ._branching import as_list, follow_only, split_values


MODES = ["all", "any", "none"]


class CheckEntities(WorkflowConditionTaskNode):
    """Branch on whether all, any or none of the entities have one of the
    statuses."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="input_data",
            description=(
                "The data passed on to the branch that runs, the entities "
                "when not set."
            ),
        ),
        InputAttribute(
            name="entities",
            description="The folders, tasks, products or versions to check.",
            allow_multi_connection=True,
        ),
        InputAttribute(
            name="mode",
            description=(
                "all: every entity has one of the statuses, any: at least "
                "one, none: not a single one. No entities never holds."
            ),
            widget={"name": "choice", "options": MODES},
        ),
        InputAttribute(
            name="statuses",
            description="The statuses to look for (not case sensitive).",
            widget={"name": "status"},
        ),
    ]
    outputs = [
        ConditionOutputAttribute(
            name="on_True",
            description="The input data when the check holds.",
        ),
        ConditionOutputAttribute(
            name="on_False",
            description="The input data when it does not.",
        ),
        OutputAttribute(
            name="matching",
            description="The entities with one of the statuses.",
        ),
        OutputAttribute(
            name="not_matching",
            description="The other entities.",
        ),
    ]

    def execute(
        self,
        input_data: Any = None,
        entities: Any = None,
        mode: str = "all",
        statuses: Optional[List[str]] = None,
        _engine: Optional[engine.ActionEngine] = None,
        _backend_directory: Optional[str] = None,
        _main_flow_id: Optional[str] = None,
    ) -> Tuple[Any, Any, List[Any], List[Any]]:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}.")
        wanted = split_values(statuses)
        if not wanted:
            raise ValueError("No statuses to check.")

        items = [item for item in as_list(entities) if item is not None]
        records = _entity_data.fetch_records(items)
        matching, not_matching = [], []
        for item in items:
            status = (records.get(item.id) or {}).get("status") or ""
            if status.lower() in wanted:
                matching.append(item)
            else:
                not_matching.append(item)

        if not items:
            result = False
        elif mode == "all":
            result = not not_matching
        elif mode == "any":
            result = bool(matching)
        else:
            result = not matching

        self.log.info(
            "%s of %d entities in %s: %d match, %s.",
            mode, len(items), ", ".join(wanted), len(matching), result,
        )
        passed = items if input_data is None else input_data
        chosen = "on_True" if result else "on_False"
        follow_only(
            self, [chosen], _engine, _backend_directory, _main_flow_id
        )
        if result:
            return passed, None, matching, not_matching
        return None, passed, matching, not_matching
