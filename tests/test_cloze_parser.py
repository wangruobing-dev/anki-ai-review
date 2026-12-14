from ai_review.core.cloze_parser import extract_cloze_targets, has_media, plain_text, rendered_html


def test_front_marker_checks_ordinal_and_ignores_hidden_elements():
    question = rendered_html(
        '<span class="cloze" data-ordinal="1,17" data-cloze="A &amp;amp; B">[hint]</span>'
        '<span class="cloze" data-ordinal="1" data-cloze="wrong">[other]</span>'
        '<div hidden><span class="cloze" data-ordinal="17" data-cloze="hidden">[...]</span></div>'
    )
    assert extract_cloze_targets(question, 17) == (("A & B",), "")
    assert "[hint]" in plain_text(question)
    assert "hidden" not in plain_text(question)


def test_current_gap_requiring_image_disables_all_targets():
    question = rendered_html(
        '<span class="cloze" data-ordinal="1" data-cloze="text">[...]</span>'
        '<span class="cloze" data-ordinal="1" data-cloze="&lt;img src=x&gt;">[...]</span>'
    )
    assert extract_cloze_targets(question, 1) == ((), "")


def test_obsidian_links_are_omitted_without_removing_other_links():
    tree = rendered_html(
        '<a href="obsidian://open?vault=example"><img src="icon.png">Private title</a> '
        '<a href="https://example.invalid/redirect"><span>\u8fd4\u56de Obsidian \u539f\u6587</span></a> '
        '<a href="https://example.invalid/reference">Relevant text</a> obsidian://open?vault=example'
    )
    assert plain_text(tree) == "Relevant text"
    assert not has_media(tree)
