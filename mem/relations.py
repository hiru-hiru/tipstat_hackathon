"""The 18 relations (D16): name -> (type, scope rule)."""

RELATIONS: dict[str, tuple[str, str]] = {
    "at_time": ("S", "P"),
    "at_place": ("S", "P"),
    "status": ("S", "P"),
    "attendee": ("M", "Sh"),
    "due": ("S", "Sh"),
    "owner": ("S", "Sh"),
    "request": ("M", "Sh"),
    "todo": ("M", "P"),
    "routine": ("S", "P"),
    "routine_exception": ("M", "P"),
    "preference": ("S", "P"),
    "standing_rule": ("M", "P"),
    "relationship": ("S", "P"),
    "progress": ("C", "P"),
    "detail": ("S", "P"),
    "trait": ("M", "P"),
    "suggestion": ("M", "Sh"),
    "said": ("M", "none"),
}

# Relations whose scope follows the node: Sh when the node is shared, else P.
_FOLLOWS_NODE = {"at_time", "at_place", "status"}


def scope_for(relation: str, is_shared_node: bool, author_is_user: bool) -> str:
    """Return 'P', 'Sh' or 'none'. For todo, a non-user author means it came from a request."""
    scope = RELATIONS[relation][1]
    if relation in _FOLLOWS_NODE:
        return "Sh" if is_shared_node else "P"
    if relation == "todo":
        return "P" if author_is_user else "Sh"
    return scope
