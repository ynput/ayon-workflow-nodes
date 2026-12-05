""" Nodes for AYON lists (entity lists, review sessions).
"""
import datetime
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import ayon_api
from taskflow.engines.action_engine import engine

from ayon_workflow.datatypes import Entity
from ayon_workflow.plugin_system import (
    ConditionOutputAttribute,
    InputAttribute,
    OutputAttribute,
    WorkflowConditionTaskNode,
    WorkflowTaskNode,
)

from ayon_workflow.plugins.workflow.conditions._branching import (
    as_list,
    follow_only,
    split_values,
)
from . import _entity_data, _once


# how long a run waits for the list another run creates
WAIT_FOR_LIST_SECONDS = 15
LIST_TYPES = ["generic", "review-session"]
ITEM_CHECKS = ["any list", "all items", "any item", "no item"]

_LISTS_QUERY = """
query EntityLists($projectName: String!, $after: String) {
  project(name: $projectName) {
    entityLists(first: 100, after: $after) {
      pageInfo { hasNextPage endCursor }
      edges { node {
        id label entityType entityListType owner createdBy active access
        items(first: 2000) { edges { entityId entityType } }
      } }
    }
  }
}
"""


@dataclass
class EntityList:
    """ An AYON list (an entity list or a review session).
    """
    project_name: str
    list_id: str
    label: str
    # the entity type of the items, not named entity_type: a list is not
    # a folder, task, product or version
    item_type: str
    list_type: str = "generic"
    owner: Optional[str] = None

    @property
    def id(self) -> str:
        return self.list_id


def _list_records(project_name: str) -> List[Dict[str, Any]]:
    """ The lists of a project with the ids and types of their items.
    """
    records, after = [], None
    while True:
        response = ayon_api.query_graphql(
            _LISTS_QUERY, {"projectName": project_name, "after": after}
        )
        data = (response.data or {}).get("data") or {}
        lists = ((data.get("project") or {}).get("entityLists")) or {}
        for edge in lists.get("edges") or []:
            node = edge["node"]
            node["items"] = [
                (item["entityType"], item["entityId"])
                for item in ((node.get("items") or {}).get("edges") or [])
            ]
            records.append(node)
        page = lists.get("pageInfo") or {}
        if not page.get("hasNextPage"):
            return records
        after = page.get("endCursor")


def _as_entity_list(project_name: str, record: Dict[str, Any]) -> EntityList:
    return EntityList(
        project_name=project_name,
        list_id=record["id"],
        label=record["label"],
        item_type=record["entityType"],
        list_type=record.get("entityListType") or "generic",
        owner=record.get("owner") or record.get("createdBy"),
    )


def list_entities(entity_list: EntityList) -> List[Entity]:
    """ The folders, tasks, products and versions of a list.
    """
    project_name = entity_list.project_name
    record = next(
        (r for r in _list_records(project_name)
         if r["id"] == entity_list.list_id),
        None,
    )
    if record is None:
        raise ValueError(f"List {entity_list.label} does not exist anymore.")
    return _items_to_entities(project_name, record["items"])


def _items_to_entities(
    project_name: str, items: List[Tuple[str, str]]
) -> List[Entity]:
    entities = []
    for entity_type, entity_id in items:
        try:
            entities.append(
                _entity_data.entity_item(project_name, entity_type, entity_id)
            )
        except ValueError:
            continue  # deleted since it was added
    return entities


class GetEntityLists(WorkflowConditionTaskNode):
    """Get the lists or review sessions an entity is in, optionally only
    those whose items all, any or none have some statuses."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="input_entity",
            description="The folder, task, product or version, or a list.",
        ),
        InputAttribute(
            name="list_types",
            description=(
                "Only these list types (generic, review-session...), any when "
                "empty."
            ),
        ),
        InputAttribute(
            name="check",
            description=(
                "Keep every list (any list), or only those where all items, "
                "any item or no item has one of the statuses."
            ),
            widget={"name": "choice", "options": ITEM_CHECKS},
        ),
        InputAttribute(
            name="statuses",
            description="The statuses of the check (not case sensitive).",
            widget={"name": "status"},
        ),
    ]
    outputs = [
        ConditionOutputAttribute(
            name="lists",
            description="The lists kept. Skipped when no list is kept.",
        ),
        ConditionOutputAttribute(
            name="no_list",
            description="The input entity when no list is kept.",
        ),
    ]

    def execute(
        self,
        input_entity: Any,
        list_types: Optional[List[str]] = None,
        check: str = "any list",
        statuses: Optional[List[str]] = None,
        _engine: Optional[engine.ActionEngine] = None,
        _backend_directory: Optional[str] = None,
        _main_flow_id: Optional[str] = None,
    ) -> Tuple[Optional[List[EntityList]], Any]:
        if check not in ITEM_CHECKS:
            raise ValueError(f"check must be one of {', '.join(ITEM_CHECKS)}.")
        wanted_statuses = split_values(statuses)
        if check != "any list" and not wanted_statuses:
            raise ValueError(f"'{check}' needs statuses to check.")
        wanted_types = split_values(list_types)

        entities = [e for e in as_list(input_entity) if e is not None]
        ids_by_project: Dict[str, set] = defaultdict(set)
        for entity in entities:
            ids_by_project[entity.project_name].add(entity.id)

        kept: List[EntityList] = []
        for project_name, entity_ids in ids_by_project.items():
            for record in _list_records(project_name):
                if wanted_types and (
                    (record.get("entityListType") or "").lower()
                    not in wanted_types
                ):
                    continue
                item_ids = {entity_id for _, entity_id in record["items"]}
                if not item_ids & entity_ids:
                    continue
                if check != "any list" and not self._check_items(
                    project_name, record, check, wanted_statuses
                ):
                    continue
                kept.append(_as_entity_list(project_name, record))

        self.log.info(
            "Kept %d list(s): %s",
            len(kept), ", ".join(item.label for item in kept),
        )
        if kept:
            follow_only(
                self, ["lists"], _engine, _backend_directory, _main_flow_id
            )
            return kept, None
        follow_only(
            self, ["no_list"], _engine, _backend_directory, _main_flow_id
        )
        return None, input_entity

    @staticmethod
    def _check_items(
        project_name: str,
        record: Dict[str, Any],
        check: str,
        statuses: List[str],
    ) -> bool:
        entities = _items_to_entities(project_name, record["items"])
        if not entities:
            return False
        records = _entity_data.fetch_records(entities)
        with_status = [
            (records.get(e.id) or {}).get("status", "").lower() in statuses
            for e in entities
        ]
        if check == "all items":
            return all(with_status)
        if check == "any item":
            return any(with_status)
        return not any(with_status)


class GetListItems(WorkflowTaskNode):
    """Get the folders, tasks, products or versions of lists."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="entity_lists",
            description="A list or review session, or several.",
        ),
    ]
    outputs = [
        OutputAttribute(
            name="entities",
            description="Their items, in list order, without duplicates.",
        ),
        OutputAttribute(
            name="count",
            description="How many items.",
        ),
    ]

    def execute(self, entity_lists: Any) -> Tuple[List[Entity], int]:
        seen, entities = set(), []
        for entity_list in as_list(entity_lists):
            for entity in list_entities(entity_list):
                if entity.id not in seen:
                    seen.add(entity.id)
                    entities.append(entity)
        return entities, len(entities)


def format_label(
    template: str, now: Optional[datetime.datetime] = None
) -> str:
    """ A list label with {date}, {time}, {week} and {weekday} filled.
    """
    now = now or datetime.datetime.now()
    return template.format(
        date=now.strftime("%Y-%m-%d"),
        time=now.strftime("%H:%M"),
        week=now.strftime("%G-W%V"),
        weekday=now.strftime("%A"),
    )


class AddToList(WorkflowTaskNode):
    """Add entities to a list or review session found by its label, created
    when it does not exist yet (one per project)."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="entities",
            description="The folders, tasks, products or versions to add.",
            allow_multi_connection=True,
        ),
        InputAttribute(
            name="label",
            description=(
                "The label of the list. {date}, {time}, {week} and {weekday} "
                "are replaced, for example 'Dailies {date}'."
            ),
        ),
        InputAttribute(
            name="list_type",
            description="The type of a new list.",
            widget={"name": "choice", "options": LIST_TYPES},
        ),
        InputAttribute(
            name="owner",
            description="The user who owns a new list, the runner when empty.",
            widget={"name": "users"},
        ),
    ]
    outputs = [
        OutputAttribute(
            name="entity_lists",
            description="The lists, one per project of the entities.",
        ),
        OutputAttribute(
            name="added",
            description="The entities added (not those already listed).",
        ),
    ]

    def execute(
        self,
        entities: Any,
        label: str = "List {date}",
        list_type: str = "generic",
        owner: Optional[str] = None,
        _engine: Optional[engine.ActionEngine] = None,
    ) -> Tuple[List[EntityList], List[Entity]]:
        items = [e for e in as_list(entities) if e is not None]
        if not label or not label.strip():
            raise ValueError("No list label.")
        list_label = format_label(label.strip())

        by_project: Dict[str, List[Entity]] = defaultdict(list)
        for item in items:
            by_project[item.project_name].append(item)

        result, added, created = [], [], []
        for project_name, project_items in by_project.items():
            entity_type = project_items[0].entity_type
            record = self._find_list(
                project_name, list_label, entity_type, list_type)
            if record is None:
                record = self._create_list(
                    project_name, list_label, entity_type, list_type, owner,
                    created,
                )

            listed = {entity_id for _, entity_id in record["items"]}
            for item in project_items:
                if item.entity_type != entity_type:
                    self.log.warning(
                        "%s is not a %s, not added to %s.",
                        item, entity_type, list_label,
                    )
                    continue
                if item.id in listed:
                    continue
                ayon_api.post(
                    f"projects/{project_name}/lists/{record['id']}/items",
                    entityId=item.id,
                ).raise_for_status()
                listed.add(item.id)
                added.append(item)
            result.append(_as_entity_list(project_name, record))

        self.inject_custom_backend_data(_engine, created_lists=created)
        self.log.info(
            "Added %d entities to %s.",
            len(added), ", ".join(item.label for item in result),
        )
        return result, added

    @staticmethod
    def _find_list(project_name: str, label: str, entity_type: str,
                   list_type: str) -> Optional[Dict[str, Any]]:
        return next(
            (r for r in _list_records(project_name)
             if r["label"] == label
             and r["entityType"] == entity_type
             and (r.get("entityListType") or "generic") == list_type),
            None,
        )

    def _create_list(self, project_name: str, label: str, entity_type: str,
                     list_type: str, owner: Optional[str],
                     created: List[List[str]]) -> Dict[str, Any]:
        """ Create the list, unless a run at the same time does: one run
        claims the creation, the others wait for the list.
        """
        claimed = _once.claim(
            "create list", f"{list_type}:{entity_type}:{label}",
            project_name, per="hour",
        )
        if not claimed:
            for _ in range(WAIT_FOR_LIST_SECONDS):
                record = self._find_list(
                    project_name, label, entity_type, list_type)
                if record is not None:
                    return record
                time.sleep(1)
            # claimed earlier this hour, but the list is gone: create it
        response = ayon_api.post(
            f"projects/{project_name}/lists",
            label=label,
            entityType=entity_type,
            entityListType=list_type,
            **({"owner": owner} if owner else {}),
        )
        response.raise_for_status()
        created.append([project_name, response.data["id"]])
        return {
            "id": response.data["id"],
            "label": label,
            "entityType": entity_type,
            "entityListType": list_type,
            "owner": owner,
            "items": [],
        }

    def revert_execute(
        self,
        entities: Any,
        label: str = "",
        list_type: str = "generic",
        owner: Optional[str] = None,
        _custom_data: Optional[Dict[str, Any]] = None,
        **kwargs,
    ):
        for project_name, list_id in (_custom_data or {}).get(
            "created_lists", []
        ):
            ayon_api.delete(f"projects/{project_name}/lists/{list_id}")
