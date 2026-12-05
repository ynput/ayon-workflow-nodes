import re
from typing import Any, Optional, Tuple

from taskflow.engines.action_engine import engine

from ayon_workflow.plugin_system import (
    ConditionOutputAttribute,
    InputAttribute,
    WorkflowConditionTaskNode,
)

from ._branching import as_list, follow_only, split_values


OPERATORS = [
    "equals",
    "not equals",
    "greater than",
    "at least",
    "less than",
    "at most",
    "contains",
    "does not contain",
    "is one of",
    "is not one of",
    "is empty",
    "is not empty",
    "matches",
]


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip().lower()


def _ordered(value: Any, reference: Any) -> Tuple[Any, Any]:
    """ Numbers when both are numbers, else text (ISO dates sort as text).
    """
    left, right = _number(value), _number(reference)
    if left is not None and right is not None:
        return left, right
    return _text(value), _text(reference)


def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, set, dict)):
        return not value
    return False


def compare(value: Any, operator: str, reference: Any = None) -> bool:
    """ Compare a value to a reference with one of OPERATORS.
    """
    operator = (operator or "equals").strip().lower()
    if operator == "is empty":
        return _is_empty(value)
    if operator == "is not empty":
        return not _is_empty(value)
    if operator in ("equals", "not equals"):
        left, right = _number(value), _number(reference)
        if left is not None and right is not None:
            equal = left == right
        else:
            equal = _text(value) == _text(reference)
        return equal if operator == "equals" else not equal
    if operator in ("greater than", "at least", "less than", "at most"):
        if _is_empty(value) or _is_empty(reference):
            return False
        left, right = _ordered(value, reference)
        return {
            "greater than": left > right,
            "at least": left >= right,
            "less than": left < right,
            "at most": left <= right,
        }[operator]
    if operator in ("contains", "does not contain"):
        if isinstance(value, (list, tuple, set)):
            found = _text(reference) in [_text(item) for item in value]
        elif isinstance(value, dict):
            found = _text(reference) in [_text(key) for key in value]
        else:
            found = _text(reference) in _text(value)
        return found if operator == "contains" else not found
    if operator in ("is one of", "is not one of"):
        options = split_values(reference)
        values = as_list(value)
        found = any(_text(item) in options for item in values)
        return found if operator == "is one of" else not found
    if operator == "matches":
        return bool(re.search(str(reference or ""), str(value or "")))
    raise ValueError(
        f"Unknown operator {operator!r}, expected one of "
        f"{', '.join(OPERATORS)}."
    )


class Compare(WorkflowConditionTaskNode):
    """Branch on a comparison of a value, without writing code."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="input_data",
            description="The data passed on to the branch that runs.",
        ),
        InputAttribute(
            name="value",
            description="The value to compare, the input data when not set.",
        ),
        InputAttribute(
            name="operator",
            description=(
                "How to compare. Text compares without case, numbers as "
                "numbers and dates as ISO text. 'is one of' takes values "
                "separated by commas, 'matches' a regular expression."
            ),
            widget={"name": "choice", "options": OPERATORS},
        ),
        InputAttribute(
            name="reference",
            description="What to compare the value to.",
        ),
    ]
    outputs = [
        ConditionOutputAttribute(
            name="on_True",
            description="The input data when the comparison holds.",
        ),
        ConditionOutputAttribute(
            name="on_False",
            description="The input data when it does not.",
        ),
    ]

    def execute(
        self,
        input_data: Any,
        value: Any = None,
        operator: str = "equals",
        reference: Any = None,
        _engine: Optional[engine.ActionEngine] = None,
        _backend_directory: Optional[str] = None,
        _main_flow_id: Optional[str] = None,
    ) -> Tuple[Any, Any]:
        compared = input_data if value is None else value
        result = compare(compared, operator, reference)
        self.log.info(
            "%r %s %r: %s", compared, operator, reference, result
        )
        chosen = "on_True" if result else "on_False"
        follow_only(
            self, [chosen], _engine, _backend_directory, _main_flow_id
        )
        return (input_data, None) if result else (None, input_data)
