""" Server data of many workflow entities at once (statuses, types, names).
"""
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional

import ayon_api

from ayon_workflow.datatypes import (
    Entity,
    FolderItem,
    ProductItem,
    TaskItem,
    VersionItem,
)

from . import _utils


FOLDER_FIELDS = {
    "id", "name", "label", "path", "status", "folderType", "tags",
    "attrib", "createdAt", "updatedAt", "parentId",
}
TASK_FIELDS = {
    "id", "name", "label", "status", "taskType", "tags", "assignees",
    "attrib", "createdAt", "updatedAt", "folderId",
}
PRODUCT_FIELDS = {
    "id", "name", "productType", "status", "tags", "folderId", "attrib",
    "createdAt", "updatedAt",
}
VERSION_FIELDS = {
    "id", "version", "status", "tags", "taskId", "productId", "author",
    "attrib", "createdAt", "updatedAt", "thumbnailId",
}


def _fetch(project_name: str, entity_type: str, ids: List[str]) -> List[dict]:
    if entity_type == "folder":
        return list(ayon_api.get_folders(
            project_name, folder_ids=ids, fields=FOLDER_FIELDS))
    if entity_type == "task":
        return list(ayon_api.get_tasks(
            project_name, task_ids=ids, fields=TASK_FIELDS))
    if entity_type == "product":
        return list(ayon_api.get_products(
            project_name, product_ids=ids, fields=PRODUCT_FIELDS))
    if entity_type == "version":
        return list(ayon_api.get_versions(
            project_name, version_ids=ids, hero=True, fields=VERSION_FIELDS))
    raise ValueError(
        f"Expected a folder, task, product or version, got {entity_type!r}."
    )


def fetch_records(entities: Iterable[Entity]) -> Dict[str, dict]:
    """ {entity id: server record} with the fields above, and for versions
    and products, the product type and the folder and task types under the
    keys `productType`, `folderType` and `taskType`.
    """
    ids_by_key: Dict[tuple, List[str]] = defaultdict(list)
    for entity in entities:
        entity_type = getattr(entity, "entity_type", None)
        ids_by_key[(entity.project_name, entity_type)].append(entity.id)

    records: Dict[str, dict] = {}
    for (project_name, entity_type), ids in ids_by_key.items():
        for record in _fetch(project_name, entity_type, ids):
            record["entityType"] = entity_type
            record["projectName"] = project_name
            records[record["id"]] = record

        if entity_type == "version":
            add_version_context(project_name, [
                records[i] for i in ids if i in records
            ])
        elif entity_type == "product":
            _add_folder_types(project_name, [
                records[i] for i in ids if i in records
            ])
    return records


def add_version_context(project_name: str, versions: List[dict]):
    product_ids = {v["productId"] for v in versions}
    products = {
        p["id"]: p
        for p in ayon_api.get_products(
            project_name, product_ids=product_ids,
            fields={"id", "name", "productType", "folderId"},
        )
    } if product_ids else {}
    task_ids = {v["taskId"] for v in versions if v.get("taskId")}
    tasks = {
        t["id"]: t
        for t in ayon_api.get_tasks(
            project_name, task_ids=task_ids,
            fields={"id", "name", "taskType", "assignees"},
        )
    } if task_ids else {}
    folder_ids = {p["folderId"] for p in products.values()}
    folders = {
        f["id"]: f
        for f in ayon_api.get_folders(
            project_name, folder_ids=folder_ids,
            fields={"id", "name", "path", "folderType"},
        )
    } if folder_ids else {}

    for version in versions:
        product = products.get(version["productId"]) or {}
        folder = folders.get(product.get("folderId")) or {}
        task = tasks.get(version.get("taskId")) or {}
        version["productType"] = product.get("productType")
        version["productName"] = product.get("name")
        version["folderId"] = product.get("folderId")
        version["folderType"] = folder.get("folderType")
        version["folderPath"] = folder.get("path")
        version["taskType"] = task.get("taskType")
        version["taskName"] = task.get("name")
        version["assignees"] = task.get("assignees") or []


def _add_folder_types(project_name: str, products: List[dict]):
    folder_ids = {p["folderId"] for p in products}
    folders = {
        f["id"]: f
        for f in ayon_api.get_folders(
            project_name, folder_ids=folder_ids,
            fields={"id", "path", "folderType"},
        )
    } if folder_ids else {}
    for product in products:
        folder = folders.get(product["folderId"]) or {}
        product["folderType"] = folder.get("folderType")
        product["folderPath"] = folder.get("path")


def type_of(entity: Entity, record: dict, kind: str) -> Optional[str]:
    """ The folder, task or product type of an entity, None when it has no
    such type.
    """
    if kind == "folder":
        if isinstance(entity, (FolderItem, TaskItem)):
            return entity.folder_type
        return record.get("folderType")
    if kind == "task":
        if isinstance(entity, TaskItem):
            return entity.task_type
        if isinstance(entity, VersionItem):
            return record.get("taskType")
        return None
    if kind == "product":
        if isinstance(entity, (ProductItem, VersionItem)):
            return record.get("productType")
        return None
    raise ValueError(kind)


def entity_path(entity: Entity, record: dict) -> str:
    """ A readable path: folder path, folder/task, folder/product/v003.
    """
    if isinstance(entity, TaskItem):
        return f"{_folder_path(entity)}/{entity.task_name}"
    if isinstance(entity, FolderItem):
        return _folder_path(entity)
    if isinstance(entity, VersionItem):
        version = record.get("version", entity.version)
        label = "hero" if version is not None and version < 0 else (
            f"v{version:03d}" if version is not None else "v?"
        )
        return "/".join(filter(None, [
            (record.get("folderPath") or "").strip("/"),
            record.get("productName"),
            label,
        ]))
    if isinstance(entity, ProductItem):
        return "/".join(filter(None, [
            (record.get("folderPath") or "").strip("/"),
            record.get("name"),
        ]))
    return str(getattr(entity, "id", entity))


def _folder_path(folder: FolderItem) -> str:
    names = []
    current: Any = folder
    while current is not None:
        names.append(current.folder_name)
        current = current.parent
    return "/".join(reversed(names))


def version_items(project_name: str, versions: List[dict]) -> List[Entity]:
    """ Version items from version records, building each folder once.
    """
    product_ids = {v["productId"] for v in versions}
    products = {
        p["id"]: p
        for p in ayon_api.get_products(
            project_name, product_ids=product_ids, fields={"id", "folderId"}
        )
    } if product_ids else {}
    folders: Dict[str, FolderItem] = {}

    def folder_item(folder_id: str) -> FolderItem:
        if folder_id not in folders:
            folders[folder_id] = _utils.get_folder_item(
                project_name, folder_id=folder_id
            )
        return folders[folder_id]

    items = []
    for version in versions:
        product = products.get(version["productId"])
        if not product:
            continue
        items.append(VersionItem(
            version_id=version["id"],
            product=ProductItem(
                product_id=version["productId"],
                folder=folder_item(product["folderId"]),
            ),
            version=version.get("version"),
        ))
    return items


def task_items(project_name: str, tasks: List[dict]) -> List[Entity]:
    folders: Dict[str, FolderItem] = {}
    items = []
    for task in tasks:
        folder_id = task["folderId"]
        if folder_id not in folders:
            folders[folder_id] = _utils.get_folder_item(
                project_name, folder_id=folder_id
            )
        folder = folders[folder_id]
        items.append(TaskItem(
            project_name=project_name,
            folder_type=folder.folder_type,
            folder_name=folder.folder_name,
            folder_id=folder.folder_id,
            _parent=folder.parent,
            task_id=task["id"],
            task_name=task["name"],
            task_type=task["taskType"],
        ))
    return items


def folder_items(project_name: str, folders: List[dict]) -> List[Entity]:
    return [
        _utils.get_folder_item(project_name, folder_id=folder["id"])
        for folder in folders
    ]


def entity_item(project_name: str, entity_type: str, entity_id: str) -> Entity:
    return _utils.get_entity_item(project_name, entity_type, entity_id)
