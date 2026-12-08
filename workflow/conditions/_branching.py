""" Helpers shared by the condition nodes.
"""
from typing import Any, Iterable, List, Optional


def follow_only(
    node: Any,
    kept: Iterable[str],
    _engine: Any = None,
    _backend_directory: Optional[str] = None,
    _main_flow_id: Optional[str] = None,
):
    """ Skip every conditional output of the node except the kept ones.
    """
    kept = set(kept)
    for output in node.outputs:
        if output.name in kept or not _is_conditional(output):
            continue
        node.skip_output(
            output_name=output.name,
            _engine=_engine,
            _backend_directory=_backend_directory,
            _main_flow_id=_main_flow_id,
        )


def _is_conditional(output: Any) -> bool:
    from ayon_workflow.plugin_system import ConditionOutputAttribute

    return isinstance(output, ConditionOutputAttribute)


def as_list(value: Any) -> List[Any]:
    """ A list from one value, a list, a tuple or a set, [] for None.
    """
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]


def split_values(value: Any) -> List[str]:
    """ Lower case strings from a list or a comma separated string.
    """
    if value is None:
        return []
    if isinstance(value, str):
        items = value.split(",")
    else:
        items = as_list(value)
    return [str(item).strip().lower() for item in items if str(item).strip()]


def same_shape(original: Any, items: List[Any]) -> Any:
    """ The items as a list when the original was one, else the single item
    (or None).
    """
    if isinstance(original, (list, tuple, set)):
        return items
    return items[0] if items else None
