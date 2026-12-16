import pytest

from ai_review.adapters.card_context import extract_card_context


@pytest.fixture
def collection(tmp_path):
    pytest.importorskip("anki")
    from anki.collection import Collection

    col = Collection(str(tmp_path / "test.anki2"))
    try:
        yield col
    finally:
        col.close()


def add_cards(col, notetype, fields):
    from anki.decks import DeckId

    note = col.new_note(notetype)
    for name, value in fields.items():
        note[name] = value
    col.add_note(note, DeckId(1))
    return {card.ord: card for card in note.cards()}


def custom_notetype(col, front, back, field_names, *, cloze=False, css=""):
    models = col.models
    model = models.new("AI Review test")
    model["type"] = int(cloze)
    model["css"] = css
    for name in field_names:
        models.add_field(model, models.new_field(name))
    template = models.new_template("On review")
    template["qfmt"] = front
    template["afmt"] = back
    models.add_template(model, template)
    models.add(model)
    return model


@pytest.mark.parametrize("answer", ["Question", "Remark", None])
def test_yunshen_uses_verified_definition_only(collection, answer):
    model = collection.models.new("1云深成语【加密】+")
    for name in ("Question", "Remark", "比较"):
        collection.models.add_field(model, collection.models.new_field(name))
    template = collection.models.new_template("云深")
    title = '<div id="classify">{{Question}}</div>'
    template["qfmt"] = '<template id="ak-front">' + title + '</template>'
    template["afmt"] = ('<template id="ak-back">' + title +
                        '<div class="text-block"><span>释义</span><br>{{Remark}}<br>比较<br>{{比较}}</div></template>')
    collection.models.add_template(model, template)
    collection.models.add(model)
    card = add_cards(collection, model, {"Question": "成语", "Remark": "解释", "比较": "≯#opaque#≮"})[0]
    mapping = {model["name"]: {"answer": answer, "context": ["比较"]}} if answer else {}
    result = extract_card_context(card, mapping)
    assert result.supported and result.question == "成语"
    assert result.targets == ("解释",) and not result.context
    render = card.render_output()
    render.answer_text = render.answer_text.replace("释义", "示例")
    assert not extract_card_context(card, mapping).supported


def test_t01_basic(collection):
    cards = add_cards(collection, collection.models.by_name("Basic"), {
        "Front": "<b>Largest moon of Saturn?</b>",
        "Back": "Titan",
    })
    card = cards[0]
    context = extract_card_context(card)
    assert (context.card_id, context.note_id, context.ord) == (card.id, card.nid, 0)
    assert context.note_type == "Basic"
    assert context.template == card.template()["name"]
    assert context.question == "Largest moon of Saturn?"
    assert context.targets == ("Titan",)
    assert context.supported


def test_t02_reversed(collection):
    cards = add_cards(collection, collection.models.by_name("Basic (and reversed card)"), {
        "Front": "Mercure",
        "Back": "Mercury",
    })
    forward = extract_card_context(cards[0])
    reverse = extract_card_context(cards[1])
    assert (forward.question, forward.targets) == ("Mercure", ("Mercury",))
    assert (reverse.question, reverse.targets) == ("Mercury", ("Mercure",))


def test_basic_type_uses_named_answer_field(collection):
    model = custom_notetype(
        collection, "{{Cue}} <div>{{type:Response}}</div>",
        "{{FrontSide}}<hr id=answer>{{Aside}} {{type:Response}}", ("Cue", "Response", "Aside"),
    )
    card = add_cards(collection, model, {
        "Cue": "Largest planet?", "Response": "Jupiter", "Aside": "Largest by mass",
    })[0]
    context = extract_card_context(card)
    assert context.question == "Largest planet?"
    assert context.targets == ("Jupiter",)


def test_t03_single_cloze(collection):
    card = add_cards(collection, collection.models.by_name("Cloze"), {
        "Text": "Saturn's largest moon is {{c1::<b>Titan</b>}}.",
        "Back Extra": "Titan has an atmosphere",
    })[0]
    context = extract_card_context(card)
    assert context.question == "Saturn's largest moon is [...]."
    assert context.targets == ("Titan",)
    assert "atmosphere" not in context.targets[0]


def test_t04_t05_c2_same_number_and_other_numbers(collection):
    cards = add_cards(collection, collection.models.by_name("Cloze"), {
        "Text": "四川 {{c1::川或蜀}}，{{c1::成都}}；湖南 {{c2::湘}}，{{c2::长沙}}；广东 {{c3::粤}}，{{c3::广州}}",
    })
    c2 = extract_card_context(cards[1])
    assert c2.targets == ("湘", "长沙")
    assert all(text in c2.context for text in ("川或蜀", "成都", "粤", "广州"))
    assert c2.question.count("[...]") == 2
    assert extract_card_context(cards[0]).targets == ("川或蜀", "成都")
    assert extract_card_context(cards[2]).targets == ("粤", "广州")


def test_t06_c17_with_other_and_shared_ordinals(collection):
    cards = add_cards(collection, collection.models.by_name("Cloze"), {
        "Text": "{{c1::first}} {{c16::previous}} {{c17::text, with comma}} {{c16,17::shared}}",
    })
    c17 = extract_card_context(cards[16])
    assert c17.ord == 16
    assert c17.targets == ("text, with comma", "shared")


def test_t07_nested_cloze_keeps_other_ordinal_out_of_target(collection):
    cards = add_cards(collection, collection.models.by_name("Cloze"), {
        "Text": "Region: {{c1::Greater {{c2::London::city}}::area}}",
    })
    outer = extract_card_context(cards[0])
    inner = extract_card_context(cards[1])
    assert outer.question == "Region: [area]"
    assert outer.targets == ("Greater […]",)
    assert outer.context == "London"
    assert inner.question == "Region: Greater [city]"
    assert inner.targets == ("London",)


def test_t07_nested_same_ordinal_keeps_each_answer(collection):
    cards = add_cards(collection, collection.models.by_name("Cloze"), {
        "Text": "Region: {{c1::Greater {{c1::London::city}}::area}}",
    })
    context = extract_card_context(cards[0])
    assert context.question == "Region: [area]"
    assert context.targets == ("Greater […]", "London")


def test_t08_colored_template_only_uses_rendered_cloze_fields(collection):
    model = custom_notetype(
        collection,
        '<span class="red">{{cloze:Tested}}</span><span class="blue">{{Label}}</span>',
        '{{cloze:Tested}}<i>{{Unused}}</i>',
        ("Tested", "Label", "Unused"),
        cloze=True,
        css=".red {color:red} .blue {color:blue}",
    )
    card = add_cards(collection, model, {
        "Label": "Reference", "Tested": "{{c2::current}} vs {{c1::other}}",
        "Unused": "{{c2::never shown on the front}}",
    })[1]
    context = extract_card_context(card)
    assert context.targets == ("current",)
    assert context.context == "other"
    assert "Reference" in context.question


@pytest.mark.parametrize("explicit", [False, True])
def test_t09_choice_template_requires_explicit_answer_for_javascript(collection, explicit):
    back = '<div data-ai-review-answer>{{Key}}</div>' if explicit else "{{Key}}"
    model = custom_notetype(
        collection,
        '{{Cue}} <button>Earth</button> <button>Mars</button><script>setupQuiz()</script>',
        back,
        ("Cue", "Key"),
    )
    card = add_cards(collection, model, {"Cue": "Which is the red planet?", "Key": "Mars"})[0]
    context = extract_card_context(card)
    assert context.supported == explicit
    assert "setupQuiz" not in context.question
    assert context.targets == (("Mars",) if explicit else ())
    assert context.reason == ("" if explicit else "ambiguous_answer")


def test_requires_clear_single_answer_in_multifield_back(collection):
    model = custom_notetype(
        collection, "{{Cue}}", "{{FrontSide}}<div><hr id=answer>{{Primary}}{{Extra}}</div>",
        ("Cue", "Primary", "Extra"),
    )
    card = add_cards(collection, model, {"Cue": "Question", "Primary": "Answer", "Extra": "Aside"})[0]
    assert not extract_card_context(card).supported


def test_image_only_question(collection):
    card = add_cards(collection, collection.models.by_name("Basic"), {
        "Front": '<img src="fake.png">', "Back": "Identify the item",
    })[0]
    context = extract_card_context(card)
    assert context.targets == ("Identify the item",)
    assert context.images == (("question", "fake.png"),)


def test_basic_question_illustration_does_not_block_a_text_answer(collection):
    card = add_cards(collection, collection.models.by_name("Basic"), {
        "Front": 'What process converts light into chemical energy? <img src="illustration.png">',
        "Back": "Photosynthesis",
    })[0]
    context = extract_card_context(card)
    assert context.supported, context.reason
    assert context.question == "What process converts light into chemical energy? [Image 1]"
    assert context.targets == ("Photosynthesis",)


@pytest.mark.parametrize("content, reason", [
    ('The capital of France is {{c1::Paris}}. <img src="context.png">', ""),
    ('<img src="question.png"> {{c1::Paris}}', ""),
])
def test_native_cloze_with_question_images(collection, content, reason):
    card = add_cards(collection, collection.models.by_name("Cloze"), {"Text": content})[0]
    result = extract_card_context(card)
    assert result.reason == reason
    assert result.supported == (reason == "")
    assert result.targets == (() if reason else ("Paris",))


def test_native_type_cloze_preserves_multiple_answers_and_internal_commas(collection):
    model = custom_notetype(
        collection, 'Name both: {{type:cloze:Recall}}',
        '{{cloze:Recall}}<br>{{type:cloze:Recall}}', ("Recall",), cloze=True,
    )
    card = add_cards(collection, model, {
        "Recall": "{{c2::one, with comma}} {{c1::other}} {{c2::second}}",
    })[1]
    context = extract_card_context(card)
    assert context.targets == ("one, with comma", "second")
    assert context.question == "Name both:"


def test_complex_back_ignores_empty_optional_fields_and_obsidian_link(collection):
    model = custom_notetype(
        collection,
        "{{#Heading}}<h2>{{Heading}}</h2>{{/Heading}}<p>{{Cue}}</p>",
        "{{FrontSide}}{{#Key}}<div><section><p>{{Key}}</p></section></div>{{/Key}}"
        "{{#Note}}<div><b>Reference</b>{{Note}}</div>{{/Note}}"
        "{{#Example}}<div>{{hint:Example}}</div>{{/Example}}"
        '{{#Source}}<a href="{{Source}}">\u8fd4\u56de Obsidian \u539f\u6587</a>{{/Source}}',
        ("Heading", "Cue", "Key", "Note", "Example", "Source"),
    )
    card = add_cards(collection, model, {
        "Heading": "Geography", "Cue": "Where do koalas live?",
        "Key": "Australia", "Note": "<div><br></div>",
        "Source": "https://example.invalid/redirect",
    })[0]
    context = extract_card_context(card)
    assert context.question == "Geography\nWhere do koalas live?"
    assert context.targets == ("Australia",)
    assert context.context == ""


@pytest.mark.parametrize("use_mapping", [False, True])
def test_edit_filter_preserves_question_and_answer_field_roles(collection, use_mapping):
    from anki import hooks

    def wrap_editable_field(text, field, filter_name, _context):
        if filter_name == "edit":
            return f'<div data-editable-field="{field}">{text}</div>'
        return text

    model = custom_notetype(
        collection,
        "{{#Title}}<h2>{{Title}}</h2>{{/Title}}<div>{{edit:Front}}</div>",
        "{{#Title}}<h2>{{Title}}</h2>{{/Title}}<div>{{Front}}</div>"
        "<hr><div>{{edit:Back}}</div>",
        ("Title", "Front", "Back"),
    )
    card = add_cards(collection, model, {
        "Title": "Pronunciation", "Front": "Example word", "Back": "<div>Pronunciation<br>Definition</div>",
    })[0]
    mapping = {model["name"]: {"answer": "Back"}} if use_mapping else None
    hooks.field_filter.append(wrap_editable_field)
    try:
        result = extract_card_context(card, mapping)
    finally:
        hooks.field_filter.remove(wrap_editable_field)

    assert result.supported, result.reason
    assert result.question == "Pronunciation\nExample word"
    assert result.targets == ("Pronunciation\nDefinition",)


def test_recognizes_structural_context_and_excludes_fields_before_divider(collection):
    model = custom_notetype(
        collection,
        "{{Cue}}",
        "{{FrontSide}}<p>{{Heading}}</p><div id=answer>{{Key}}</div>"
        "<aside>{{Reference}}</aside><details>{{Example}}</details>"
        "{{hint:Hint}}<span data-ai-review-context>{{Marked}}</span>",
        ("Cue", "Heading", "Key", "Reference", "Example", "Hint", "Marked"),
    )
    card = add_cards(collection, model, {
        "Cue": "Question", "Heading": "Header only", "Key": "Target",
        "Reference": "Reference", "Example": "Example", "Hint": "Optional hint", "Marked": "Marked",
    })[0]
    result = extract_card_context(card)
    assert result.targets == ("Target",)
    assert result.context.splitlines() == ["Reference", "Example", "Optional hint", "Marked"]


def test_mapping_resolves_ambiguity_and_picks_only_configured_context(collection):
    model = custom_notetype(
        collection, "{{Cue}}", "{{FrontSide}}<hr id=answer>{{Key}}<hr>{{Aside}}{{Unused}}",
        ("Cue", "Key", "Aside", "Unused"),
    )
    card = add_cards(collection, model, {
        "Cue": "Question", "Key": "Answer", "Aside": "Context", "Unused": "Other",
    })[0]
    assert not extract_card_context(card).supported
    mapping = {model["name"]: {"answer": "Key", "context": ["Aside", "Aside", "Missing", "Cue", "Key"]}}
    result = extract_card_context(card, mapping)
    assert result.targets == ("Answer",)
    assert result.context == "Context"


@pytest.mark.parametrize("bad_answer", ["Missing", "Blank", "Cue", [], "Hidden"])
def test_invalid_mapping_is_reported_without_selecting_another_answer(collection, bad_answer):
    model = custom_notetype(
        collection, "{{Cue}}", "{{FrontSide}}<hr id=answer>{{Key}}{{Blank}}<i hidden>{{Hidden}}</i>",
        ("Cue", "Key", "Blank", "Hidden"),
    )
    card = add_cards(collection, model, {"Cue": "Question", "Key": "Answer", "Hidden": "Invisible"})[0]
    mapping = {model["name"]: {"answer": bad_answer}}
    result = extract_card_context(card, mapping)
    assert not result.supported
    assert result.targets == ()
    assert result.reason == "invalid_mapping"
    assert extract_card_context(card).targets == ("Answer",)


def test_mapping_preserves_reverse_direction(collection):
    model = collection.models.by_name("Basic (and reversed card)")
    cards = add_cards(collection, model, {"Front": "Cue", "Back": "Reply"})
    mapping = {model["name"]: {"answer": "Back"}}
    assert extract_card_context(cards[0], mapping).targets == ("Reply",)
    assert extract_card_context(cards[1], mapping).targets == ("Cue",)


def test_native_type_and_cloze_take_precedence_over_mapping(collection):
    typed = collection.models.by_name("Basic (type in the answer)")
    card = add_cards(collection, typed, {"Front": "Cue", "Back": "Native answer"})[0]
    assert extract_card_context(card, {typed["name"]: {"answer": "Front"}}).targets == ("Native answer",)

    cloze = collection.models.by_name("Cloze")
    card = add_cards(collection, cloze, {"Text": "{{c1::Native mask}}", "Back Extra": "Aside"})[0]
    assert extract_card_context(card, {cloze["name"]: {"answer": "Back Extra"}}).targets == ("Native mask",)


def test_script_cannot_be_used_as_the_source_of_a_mapped_answer(collection):
    model = custom_notetype(
        collection,
        '{{Cue}} <button>Check</button>',
        '<script>configure("{{Key}}")</script><div hidden>{{Key}}</div>',
        ("Cue", "Key"),
    )
    card = add_cards(collection, model, {"Cue": "Question", "Key": "Answer"})[0]
    result = extract_card_context(card, {model["name"]: {"answer": "Key"}})
    assert not result.supported
    assert result.reason == "invalid_mapping"


def test_mapping_can_use_static_answer_with_interactive_question(collection):
    model = custom_notetype(
        collection,
        '{{Cue}} <button>Check</button>',
        '<p>{{Key}}</p><script>configure()</script>',
        ("Cue", "Key"),
    )
    card = add_cards(collection, model, {"Cue": "Question", "Key": "Answer"})[0]
    assert not extract_card_context(card).supported
    assert extract_card_context(card, {model["name"]: {"answer": "Key"}}).targets == ("Answer",)


def test_answer_region_with_template_image(collection):
    model = custom_notetype(collection, "{{Cue}}", "{{Key}}<img src=ref.png>", ("Cue", "Key"))
    card = add_cards(collection, model, {"Cue": "Question", "Key": "Caption"})[0]
    assert extract_card_context(card).images == (("back", "ref.png"),)


def test_answer_must_be_visible_after_the_rendered_divider(collection):
    model = custom_notetype(collection, "{{Cue}}", "{{FrontSide}}<hr id=answer>{{Key}}", ("Cue", "Key"))
    card = add_cards(collection, model, {"Cue": "Question", "Key": "Answer"})[0]
    # Simulate a rendering hook that moves the only visible copy above the divider.
    render = card.render_output()
    render.answer_text = "Answer<hr id=answer><span style='display:none'>Answer</span>"
    assert not extract_card_context(card).supported
    result = extract_card_context(card, {model["name"]: {"answer": "Key"}})
    assert result.reason == "invalid_mapping"


def enhanced_model(collection, *, name="Enhanced Cloze 2.1 v2", template_name="Enhanced Cloze", extra="", reveal=False):
    models = collection.models
    model = models.new(name)
    model["type"] = 1
    for field in ("Content", "Cloze99", "Note"):
        models.add_field(model, models.new_field(field))
    template = models.new_template(template_name)
    template["qfmt"] = (
        '<script>var revealPseudoClozesByDefault=false; function enhancedClozesMain(){'
        'const a="genuine-cloze", b="pseudo-cloze";}</script>'
        '<div id="card-body"><span id="enhanced-clozes"></span>'
        '<div style="display:none">{{Note}}</div></div>'
        '<span id="enhanced-cloze-content" style="display:none">{{Content}}</span>'
        '<span id="edit-clozes" style="display:none">{{edit:cloze:Content}}</span>'
        '<span style="display:none">{{cloze:Content}}</span>'
        '<span style="display:none">{{cloze:Cloze99}}</span>' + extra
    )
    if reveal:
        template["qfmt"] = template["qfmt"].replace("revealPseudoClozesByDefault=false", "revealPseudoClozesByDefault=true")
    template["afmt"] = template["qfmt"]
    models.add_template(model, template)
    models.add(model)
    return model


def test_enhanced_cloze_uses_only_current_ordinal_and_masks_other_answers(collection):
    model = enhanced_model(collection)
    cards = add_cards(collection, model, {
        "Content": 'Question {{c1::first::hint}} {{c1::second}} {{c1::third}} {{c1::fourth}} {{c1::fifth}}; other {{c2::PRIVATE_OTHER}}',
        "Note": 'PRIVATE_NOTE <a href="obsidian://open?vault=private">open in Obsidian</a>',
    })
    first = extract_card_context(cards[0])
    assert first.supported and first.targets == ("first", "second", "third", "fourth", "fifth")
    assert "hint" in first.question and "PRIVATE_OTHER" not in first.question
    assert "PRIVATE_OTHER" not in first.context and "PRIVATE_NOTE" not in first.question + first.context
    assert "obsidian://" not in first.question + first.context
    second = extract_card_context(cards[1])
    assert second.supported and second.targets == ("PRIVATE_OTHER",)
    assert all(value not in second.question + second.context for value in ("first", "second", "third", "fourth", "fifth"))


def test_enhanced_cloze_illustration_does_not_block_current_text_answer(collection):
    card = add_cards(collection, enhanced_model(collection), {
        "Content": '<table><tr><td>The capital of France is {{c47::Paris}}.</td></tr>'
        '<tr><td><img src="context.png"> {{c48::OTHER_ANSWER}}</td></tr></table>',
    })[46]
    result = extract_card_context(card)
    assert result.supported, result.reason
    assert result.targets == ("Paris",)
    assert "OTHER_ANSWER" not in result.question
    assert "context.png" not in result.question


@pytest.mark.parametrize("position", [0, 1, 2])
def test_enhanced_cloze_skips_only_blank_members(collection, position):
    parts = ["{{c5::first}}", "{{c5::second}}"]
    parts.insert(position, "{{c5::}}")
    card = add_cards(collection, enhanced_model(collection), {
        "Content": "List: " + " ".join(parts) + " {{c6::other}}",
    })[4]
    result = extract_card_context(card)
    assert result.supported, result.reason
    assert result.targets == ("first", "second")
    assert result.question.count("[...]") == 2


def test_enhanced_empty_cloze_does_not_use_adjacent_text_as_answer(collection):
    card = add_cards(collection, enhanced_model(collection), {
        "Content": '<table><tr><td>Reference: {{c47::}}look</td></tr>'
        '<tr><td><img src="context.png"> {{c48::Other}}</td></tr></table>',
    })[46]
    result = extract_card_context(card)
    assert not result.supported
    assert result.reason == "empty_cloze_answer"
    assert result.targets == ()


@pytest.mark.parametrize("name,template_name,extra", [
    ("Other Cloze", "Enhanced Cloze", ""),
    ("Enhanced Cloze 2.1 v2", "Other", ""),
    ("Enhanced Cloze 2.1 v2", "Enhanced Cloze", '<span id="enhanced-cloze-content" hidden>conflict</span>'),
])
def test_enhanced_cloze_refuses_nonmatching_or_ambiguous_templates(collection, name, template_name, extra):
    model = enhanced_model(collection, name=name, template_name=template_name, extra=extra)
    card = add_cards(collection, model, {"Content": "Prompt {{c1::secret}}"})[0]
    assert not extract_card_context(card).supported


def test_enhanced_cloze_image_target_and_nonempty_cloze99(collection):
    model = enhanced_model(collection)
    media = add_cards(collection, model, {"Content": 'Prompt {{c1::<img src="x.png">}}'})[0]
    assert extract_card_context(media).targets == ("[Image 1]",)
    extra = add_cards(collection, model, {"Content": "Prompt {{c1::secret}}", "Cloze99": "{{c1::another}}"})[0]
    assert not extract_card_context(extra).supported


def test_enhanced_cloze_custom_revealed_pseudo_clozes_are_not_guessed(collection):
    model = enhanced_model(collection, reveal=True)
    card = add_cards(collection, model, {"Content": "Prompt {{c1::current}} {{c2::other}}"})[0]
    assert not extract_card_context(card).supported


@pytest.mark.parametrize("content,ordinal", [
    ("{{c1::outer {{c2::inner}}}}", 1),
    ("{{c1,2::shared}}", 1),
    ("{{c1::ok}} {{c501::too high}}", 1),
    ("{{c0::invalid}}", 1),
    ("{{c01::nonstandard}}", 1),
    ("{{c501::too high}}", 501),
    ("{{C1::nonstandard}}", 1),
    ("{{c1::unfinished", 1),
])
def test_enhanced_rejects_unsupported_content_syntax(content, ordinal):
    from ai_review.adapters.card_context import _enhanced_cloze_content_error
    assert _enhanced_cloze_content_error(content, ordinal) == "ambiguous_answer"


def test_enhanced_rejects_nested_and_multiple_ordinal_cards(collection):
    model = enhanced_model(collection)
    for content in ("{{c1::outer {{c2::inner}}}}", "{{c1,2::shared}}"):
        cards = add_cards(collection, model, {"Content": content})
        assert cards and all(not extract_card_context(card).supported for card in cards.values())


@pytest.mark.parametrize("caption", ["", "厚德楼"])
@pytest.mark.parametrize("mapped", [False, True])
def test_image_answer_with_or_without_mapping(collection, caption, mapped):
    model = custom_notetype(collection, "{{问题}}", "{{FrontSide}}{{#答案}}{{答案}}{{/答案}}", ("问题", "答案"))
    card = add_cards(collection, model, {
        "问题": '楼名？<img src="q.png">',
        "答案": caption + '<img src="a.jpg"><img src="b.png">',
    })[0]
    mapping = {model["name"]: {"answer": "答案"}} if mapped else {}
    ctx = extract_card_context(card, mapping)
    assert ctx.supported, ctx.reason
    assert ctx.targets == ((caption + " [Image 2] [Image 3]").strip(),)
    assert ctx.images == (("question", "q.png"), ("back", "a.jpg"), ("back", "b.png"))


def test_shortcut_exact_match_only_for_current_text_blank(collection, monkeypatch):
    from dataclasses import replace
    from ai_review.providers import openai_compatible as api
    from ai_review.providers.base import ProviderError

    cards = add_cards(collection, enhanced_model(collection), {
        "Content": "牌组：{{c1::D&nbsp;&nbsp;}} 添加{{c2:::A}} 浏览{{c3::：B}}",
    })
    ctx = extract_card_context(cards[0])
    assert ctx.targets == ("D",)
    assert ctx.question.count("【本次填空】") == 1
    assert ctx.question.count("【其他卡片，不考】") == 2

    def remote(*args, **kwargs):
        raise ProviderError("remote")

    monkeypatch.setattr(api, "_request", remote)
    result = api.grade({}, ctx, " D ")
    assert result["rating"] == 3 and result["correctness"] == "correct"
    assert result["missing_points"] == []
    for other in (replace(ctx, targets=("D", "A")), replace(ctx, original_cloze=False),
                  extract_card_context(cards[1])):
        with pytest.raises(ProviderError, match="remote"):
            api.grade({}, other, "D")
    with pytest.raises(ProviderError, match="image_read"):
        api.grade({}, replace(ctx, images=(("back", "missing.png"),)), "D")


def test_question_only_retelling(collection):
    from ai_review.core.grading import build_messages

    model = custom_notetype(collection, "{{问题}}", "{{FrontSide}}{{#答案}}{{答案}}{{/答案}}",
                            ("问题", "答案", "参考"))
    model["name"] = "问答@冰"
    model["tmpls"][0]["name"] = "问答题-Basic"
    collection.models.update_dict(model)
    source = "切换形态后，读条期间释放技能可以提高伤害。"

    def snapshot(**extra):
        card = add_cards(collection, model, {"问题": source, **extra})[0]
        return extract_card_context(card)

    ctx = snapshot()
    assert ctx.supported and ctx.retelling and ctx.targets == (source,)
    rules = build_messages({}, ctx, "读条时放技能增加伤害")[0]["content"]
    assert "自由复述" in rules and "不要求逐字复述" in rules and "仅回复好的" in rules
    normal = snapshot(答案="正常答案")
    assert normal.targets == ("正常答案",) and not normal.retelling
    assert "自由复述" not in build_messages({}, normal, "回答")[0]["content"]
    assert not snapshot(参考="补充").retelling
    assert not snapshot(答案='<img src="a.png">').retelling
