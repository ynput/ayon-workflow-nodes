from typing import Any, Optional, Tuple

from taskflow.engines.action_engine import engine

from ayon_workflow.plugin_system import (
    ConditionOutputAttribute,
    InputAttribute,
    WorkflowConditionTaskNode,
)

from ._branching import as_list, follow_only, split_values


CASE_COUNT = 6


def case_matches(value: Any, case: Optional[str]) -> bool:
    """ A case matches when the value is one of its comma separated values,
    without case. A list value matches when one of its items does.
    """
    alternatives = split_values(case)
    if not alternatives:
        return False
    values = as_list(value) or [None]
    return any(
        str(item).strip().lower() in alternatives
        for item in values
        if item is not None
    )


def _case_inputs():
    return [
        InputAttribute(
            name=f"case_{index}",
            description=(
                f"Values that go to case {index}, separated by commas (not "
                "case sensitive). Unused when empty."
            ),
        )
        for index in range(1, CASE_COUNT + 1)
    ]


def _case_outputs():
    return [
        ConditionOutputAttribute(
            name=f"on_case_{index}",
            description=f"The input data when the value matches case {index}.",
        )
        for index in range(1, CASE_COUNT + 1)
    ]


class Switch(WorkflowConditionTaskNode):
    """Continue on the first case the value matches, or on the default
    branch."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="input_data",
            description="The data passed on to the branch that runs.",
        ),
        InputAttribute(
            name="value",
            description=(
                "The value to compare, for example a status or a task type. "
                "The input data when not set."
            ),
        ),
        *_case_inputs(),
    ]
    outputs = [
        *_case_outputs(),
        ConditionOutputAttribute(
            name="on_default",
            description="The input data when no case matches.",
        ),
    ]

    def execute(
        self,
        input_data: Any,
        value: Any = None,
        case_1: Optional[str] = None,
        case_2: Optional[str] = None,
        case_3: Optional[str] = None,
        case_4: Optional[str] = None,
        case_5: Optional[str] = None,
        case_6: Optional[str] = None,
        _engine: Optional[engine.ActionEngine] = None,
        _backend_directory: Optional[str] = None,
        _main_flow_id: Optional[str] = None,
    ) -> Tuple[Any, Any, Any, Any, Any, Any, Any]:
        compared = input_data if value is None else value
        cases = [case_1, case_2, case_3, case_4, case_5, case_6]
        chosen = "on_default"
        for index, case in enumerate(cases, start=1):
            if case_matches(compared, case):
                chosen = f"on_case_{index}"
                break

        self.log.info("%r goes to %s.", compared, chosen)
        follow_only(
            self, [chosen], _engine, _backend_directory, _main_flow_id
        )
        names = [output.name for output in self.outputs]
        return tuple(
            input_data if name == chosen else None for name in names
        )
