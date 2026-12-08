import datetime
import os
import re
import tempfile
from collections import defaultdict
from typing import Any, Dict, List, Optional

import ayon_api
from taskflow.engines.action_engine import engine

from ayon_workflow.datatypes import Entity
from ayon_workflow.plugin_system import (
    InputAttribute,
    OutputAttribute,
    WorkflowTaskNode,
)

from ayon_workflow.plugins.workflow.conditions._branching import as_list
from . import _pdf
from .entity_info import entities_info
from .format_text import format_template
from .lists import EntityList, list_entities


MARGIN = 40.0
THUMB_W, THUMB_H = 112.0, 63.0
ROW_GAP = 10.0
_MARKDOWN = re.compile(r"[*_`#>]|\[([^\]]*)\]\([^)]*\)")


def _plain(text: str) -> str:
    """ Comment text without Markdown marks, links as their text. """
    return _MARKDOWN.sub(lambda m: m.group(1) or "", text or "").strip()


def _thumbnail(project_name: str, version_id: str) -> Optional[bytes]:
    try:
        content = ayon_api.get_version_thumbnail(project_name, version_id)
    except Exception:
        return None
    if content is None or not getattr(content, "is_valid", True):
        return None
    data = getattr(content, "content", None)
    return data if data and _pdf.jpeg_size(data) else None


def _comments(project_name: str, entity_ids: List[str], per_entity: int
              ) -> Dict[str, List[Dict[str, Any]]]:
    """ {entity id: latest comments first} """
    result: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    if not entity_ids or per_entity <= 0:
        return result
    activities = ayon_api.get_activities(
        project_name,
        entity_ids=entity_ids,
        activity_types={"comment"},
        fields={"activityId", "body", "createdAt", "author.name",
                "entityId"},
    )
    for activity in activities:
        result[activity.get("entityId")].append(activity)
    for entity_id, items in result.items():
        items.sort(key=lambda a: a.get("createdAt") or "", reverse=True)
        del items[per_entity:]
    return result


def _recipients(source: Any) -> List[str]:
    if not isinstance(source, EntityList):
        return []
    names = [source.owner] if source.owner else []
    record = ayon_api.get(
        f"projects/{source.project_name}/lists/{source.list_id}"
    ).data or {}
    for key in (record.get("access") or {}):
        # plain user names, not guests or teams ("guest:...", "team:...")
        if ":" not in key and "@" not in key and key not in names:
            names.append(key)
    return names


class CreateReviewReport(WorkflowTaskNode):
    """Write a PDF report of review sessions, lists or versions: thumbnail,
    status, author and latest comments of each item."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="source",
            description=(
                "Review sessions or lists (one report each), or versions "
                "and other entities (one report)."
            ),
            allow_multi_connection=True,
        ),
        InputAttribute(
            name="title",
            description=(
                "The title, {label} is the list label and {date} today, for "
                "example 'Review {label}'."
            ),
        ),
        InputAttribute(
            name="comments_per_item",
            description="How many of the latest comments to show, 0 for none.",
        ),
        InputAttribute(
            name="thumbnails",
            description="Show the thumbnails (JPEG ones).",
        ),
        InputAttribute(
            name="output_dir",
            description="Where to write the PDF files, a temporary folder "
                        "when empty.",
            widget={"name": "filepath"},
        ),
    ]
    outputs = [
        OutputAttribute(
            name="reports",
            description=(
                "One dict per report: label, title, project_name, path (the "
                "PDF), count, statuses, items (one line each), recipients "
                "(the owner and the users of a list), list_id."
            ),
        ),
    ]

    def execute(
        self,
        source: Any,
        title: str = "Review {label}",
        comments_per_item: int = 2,
        thumbnails: bool = True,
        output_dir: Optional[str] = None,
        _engine: Optional[engine.ActionEngine] = None,
    ) -> List[Dict[str, Any]]:
        sources = [s for s in as_list(source) if s is not None]
        groups: List[tuple] = []
        loose = [s for s in sources if not isinstance(s, EntityList)]
        for item in sources:
            if isinstance(item, EntityList):
                groups.append((item, list_entities(item)))
        if loose:
            groups.append((None, loose))

        directory = output_dir or tempfile.mkdtemp(prefix="ayon_report_")
        os.makedirs(directory, exist_ok=True)
        reports, written = [], []
        today = datetime.date.today().isoformat()
        for entity_list, entities in groups:
            label = entity_list.label if entity_list else "selection"
            report_title = format_template(
                title or "{label}", {"label": label, "date": today}
            )
            infos = entities_info(entities)
            path = os.path.join(
                directory, re.sub(r"[^\w.-]+", "_", report_title) + ".pdf"
            )
            self._write(path, report_title, entity_list, entities, infos,
                        comments_per_item, thumbnails)
            written.append(path)
            counts: Dict[str, int] = defaultdict(int)
            for info in infos:
                counts[info.get("status") or "No status"] += 1
            reports.append({
                "label": label,
                "title": report_title,
                "project_name": (
                    entity_list.project_name if entity_list
                    else (entities[0].project_name if entities else None)
                ),
                "path": path,
                "count": len(entities),
                "statuses": ", ".join(
                    f"{n} {s}" for s, n in sorted(counts.items())),
                "items": "\n".join(
                    f"- {i['path']} ({i.get('status') or 'no status'})"
                    for i in infos),
                "recipients": _recipients(entity_list),
                "list_id": entity_list.list_id if entity_list else None,
            })
            self.log.info("Wrote %s (%d items).", path, len(entities))

        self.inject_custom_backend_data(_engine, written=written)
        return reports

    def revert_execute(self, source: Any = None,
                       _custom_data: Optional[Dict[str, Any]] = None,
                       **kwargs):
        for path in (_custom_data or {}).get("written", []):
            if os.path.isfile(path):
                os.remove(path)

    def _write(self, path: str, title: str,
               entity_list: Optional[EntityList], entities: List[Entity],
               infos: List[Dict[str, Any]], comments_per_item: int,
               thumbnails: bool):
        doc = _pdf.PdfDocument(title)
        width = _pdf.PAGE_WIDTH - 2 * MARGIN
        y = MARGIN
        doc.text(MARGIN, y, title, size=18, bold=True)
        y += 26
        subtitle = [datetime.datetime.now().strftime("%Y-%m-%d %H:%M")]
        if entity_list:
            subtitle.insert(0, entity_list.project_name)
            if entity_list.owner:
                subtitle.append(f"owner {entity_list.owner}")
        subtitle.append(f"{len(entities)} items")
        doc.text(MARGIN, y, "  |  ".join(subtitle), size=9,
                 color=(0.4, 0.4, 0.4))
        y += 18

        counts: Dict[str, int] = defaultdict(int)
        for info in infos:
            counts[info.get("status") or "No status"] += 1
        summary = ",  ".join(f"{s}: {n}" for s, n in sorted(counts.items()))
        for line in _pdf.wrap(summary, width, 10, bold=True):
            doc.text(MARGIN, y, line, size=10, bold=True)
            y += 14
        y += 6
        doc.line(MARGIN, y, MARGIN + width, y)
        y += ROW_GAP

        comments: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        by_project: Dict[str, List[str]] = defaultdict(list)
        for entity in entities:
            by_project[entity.project_name].append(entity.id)
        for project_name, ids in by_project.items():
            comments.update(_comments(project_name, ids, comments_per_item))

        text_x = MARGIN + (THUMB_W + 12 if thumbnails else 0)
        text_w = MARGIN + width - text_x
        for entity, info in zip(entities, infos):
            lines = []
            for activity in comments.get(entity.id, []):
                author = (activity.get("author") or {}).get("name") or ""
                text = _plain(activity.get("body") or "")
                lines.extend(_pdf.wrap(
                    f"{author}: {text}", text_w, 8.5, max_lines=3))
            row_h = max(THUMB_H if thumbnails else 0,
                        34 + 11 * len(lines)) + ROW_GAP
            if y + row_h > _pdf.PAGE_HEIGHT - MARGIN:
                doc.new_page()
                y = MARGIN

            if thumbnails:
                data = None
                if info["entity_type"] == "version":
                    data = _thumbnail(entity.project_name, entity.id)
                if not (data and doc.image(MARGIN, y, THUMB_W, THUMB_H, data)):
                    doc.rect(MARGIN, y, THUMB_W, THUMB_H)
                    doc.text(MARGIN + 30, y + THUMB_H / 2 - 4,
                             "no preview", size=8, color=(0.5, 0.5, 0.5))

            name = _pdf.wrap(info["path"], text_w, 10.5, True, 1)[0]
            doc.text(text_x, y, name, size=10.5, bold=True)
            meta = [info.get("status") or "no status"]
            if info.get("author"):
                meta.append(f"by {info['author']}")
            if info.get("task_type"):
                meta.append(info["task_type"])
            doc.text(text_x, y + 15, "  |  ".join(meta), size=9,
                     color=(0.3, 0.3, 0.3))
            line_y = y + 32
            for line in lines:
                doc.text(text_x, line_y, line, size=8.5,
                         color=(0.15, 0.15, 0.15))
                line_y += 11
            y += row_h
            doc.line(MARGIN, y - ROW_GAP / 2, MARGIN + width, y - ROW_GAP / 2,
                     gray=0.9)

        doc.save(path)


class ShareFile(WorkflowTaskNode):
    """Attach files (reports) to a comment on an entity, so that they are
    kept in AYON and can be linked to from emails."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="files",
            description=(
                "File paths, or the reports of CreateReviewReport (their "
                "`path`)."
            ),
        ),
        InputAttribute(
            name="attach_to",
            description=(
                "The folder, task, product or version to comment on. AYON "
                "keeps only the files of comments."
            ),
        ),
        InputAttribute(
            name="comment",
            description=(
                "The comment, {title}, {label}, {statuses}... from a report."
            ),
            widget={"name": "text"},
        ),
    ]
    outputs = [
        OutputAttribute(
            name="shared",
            description=(
                "The reports (or dicts with `path`) with `url`, the link to "
                "the file, and `file_id` added."
            ),
        ),
    ]

    def execute(
        self,
        files: Any,
        attach_to: Entity,
        comment: str = "{title}",
        _engine: Optional[engine.ActionEngine] = None,
    ) -> List[Dict[str, Any]]:
        entity_type = getattr(attach_to, "entity_type", None)
        if entity_type not in ("folder", "task", "product", "version"):
            raise ValueError(f"Cannot comment on {attach_to}.")
        project_name = attach_to.project_name
        con = ayon_api.get_server_api_connection()
        base_url = con.get_base_url().rstrip("/")

        shared, activity_ids = [], []
        for item in as_list(files):
            report = dict(item) if isinstance(item, dict) else {"path": item}
            path = report.get("path")
            if not path or not os.path.isfile(path):
                raise ValueError(f"No file to share at {path!r}.")
            report.setdefault("title", os.path.basename(path))
            response = con.upload_project_file(
                project_name, path,
                content_type=(
                    "application/pdf" if path.lower().endswith(".pdf")
                    else None
                ),
            )
            response.raise_for_status()
            file_id = response.json()["id"]
            activity_id = ayon_api.create_activity(
                project_name, attach_to.id, entity_type, "comment",
                body=format_template(comment or "{title}", report),
                file_ids=[file_id],
            )
            activity_ids.append([project_name, activity_id])
            report["file_id"] = file_id
            report["url"] = f"{base_url}/api/projects/{project_name}/files/" \
                            f"{file_id}"
            shared.append(report)
            self.log.info("Shared %s: %s", path, report["url"])

        self.inject_custom_backend_data(_engine, activities=activity_ids)
        return shared

    def revert_execute(self, files: Any = None, attach_to: Any = None,
                       _custom_data: Optional[Dict[str, Any]] = None,
                       **kwargs):
        for project_name, activity_id in (_custom_data or {}).get(
            "activities", []
        ):
            ayon_api.delete_activity(project_name, activity_id)
