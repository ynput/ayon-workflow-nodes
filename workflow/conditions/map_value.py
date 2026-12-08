import re
from typing import Any, Dict, Optional, Tuple

from taskflow.engines.action_engine import engine

from ayon_workflow.plugin_system import (
    ConditionOutputAttribute,
    InputAttribute,
    WorkflowConditionTaskNode,
)

from ._branching import follow_only


_SEPARATOR = re.compile(r"\s*(?:->|=>|=|→)\s*")


def parse_mapping(text: Optional[str]) -> Dict[str, str]:
    """ {lower case value: result} from lines like `In progress = Doing`.
    Several values separated by commas share a result, `#` starts a comment.
    """
    mapping: Dict[str, str] = {}
    for number, line in enumerate((text or "").splitlines(), start=1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = _SEPARATOR.split(line, maxsplit=1)
        if len(parts) != 2 or not parts[1].strip():
            raise ValueError(
                f"Line {number} of the mapping is not 'value = result': "
                f"{line!r}."
            )
        keys, result = parts
        for key in keys.split(","):
            if key.strip():
                mapping[key.strip().lower()] = result.strip()
    return mapping


class MapValue(WorkflowConditionTaskNode):
    """Translate a value with a table, for example a task status to a folder
    status, and branch on whether the table has it."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="value",
            description="The value to translate.",
        ),
        InputAttribute(
            name="mapping",
            description=(
                "One 'value = result' per line, not case sensitive. Several "
                "values separated by commas share a result: "
                "'Approved, Omitted = Done'."
            ),
            widget={"name": "text"},
        ),
        InputAttribute(
            name="default",
            description="The result for the other values, none when empty.",
        ),
    ]
    outputs = [
        ConditionOutputAttribute(
            name="mapped",
            description=(
                "The result. Skipped when the table has no result for the "
                "value and there is no default."
            ),
        ),
        ConditionOutputAttribute(
            name="unmapped",
            description="The value when it has no result.",
        ),
    ]

    def execute(
        self,
        value: Any,
        mapping: str = "",
        default: Optional[str] = None,
        _engine: Optional[engine.ActionEngine] = None,
        _backend_directory: Optional[str] = None,
        _main_flow_id: Optional[str] = None,
    ) -> Tuple[Any, Any]:
        table = parse_mapping(mapping)
        key = "" if value is None else str(value).strip().lower()
        result = table.get(key)
        if result is None and default not in (None, ""):
            result = default

        if result is None:
            self.log.info("No result for %r.", value)
            follow_only(
                self, ["unmapped"], _engine, _backend_directory, _main_flow_id
            )
            return None, value

        self.log.info("%r maps to %r.", value, result)
        follow_only(
            self, ["mapped"], _engine, _backend_directory, _main_flow_id
        )
        return result, None
