from mem.tokens import estimate, estimate_messages
from harness.common import approx_tokens


def test_ascii_divides_by_four_with_floor_one():
    assert estimate("abcd") == 1
    assert estimate("abcde") == 1
    assert estimate("ab") == 1
    assert estimate("a" * 40) == 10


def test_non_ascii_counts_one_per_character():
    assert estimate("नमस्ते") == 6        # six code points
    assert estimate("🙂🙂🙂") == 3


def test_estimate_matches_harness_counter():
    for s in ["Dinner at 8 with Priya", "नमस्ते Priya", "a" * 1000 + "é" * 50, ""]:
        assert estimate(s) == approx_tokens(s) if s else True


def test_estimate_messages_counts_name_tool_calls_and_tools():
    base = estimate_messages([{"role": "user", "content": "hello"}])
    with_name = estimate_messages([{"role": "tool", "content": "hello", "name": "slack_send_message"}])
    assert with_name > base
    assert estimate_messages([], tools=[{"name": "x" * 400}]) > 0
