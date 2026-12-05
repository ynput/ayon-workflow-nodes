from typing import Any, Dict, List, Optional, Tuple, Union

from ayon_workflow.datatypes import Entity
from ayon_workflow.plugin_system import (
    InputAttribute,
    OutputAttribute,
    WorkflowTaskNode,
)

from . import _entity_data


def entity_info(entity: Entity, record: Dict[str, Any]) -> Dict[str, Any]:
    """ The readable data of an entity, the same keys for every type.
    """
    entity_type = record.get("entityType") or getattr(
        entity, "entity_type", None
    )
    if entity_type == "version":
        version = record.get("version")
        name = "hero" if version is not None and version < 0 else (
            f"v{version:03d}" if version is not None else ""
        )
    else:
        name = record.get("name") or ""
    return {
        "id": entity.id,
        "entity_type": entity_type,
        "project_name": entity.project_name,
        "name": name,
        "label": record.get("label") or name,
        "path": _entity_data.entity_path(entity, record),
        "status": record.get("status"),
        "folder_type": _entity_data.type_of(entity, record, "folder"),
        "task_type": _entity_data.type_of(entity, record, "task"),
        "product_type": _entity_data.type_of(entity, record, "product"),
        "type": _own_type(entity_type, entity, record),
        "product_name": record.get("productName") or (
            record.get("name") if entity_type == "product" else None
        ),
        "tags": record.get("tags") or [],
        "assignees": record.get("assignees") or [],
        "author": record.get("author"),
        "attrib": record.get("attrib") or {},
        # the dates of the attributes, as YYYY-MM-DD for texts
        "start_date": _day((record.get("attrib") or {}).get("startDate")),
        "end_date": _day((record.get("attrib") or {}).get("endDate")),
        "created_at": record.get("createdAt"),
        "updated_at": record.get("updatedAt"),
    }


def _day(value: Any) -> Optional[str]:
    return str(value)[:10] if value else None


def _own_type(entity_type: str, entity: Entity, record: Dict[str, Any]):
    kind = {"folder": "folder", "task": "task"}.get(entity_type, "product")
    return _entity_data.type_of(entity, record, kind)


def entities_info(entities: List[Entity]) -> List[Dict[str, Any]]:
    records = _entity_data.fetch_records(entities)
    return [
        entity_info(entity, records.get(entity.id) or {})
        for entity in entities
    ]


class GetEntityInfo(WorkflowTaskNode):
    """Get the name, path, status, types, tags, assignees and attributes of
    a folder, task, product or version."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="input_entity",
            description="The folder, task, product or version, or a list.",
        ),
    ]
    outputs = [
        OutputAttribute(
            name="info",
            description=(
                "id, entity_type, project_name, name, label, path, status, "
                "type, folder_type, task_type, product_type, product_name, "
                "tags, assignees, author, attrib, start_date and end_date "
                "(YYYY-MM-DD), created_at, updated_at. A list of "
                "them for a list."
            ),
        ),
        OutputAttribute(
            name="status",
            description="The status, a list of them for a list.",
        ),
        OutputAttribute(
            name="name",
            description="The name (v003 for a version), a list for a list.",
        ),
        OutputAttribute(
            name="type",
            description=(
                "The folder type of a folder, task type of a task, product "
                "type of a product or version. A list for a list."
            ),
        ),
    ]

    def execute(
        self,
        input_entity: Union[Entity, List[Entity]],
    ) -> Tuple[Any, Any, Any, Any]:
        many = isinstance(input_entity, (list, tuple))
        entities = list(input_entity) if many else [input_entity]
        infos = entities_info(entities)
        if many:
            return (
                infos,
                [info["status"] for info in infos],
                [info["name"] for info in infos],
                [info["type"] for info in infos],
            )
        info: Optional[Dict[str, Any]] = infos[0] if infos else None
        if info is None:
            return None, None, None, None
        return info, info["status"], info["name"], info["type"]
