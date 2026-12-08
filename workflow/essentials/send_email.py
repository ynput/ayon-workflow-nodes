from typing import Any, Dict, List, Optional

import ayon_api

from ayon_workflow.plugin_system import (
    InputAttribute,
    OutputAttribute,
    WorkflowTaskNode,
)
from ayon_workflow.version import __version__ as workflow_version

from ayon_workflow.plugins.workflow.conditions._branching import as_list
from .format_text import format_template


def _recipients(value: Any) -> List[str]:
    """ User names and email addresses from a list, a comma separated
    string, or users' dicts.
    """
    if isinstance(value, str):
        value = value.replace(";", ",").split(",")
    names = []
    for item in as_list(value):
        if isinstance(item, dict):
            item = item.get("name") or item.get("email")
        text = str(item or "").strip()
        if text and text not in names:
            names.append(text)
    return names


class SendEmail(WorkflowTaskNode):
    """Send an email through the AYON server, one per item of the data when
    it is a list of dicts."""

    version = "0.0.1"
    inputs = [
        InputAttribute(
            name="recipients",
            description=(
                "AYON user names or email addresses. When empty, the "
                "`recipients` of each data item, or its `assignees` (the "
                "info of a task)."
            ),
            widget={"name": "users", "emails": True},
        ),
        InputAttribute(
            name="subject",
            description="The subject, with {placeholders} from the data.",
        ),
        InputAttribute(
            name="body",
            description=(
                "The message, with {placeholders} from the data. Markdown "
                "lines stay as they are in the plain text email."
            ),
            widget={"name": "text"},
        ),
        InputAttribute(
            name="data",
            description=(
                "What fills the placeholders: an entity, a list of entities, "
                "a dict, or a list of dicts for one email each (with their "
                "own `recipients`)."
            ),
        ),
    ]
    outputs = [
        OutputAttribute(
            name="sent",
            description="The emails sent: recipients and subject.",
        ),
    ]

    def execute(
        self,
        subject: str,
        body: str,
        recipients: Optional[Any] = None,
        data: Any = None,
    ) -> List[Dict[str, Any]]:
        if not subject or not body:
            raise ValueError("Set a subject and a body.")
        items = data if (
            isinstance(data, list)
            and data
            and all(isinstance(item, dict) for item in data)
        ) else [data]

        sent = []
        for item in items:
            names = _recipients(recipients)
            if not names and isinstance(item, dict):
                names = _recipients(
                    item.get("recipients") or item.get("assignees")
                )
            if not names:
                self.log.warning("No recipients for %r, not sent.", subject)
                continue
            message = {
                "recipients": names,
                "subject": format_template(subject, item),
                "text": format_template(body, item),
            }
            response = ayon_api.post(
                f"addons/workflow/{workflow_version}/email", **message
            )
            detail = str((response.data or {}).get("detail") or "")
            if response.status_code == 400 and detail.startswith(
                "No email address"
            ):
                # users without an address: the other items still go
                self.log.warning("%s %r not sent.", detail, message["subject"])
                continue
            response.raise_for_status()
            self.log.info(
                "Sent %r to %s.", message["subject"], ", ".join(names)
            )
            sent.append({
                "recipients": (response.data or {}).get("recipients", names),
                "subject": message["subject"],
            })
        return sent
