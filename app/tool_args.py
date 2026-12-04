"""Clean-up of tool arguments, shared by the tool modules."""

import re

NULL_STRINGS = {"", "null", "none", "undefined", "nan", "n/a"}


class ToolError(Exception):
    """A request a tool cannot serve; the message goes back to the model."""


def clean(value):
    """Small models often send "null" or "" for optional arguments."""
    if isinstance(value, str) and value.strip().lower() in NULL_STRINGS:
        return None
    return value


def clean_ids(value) -> list[str] | None:
    value = clean(value)
    if value is None:
        return None
    if isinstance(value, str):  # "5401, 5402", "['5401', '5402']", '["5401"]' ...
        value = re.findall(r"[^\s\[\]'\",;]+", value)
    ids = [str(v).strip().strip("[]'\" ") for v in value if clean(v) is not None]
    ids = [i for i in ids if i and i.lower() not in ("all", "*", "every", "any")]  # "all" = omit the list
    return ids or None
