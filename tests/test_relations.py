from mem.relations import RELATIONS, scope_for
from mem.nodes import node_key  # node_key lives in nodes.py; re-exported

def test_eighteen_relations_with_types():
    assert len(RELATIONS) == 18
    assert RELATIONS["at_time"][0] == "S" and RELATIONS["attendee"][0] == "M" and RELATIONS["progress"][0] == "C"
    assert "private" not in RELATIONS

def test_event_time_is_shared_when_node_is_shared():
    assert scope_for("at_time", is_shared_node=True, author_is_user=False) == "Sh"
    assert scope_for("at_time", is_shared_node=False, author_is_user=True) == "P"

def test_said_has_no_scope():
    assert scope_for("said", is_shared_node=True, author_is_user=False) == "none"

def test_standing_rule_is_personal():
    assert scope_for("standing_rule", is_shared_node=False, author_is_user=True) == "P"

def test_node_key_normalises_names():
    assert node_key("project", "Payments  Reconciliation  Service Migration") == "name:payments reconciliation service migration"

def test_node_key_handle_and_event_and_mention():
    assert node_key("person", "Kavya", handle="@Kavya") == "handle:@kavya"
    assert node_key("event", "x", handle=None) == "event:x"
    assert node_key("person", "Kavya") == "mention:kavya"
    assert node_key("event", "e42") == "event:e42"
