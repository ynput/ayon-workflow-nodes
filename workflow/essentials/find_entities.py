import datetime
from typing import Any, Dict, List, Optional, Tuple

import ayon_api

from ayon_workflow.datatypes import Entity
from ayon_workflow.plugin_system import (
    InputAttribute,
    OutputAttribute,
    WorkflowTaskNode,
)

from . import _entity_data


ENTITY_TYPES = ["version", "task", "folder"]


def _lower(values: Optional[List[str]]) -> List[str]:
    if isinstance(values, str):
        values = values.split(",")
    return [str(v).strip().lower() for v in values or [] if str(v).strip()]


def _parse_time(value: Optional[str]) -> Optional[datetime.datetime]:
    if not value:
        return None
    text = str(value).replace("Z", "+00:00")
    try:
        parsed = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
    return parsed


def project_names(projects: Optional[List[str]]) -> List[str]:
    """ The given projects, or every active project when empty.
    """
    wanted = [p.strip() for p in projects or [] if p and p.strip()]
    if wanted:
        return wanted
    return [
        project["name"]
        for project in ayon_api.get_projects(active=True, fields={"name"})
    ]


class FindEntities(WorkflowTaskNode):
    """Find the versions, tasks or folders of projects by status, type, age
    or end date, for scheduled workflows."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="projects",
            description="Project names, every active project when empty.",
            widget={"name": "project"},
        ),
        InputAttribute(
            name="entity_type",
            description="What to find.",
            widget={"name": "choice", "options": ENTITY_TYPES},
        ),
        InputAttribute(
            name="statuses",
            description="Only with one of these statuses, any when empty.",
            widget={"name": "status"},
        ),
        InputAttribute(
            name="folder_types",
            description="Only under these folder types, any when empty.",
            widget={"name": "folder_type"},
        ),
        InputAttribute(
            name="task_types",
            description=(
                "Only these task types (for versions: the task they were "
                "published from), any when empty."
            ),
            widget={"name": "task_type"},
        ),
        InputAttribute(
            name="product_types",
            description="Versions only of these product types.",
            widget={"name": "product_type"},
        ),
        InputAttribute(
            name="created_within_hours",
            description="Only created in the last hours, any age when 0.",
        ),
        InputAttribute(
            name="unchanged_for_days",
            description=(
                "Only not updated for this many days (a status change is an "
                "update), any when 0."
            ),
        ),
        InputAttribute(
            name="ends_within_days",
            description=(
                "Tasks and folders whose end date is before today plus this "
                "many days: 0 for overdue, 3 for due in the next 3 days. "
                "Unused when empty."
            ),
        ),
        InputAttribute(
            name="ends_from_days",
            description=(
                "Tasks and folders whose end date is on or after today plus "
                "this many days: 0 leaves out the overdue ones. Unused when "
                "empty."
            ),
        ),
        InputAttribute(
            name="latest_only",
            description="Versions: only the latest version of each product.",
        ),
    ]
    outputs = [
        OutputAttribute(
            name="entities",
            description="The entities found, oldest first.",
        ),
        OutputAttribute(
            name="count",
            description="How many were found.",
        ),
    ]

    def execute(
        self,
        projects: Optional[List[str]] = None,
        entity_type: str = "version",
        statuses: Optional[List[str]] = None,
        folder_types: Optional[List[str]] = None,
        task_types: Optional[List[str]] = None,
        product_types: Optional[List[str]] = None,
        created_within_hours: int = 0,
        unchanged_for_days: int = 0,
        ends_within_days: Optional[int] = None,
        ends_from_days: Optional[int] = None,
        latest_only: bool = False,
    ) -> Tuple[List[Entity], int]:
        if entity_type not in ENTITY_TYPES:
            raise ValueError(
                f"entity_type must be one of {', '.join(ENTITY_TYPES)}."
            )
        now = datetime.datetime.now(datetime.timezone.utc)
        filters = {
            "statuses": _lower(statuses),
            "folder_types": _lower(folder_types),
            "task_types": _lower(task_types),
            "product_types": _lower(product_types),
            "created_after": (
                now - datetime.timedelta(hours=created_within_hours)
                if created_within_hours else None
            ),
            "updated_before": (
                now - datetime.timedelta(days=unchanged_for_days)
                if unchanged_for_days else None
            ),
            "ends_before": (
                (now + datetime.timedelta(days=ends_within_days)).date()
                if ends_within_days is not None else None
            ),
            "ends_from": (
                (now + datetime.timedelta(days=ends_from_days)).date()
                if ends_from_days is not None else None
            ),
        }

        found: List[Tuple[str, Entity]] = []
        for project_name in project_names(projects):
            for created_at, item in self._find(
                project_name, entity_type, filters, latest_only
            ):
                found.append((created_at or "", item))

        found.sort(key=lambda pair: pair[0])
        entities = [item for _, item in found]
        self.log.info("Found %d %ss.", len(entities), entity_type)
        return entities, len(entities)

    def _find(
        self,
        project_name: str,
        entity_type: str,
        filters: Dict[str, Any],
        latest_only: bool,
    ) -> List[Tuple[str, Entity]]:
        if entity_type == "version":
            records = list(ayon_api.get_versions(
                project_name,
                hero=False,
                latest=True if latest_only else None,
                fields=_entity_data.VERSION_FIELDS,
            ))
            for record in records:
                record["entityType"] = "version"
            _entity_data.add_version_context(project_name, records)
        elif entity_type == "task":
            records = list(ayon_api.get_tasks(
                project_name, fields=_entity_data.TASK_FIELDS
            ))
            folders = {
                f["id"]: f
                for f in ayon_api.get_folders(
                    project_name, fields={"id", "folderType"}
                )
            }
            for record in records:
                folder = folders.get(record["folderId"]) or {}
                record["folderType"] = folder.get("folderType")
        else:
            records = list(ayon_api.get_folders(
                project_name, fields=_entity_data.FOLDER_FIELDS
            ))

        kept = [r for r in records if self._matches(r, entity_type, filters)]
        if not kept:
            return []
        if entity_type == "version":
            items = _entity_data.version_items(project_name, kept)
        elif entity_type == "task":
            items = _entity_data.task_items(project_name, kept)
        else:
            items = _entity_data.folder_items(project_name, kept)
        created = {r["id"]: r.get("createdAt") for r in kept}
        return [(created.get(item.id), item) for item in items]

    @staticmethod
    def _matches(
        record: Dict[str, Any], entity_type: str, filters: Dict[str, Any]
    ) -> bool:
        if filters["statuses"] and (
            (record.get("status") or "").lower() not in filters["statuses"]
        ):
            return False
        for key, field in (
            ("folder_types", "folderType"),
            ("task_types", "taskType"),
            ("product_types", "productType"),
        ):
            wanted = filters[key]
            if not wanted:
                continue
            if key == "product_types" and entity_type != "version":
                return False
            if key == "task_types" and entity_type == "folder":
                return False
            if (record.get(field) or "").lower() not in wanted:
                return False

        created = _parse_time(record.get("createdAt"))
        if filters["created_after"] and (
            created is None or created < filters["created_after"]
        ):
            return False
        updated = _parse_time(record.get("updatedAt"))
        if filters["updated_before"] and (
            updated is None or updated > filters["updated_before"]
        ):
            return False
        if filters["ends_before"] is not None or (
            filters.get("ends_from") is not None
        ):
            end = _parse_time((record.get("attrib") or {}).get("endDate"))
            if end is None:
                return False
            if filters["ends_before"] is not None and (
                end.date() >= filters["ends_before"]
            ):
                return False
            if filters.get("ends_from") is not None and (
                end.date() < filters["ends_from"]
            ):
                return False
        return True
