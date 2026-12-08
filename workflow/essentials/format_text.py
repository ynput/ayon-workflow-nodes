import datetime
import string
from typing import Any, Dict, List

from ayon_workflow.plugin_system import (
    InputAttribute,
    OutputAttribute,
    WorkflowTaskNode,
)

from ayon_workflow.plugins.workflow.conditions._branching import as_list
from .entity_info import entities_info
from .lists import EntityList


class _Missing(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _item_line(info: Dict[str, Any]) -> str:
    status = f" ({info['status']})" if info.get("status") else ""
    return f"- {info.get('path') or info.get('name')}{status}"


def text_values(data: Any) -> Dict[str, Any]:
    """ The placeholders of a template for some data: the keys of a dict,
    the info of an entity, and for a list of entities `count`, `items` (one
    line each) and `statuses` (a count per status).
    """
    now = datetime.datetime.now()
    values: Dict[str, Any] = {
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H:%M"),
        "week": now.strftime("%G-W%V"),
        "weekday": now.strftime("%A"),
    }
    if isinstance(data, dict):
        values.update(data)
        return values
    if isinstance(data, EntityList):
        values.update(
            label=data.label, list_type=data.list_type, owner=data.owner,
            project_name=data.project_name,
        )
        return values

    items = [item for item in as_list(data) if item is not None]
    entities = [i for i in items if hasattr(i, "entity_type")]
    infos = entities_info(entities) if entities else []
    if not isinstance(data, (list, tuple, set)) and infos:
        values.update(infos[0])
    counts: Dict[str, int] = {}
    for info in infos:
        status = info.get("status") or "No status"
        counts[status] = counts.get(status, 0) + 1
    values.update(
        count=len(items),
        items="\n".join(_item_line(info) for info in infos),
        statuses=", ".join(f"{n} {s}" for s, n in sorted(counts.items())),
        projects=", ".join(sorted({i["project_name"] for i in infos})),
    )
    return values


def format_template(template: str, data: Any) -> str:
    """ Fill {placeholders}, unknown ones stay as they are.
    """
    formatter = string.Formatter()
    return formatter.vformat(template, (), _Missing(text_values(data)))


class FormatText(WorkflowTaskNode):
    """Write a text from a template with {placeholders} filled from an
    entity, a list of entities or a dict."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="data",
            description=(
                "An entity ({name}, {path}, {status}, {folder_type}, "
                "{task_type}, {assignees}, {attrib[frameEnd]}...), a list of "
                "entities ({count}, {items}, {statuses}, {projects}) or a "
                "dict (its keys). {date}, {time}, {week} and {weekday} "
                "always work."
            ),
        ),
        InputAttribute(
            name="template",
            description="The text, with {placeholders}.",
            widget={"name": "text"},
        ),
    ]
    outputs = [
        OutputAttribute(
            name="text",
            description="The text.",
        ),
    ]

    def execute(self, data: Any, template: str) -> str:
        if not template:
            raise ValueError("No template.")
        return format_template(template, data)


__all__: List[str] = ["FormatText", "format_template", "text_values"]
