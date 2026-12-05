from typing import Any, Dict, Optional, Tuple

from taskflow.engines.action_engine import engine

from ayon_workflow.plugin_system import (
    ConditionOutputAttribute,
    InputAttribute,
    WorkflowConditionTaskNode,
)

from ayon_workflow.plugins.workflow.essentials import _once
from ._branching import as_list, follow_only, same_shape


class RunOnce(WorkflowConditionTaskNode):
    """Let each entity or list through once (ever, per day or per hour), even
    when several events run the workflow at the same time. A failed run
    gives its items back."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="items",
            description="Entities or lists, one or several.",
        ),
        InputAttribute(
            name="key",
            description=(
                "What happens once, for example 'review report'. Workflows "
                "with the same key share their claims."
            ),
        ),
        InputAttribute(
            name="per",
            description="Once ever, once a day or once an hour (UTC).",
            widget={"name": "choice", "options": _once.PERIODS},
        ),
    ]
    outputs = [
        ConditionOutputAttribute(
            name="first",
            description=(
                "The items let through this time, the same shape as the "
                "input. Skipped when there are none."
            ),
        ),
        ConditionOutputAttribute(
            name="again",
            description="The items already let through. Skipped when none.",
        ),
    ]

    def execute(
        self,
        items: Any,
        key: str,
        per: str = "day",
        _engine: Optional[engine.ActionEngine] = None,
        _backend_directory: Optional[str] = None,
        _main_flow_id: Optional[str] = None,
    ) -> Tuple[Any, Any]:
        if not key or not key.strip():
            raise ValueError("No key: what happens once?")
        first, again, claims = [], [], []
        for item in as_list(items):
            if item is None:
                continue
            item_id = getattr(item, "id", None) or str(item)
            project_name = getattr(item, "project_name", None)
            claim_id = _once.claim(key.strip(), item_id, project_name, per)
            if claim_id:
                first.append(item)
                claims.append(claim_id)
            else:
                again.append(item)
        # given back when the run fails, so that a retry can run it
        self.inject_custom_backend_data(_engine, claims=claims)

        self.log.info(
            "%s: %d first, %d again.", key, len(first), len(again)
        )
        follow = [name for name, group in (("first", first),
                                           ("again", again)) if group]
        follow_only(self, follow, _engine, _backend_directory, _main_flow_id)
        return same_shape(items, first), same_shape(items, again)

    def revert_execute(
        self,
        items: Any = None,
        key: str = "",
        per: str = "day",
        _custom_data: Optional[Dict[str, Any]] = None,
        **kwargs,
    ):
        for claim_id in (_custom_data or {}).get("claims", []):
            _once.release(claim_id)
