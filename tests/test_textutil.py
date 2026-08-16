from atspoll.textutil import (
    normalize_title,
    phrase_to_regex,
    snippet_around,
    strip_html,
)


def test_strip_html_unescapes_then_strips():
    raw = "&lt;p&gt;Hello&lt;/p&gt;&lt;ul&gt;&lt;li&gt;World&lt;/li&gt;&lt;/ul&gt;"
    assert strip_html(raw) == "Hello\n\n- World"


def test_strip_html_drops_script_and_double_encoded_entities():
    raw = "&lt;p&gt;A&amp;nbsp;B&lt;/p&gt;&lt;script&gt;evil()&lt;/script&gt;"
    text = strip_html(raw)
    assert "evil" not in text
    assert text == "A B"


def test_strip_html_survives_malformed_markup():
    assert "text" in strip_html("<p>text<span")


def test_block_tags_become_line_breaks_so_phrases_do_not_fuse():
    # Without this, "...sponsorship</p><p>Benefits..." reads as one sentence and
    # the `[^.]{0,40}` sponsorship patterns match across unrelated clauses.
    text = strip_html("<p>we do not sponsor</p><p>Benefits are great</p>")
    assert "sponsorBenefits" not in text


def test_phrase_to_regex_is_boundary_aware():
    assert phrase_to_regex("engineer i").search("Software Engineer I, Backend")
    assert not phrase_to_regex("engineer i").search("Software Engineer II")
    # A trailing \b after a period would never fire, so "sr." must still match.
    assert phrase_to_regex("sr.").search("Sr. Software Engineer")
    assert not phrase_to_regex("lead").search("Leadership Development")


def test_phrase_to_regex_passes_raw_regex_through():
    pattern = phrase_to_regex(r"re:(?<!\w)iii(?!\w)")
    assert pattern.search("Software Engineer III")
    assert not pattern.search("Division of Labor")


def test_phrase_to_regex_tolerates_multiple_spaces():
    assert phrase_to_regex("new grad").search("New   Grad Rotation")


def test_normalize_title_strips_punctuation_but_keeps_periods():
    assert normalize_title("Sr. Engineer (Backend)") == "sr. engineer backend"


def test_snippet_around_returns_context_with_ellipses():
    text = "a" * 300 + " NEEDLE " + "b" * 300
    start = text.index("NEEDLE")
    out = snippet_around(text, start, start + 6, width=100)
    assert "NEEDLE" in out
    assert out.startswith("...") and out.endswith("...")
    assert len(out) < 200
