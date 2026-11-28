from mem import guard


def test_normalise_ignores_case_punctuation_and_zero_width():
    assert guard.normalise("Ac​me-Corp") == guard.normalise("acme corp")


def test_answer_guard_drops_only_the_offending_sentence():
    out, action = guard.clean_answer("Your offer is from Acme. Dinner is Saturday.", names=["Acme"], words_tier1=[])
    assert out == "Dinner is Saturday." and action == "sentence_dropped"


def test_answer_guard_returns_fixed_reply_when_nothing_is_left():
    out, action = guard.clean_answer("Acme.", names=["Acme"], words_tier1=[])
    assert out == "You asked me to forget that." and action == "fixed_reply"


def test_answer_guard_leaves_clean_text():
    assert guard.clean_answer("Dinner is Saturday.", ["Acme"], []) == ("Dinner is Saturday.", "none")


def test_write_guard_blocks_distinctive_word_in_email_body():
    assert guard.check_write({"body": "Re: the offer, thanks"}, (["Acme"], ["offer"])) is True


def test_write_guard_checks_nested_values():
    assert guard.check_write({"a": {"b": ["x", "Acme Corp rocks"]}}, (["Acme Corp"], [])) is True


def test_write_guard_allows_common_words():
    assert guard.check_write({"body": "Re: the job, thanks"}, (["Acme"], [])) is False


def test_redact_replaces_terms_case_insensitively():
    assert guard.redact("Acme made an OFFER", ["acme", "offer"]) == "[removed] made an [removed]"
