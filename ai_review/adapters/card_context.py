"""Extract a grading snapshot through the active Anki Card."""

from urllib.parse import unquote
import re
from collections.abc import Iterable
from dataclasses import replace
from typing import TYPE_CHECKING
from uuid import uuid4

from ..core.cloze_parser import (
    AUDIO_MARKER,
    MEDIA_TAGS,
    Element,
    elements,
    extract_cloze_targets,
    has_media,
    is_obsidian_link,
    plain_text,
    rendered_html,
)
from ..core.models import CardContext

if TYPE_CHECKING:
    from anki.cards import Card


MODEL_STD = 0
MODEL_CLOZE = 1
TYPE_ANSWER = re.compile(r"\[\[type:(.+?)\]\]")
TEMPLATE_TOKEN = re.compile(r"<!--.*?-->|{{\s*([^{}]*?)\s*}}", re.DOTALL)
EMPTY_FIELD = re.compile(r"(?:[\x09-\x0d ]|</?(?:br|div) ?/?>)*", re.IGNORECASE)
NATIVE_HINT_HANDLER = re.compile(
    r"this\.style\.display='none';\s*"
    r"document\.getElementById\('hint[0-9a-f]+'\)\.style\.display='block';\s*return false;"
)
ANSWER_MARKER = "data-ai-review-answer"
CONTEXT_MARKER = "data-ai-review-context"
NO_MAPPING = object()


def _typed_field(raw_question: str, fields: dict[str, str]) -> tuple[str, str]:
    markers = list(dict.fromkeys(TYPE_ANSWER.findall(raw_question)))
    if len(markers) != 1:
        return "", ""
    name = markers[0]
    prefix, separator, field_name = name.partition(":")
    if separator and prefix in {"nc", "cloze"}:
        return prefix, field_name if field_name in fields else ""
    return "", name if name in fields else ""


def _audio(tags: Iterable[object]) -> bool:
    return any(hasattr(tag, "filename") for tag in tags)


def _has_interaction(question: Element) -> bool:
    for node in elements(question, include_hidden=True):
        if node.tag in {"button", "select", "script"}:
            return True
        if node.tag == "input" or node.attrs.get("role") in {"checkbox", "option", "radio"}:
            return True
        for attr, value in node.attrs.items():
            if attr.startswith("on") and not (
                node.tag == "a" and node.attrs.get("href") == "#" and "hint" in node.classes
                and attr == "onclick" and NATIVE_HINT_HANDLER.fullmatch(value.strip())
            ):
                return True
    return False


def _template_slots(source: str, fields: dict[str, str]) -> tuple[Element, dict[str, tuple[str, str]]]:
    """Preserve field identity in template text nodes, without injecting note HTML."""
    if source.lstrip().startswith("{{=<% %>=}}"):
        return Element(), {}
    prefix = uuid4().hex
    slots = {}
    sections: list[tuple[str, bool]] = []
    parts = []
    offset = 0
    active = True
    for token in TEMPLATE_TOKEN.finditer(source):
        if active:
            parts.append(source[offset:token.start()])
        offset = token.end()
        if token[1] is None:
            continue
        expression = token[1].strip()
        operator = expression[:1]
        if operator in {"#", "^"}:
            name = expression[1:].strip()
            if name not in fields:
                return Element(), {}
            matches = not EMPTY_FIELD.fullmatch(fields[name])
            active = active and (matches if operator == "#" else not matches)
            sections.append((name, active))
        elif operator == "/":
            if not sections or sections.pop()[0] != expression[1:].strip():
                return Element(), {}
            active = sections[-1][1] if sections else True
        elif active and operator != "!":
            filters, _, name = expression.rpartition(":")
            if name in fields:
                marker = prefix + str(len(slots)) + ";"
                slots[marker] = (name, filters)
                parts.append(marker)
    if sections:
        return Element(), {}
    parts.append(source[offset:])
    return rendered_html("".join(parts)), slots


def _answer_dividers(root: Element) -> list[Element]:
    return [node for node in elements(root) if node.attrs.get("id") == "answer"]


def _rendered_answer_region(root: Element) -> Element:
    dividers = _answer_dividers(root)
    if not dividers:
        return root
    if len(dividers) != 1:
        return Element()

    divider = dividers[0]
    reached = False

    def text_region(node: Element) -> Element | None:
        nonlocal reached
        if node.hidden or is_obsidian_link(node):
            return None
        if node is divider:
            reached = True
        if reached:
            return node
        children = []
        for child in node.children:
            part = text_region(child) if isinstance(child, Element) else child if reached else None
            if part is not None:
                children.append(part)
        return Element(node.tag, node.attrs, children) if children else None

    return text_region(root) or Element()


def _visible_fields(
    root: Element,
    slots: dict[str, tuple[str, str]],
    *,
    divide_answer: bool = False,
) -> dict[str, set[str]]:
    """Classify text replacements by their location, excluding attributes and links."""
    dividers = _answer_dividers(root) if divide_answer else []
    if len(dividers) > 1:
        return {}
    divider = dividers[0] if dividers else None
    zone = "question" if divider is not None else "answer"
    found: dict[str, set[str]] = {}
    pattern = re.compile("|".join(slots)) if slots else None

    def collect(node: Element, supplementary: bool = False) -> None:
        nonlocal zone
        if node.hidden or node.tag in MEDIA_TAGS or is_obsidian_link(node):
            return
        if node is divider:
            zone = "answer"
        supplementary = supplementary or node.tag in {"aside", "details"} or CONTEXT_MARKER in node.attrs
        for child in node.children:
            if isinstance(child, Element):
                collect(child, supplementary)
            elif pattern:
                for marker in pattern.findall(child):
                    name, filters = slots[marker]
                    role = "context" if supplementary or filters == "hint" else zone
                    # The review editor's edit filter only wraps the field in HTML.
                    if filters not in {"", "text", "hint", "edit"}:
                        role = "unknown"
                    found.setdefault(name, set()).add(role)

    collect(root)
    return found


class _Images:
    """Replace visible images with stable references shared by templates and fields."""
    def __init__(self):
        self.items = {}

    def prepare(self, root, role):
        for node in elements(root):
            if node.tag != "img":
                continue
            src = node.attrs.get("src", "")
            name = src if src.startswith("data:") else unquote(src)
            if name not in self.items:
                if role is None:
                    continue
                self.items[name] = (len(self.items) + 1, role)
            index, original = self.items[name]
            if role == "target":
                self.items[name] = (index, role)
            node.tag = "span"
            node.children = [f" [Image {index}] "]
        return root

    def snapshot(self, result, card):
        if not self.items or not result.supported:
            return result
        images = tuple((role, src) for src, (_, role) in self.items.items())
        return replace(result, images=images, media_dir=str(card.col.media.dir()))


def _field_text(raw: str, images=None, role=None) -> str:
    tree = rendered_html(raw)
    if images:
        images.prepare(tree, role)
    if has_media(tree) or AUDIO_MARKER.search(raw):
        return ""
    return plain_text(tree)


def _normalized(text: str) -> str:
    return " ".join(text.split())


def _visible_text(value: str, rendered: str) -> bool:
    # Match whole words where applicable without imposing word boundaries on CJK text.
    value, rendered = _normalized(value), _normalized(rendered)
    if not value:
        return False
    start = r"(?<![a-zA-Z0-9_])" if re.match(r"[a-zA-Z0-9_]", value) else ""
    end = r"(?![a-zA-Z0-9_])" if re.search(r"[a-zA-Z0-9_]$", value) else ""
    return bool(re.search(start + re.escape(value) + end, rendered))


def _mapped_context(mapping: dict, fields: dict[str, str], question: str, target: str, images: _Images) -> str:
    names = mapping.get("context")
    if not isinstance(names, list):
        return ""
    return "\n".join(dict.fromkeys(
        value for name in names
        if isinstance(name, str) and name != mapping["answer"] and (value := _field_text(fields.get(name, ""), images, "context"))
        and _normalized(value) != _normalized(target) and not _visible_text(value, question)
    ))


def _answer_on_other_template(name: str, templates: list[dict], current: dict, fields: dict[str, str]) -> bool:
    for template in templates:
        if template["ord"] == current["ord"]:
            continue
        front = _visible_fields(*_template_slots(template["qfmt"], fields))
        if name not in front:
            back = _visible_fields(*_template_slots(template["afmt"], fields), divide_answer=True)
            if "answer" in back.get(name, ()):
                return True
    return False


def _standard_target(
    front: Element,
    back: Element,
    template: dict,
    templates: list[dict],
    fields: dict[str, str],
    question: str,
    mapping: object,
    answer_audio: bool,
    images: _Images,
) -> tuple[tuple[str, ...], str, str]:
    front_fields = _visible_fields(*_template_slots(template["qfmt"], fields))
    back_template, back_slots = _template_slots(template["afmt"], fields)
    back_fields = _visible_fields(back_template, back_slots, divide_answer=True)
    answer_region = _rendered_answer_region(back)
    back_text = plain_text(answer_region)
    if mapping is not NO_MAPPING:
        name = mapping.get("answer") if isinstance(mapping, dict) else None
        if not isinstance(name, str) or not (value := _field_text(fields.get(name, ""), images)):
            return (), "", "invalid_mapping"
        if name not in front_fields and "answer" in back_fields.get(name, ()):
            if _visible_text(value, back_text) and _normalized(value) != _normalized(question):
                return (value,), _mapped_context(mapping, fields, question, value, images), ""
        # A note-type mapping for the forward card must not become the target on its reverse.
        if name not in front_fields or not _answer_on_other_template(name, templates, template, fields):
            return (), "", "invalid_mapping"

    if (
        _has_interaction(front) or _has_interaction(back) or answer_audio
        or has_media(back, ignore_images=True) or has_media(answer_region)
    ):
        return (), "", "ambiguous_answer"

    candidates = []
    context = []
    for name, roles in back_fields.items():
        if name in front_fields:
            continue
        raw = fields[name]
        field = images.prepare(rendered_html(raw), None)
        value = plain_text(field)
        has_nontext = has_media(field) or bool(AUDIO_MARKER.search(raw))
        if roles == {"context"}:
            if value and not has_nontext:
                context.append(value)
        elif roles.intersection({"answer", "unknown"}) and (value or has_nontext):
            if "unknown" in roles or has_nontext or not _visible_text(value, back_text):
                return (), "", "ambiguous_answer"
            candidates.append(value)
    if len(candidates) != 1 or _normalized(candidates[0]) == _normalized(question):
        return (), "", "ambiguous_answer"
    return tuple(candidates), "\n".join(value for value in context if value != candidates[0]), ""


def _preview_typed_cloze(card: "Card", notetype: dict, template: dict, field: str) -> Element:
    # Use the same in-memory preview API as the Anki card-layout editor.
    from anki.template import TemplateRenderContext

    cloze = "{{cloze:" + field + "}}"
    # Anki first looks up an existing card by the saved template ordinal.
    # A Cloze template is shared, so select the reviewing card explicitly.
    preview = {**template, "ord": card.ord, "qfmt": cloze, "afmt": cloze}
    output = TemplateRenderContext.from_card_layout(
        card.note(), card, notetype, preview, fill_empty=False
    ).render()
    return rendered_html(output.question_text)


def _enhanced_cloze_template(notetype: dict, template: dict, fields: dict[str, str]) -> bool:
    """Recognize only the known Enhanced Cloze template and its hidden sources."""
    if notetype.get("name") != "Enhanced Cloze 2.1 v2" or template.get("name") != "Enhanced Cloze":
        return False
    source = template.get("qfmt", "")
    if not isinstance(source, str) or not re.search(
        r"\bvar\s+revealPseudoClozesByDefault\s*=\s*false\s*;?", source
    ):
        return False
    if any(marker not in source for marker in ("genuine-cloze", "pseudo-cloze", "enhancedClozesMain")):
        return False
    if "Content" not in fields or "Cloze99" not in fields or fields["Cloze99"].strip():
        return False
    tree = rendered_html(source)
    all_nodes = list(elements(tree, include_hidden=True))
    visible = [node for node in elements(tree) if node.attrs.get("id") == "enhanced-clozes"]
    if len(visible) != 1 or len([n for n in all_nodes if n.attrs.get("id") == "enhanced-clozes"]) != 1:
        return False
    sources = [node for node in all_nodes if node.attrs.get("id") == "enhanced-cloze-content"]
    edit = [node for node in all_nodes if node.attrs.get("id") == "edit-clozes"]
    def placeholder(node: Element, expression: str) -> bool:
        return node.hidden and all(isinstance(child, str) for child in node.children) and bool(
            re.fullmatch(r"\s*{{\s*" + expression + r"\s*}}\s*", "".join(node.children))
        )
    if len(sources) != 1 or not placeholder(sources[0], "Content"):
        return False
    if len(edit) != 1 or not placeholder(edit[0], r"edit\s*:\s*cloze\s*:\s*Content"):
        return False
    return (any(placeholder(node, r"cloze\s*:\s*Content") for node in all_nodes)
            and any(placeholder(node, r"cloze\s*:\s*Cloze99") for node in all_nodes))


def _enhanced_cloze_content_error(content: str, ordinal: int) -> str:
    """Check that the known template can render a nonempty answer for this ordinal."""
    if not 1 <= ordinal <= 500:
        return "ambiguous_answer"
    # Match the template's single-number, non-greedy pattern. Compare every
    # cloze-like opening, so nested and non-standard forms cannot be ignored.
    pattern = re.compile(r"{{c(\d+)::(.*?)(?:::(.*?))?}}", re.DOTALL)
    matches = list(pattern.finditer(content))
    openings = [match.start() for match in re.finditer(r"{{\s*[cC]", content)]
    if not matches or openings != [match.start() for match in matches]:
        return "ambiguous_answer"
    raw_numbers = [match.group(1) for match in matches]
    if any(number.startswith("0") or len(number) > 3 for number in raw_numbers):
        return "ambiguous_answer"
    numbers = [int(number) for number in raw_numbers]
    if ordinal not in numbers or any(number > 500 for number in numbers):
        return "ambiguous_answer"
    if all(EMPTY_FIELD.fullmatch(match[2]) for match, number in zip(matches, numbers) if number == ordinal):
        return "empty_cloze_answer"
    return ""


def _remove_empty_cloze_masks(preview: Element, ordinal: int) -> None:
    # Keep the question and grading targets aligned when a group has blank placeholders.
    for node in elements(preview):
        if (node.tag == "span" and "cloze" in node.classes
                and node.attrs.get("data-ordinal") == str(ordinal)
                and "data-cloze" in node.attrs and EMPTY_FIELD.fullmatch(node.attrs["data-cloze"])):
            node.attrs["hidden"] = ""


def _enhanced_cloze_question(preview: Element) -> str:
    """Keep current hints while hiding answers of all other numbered clozes."""
    def masked(node: Element | str) -> Element | str:
        if isinstance(node, str):
            return node
        if node.tag == "span" and "cloze-inactive" in node.classes and "data-ordinal" in node.attrs:
            return "【其他卡片，不考】"
        if node.tag == "span" and "cloze" in node.classes and "data-cloze" in node.attrs:
            return "【本次填空】" + plain_text(node)
        return Element(node.tag, node.attrs, [masked(child) for child in node.children])
    return plain_text(masked(preview))


def _yunshen_context(result: CardContext, front: Element, back: Element, fields: dict, mapping: object) -> CardContext:
    """Read only the known idiom and definition slots inside the two inert templates."""
    failure = replace(result, reason="ambiguous_answer")
    if mapping is not NO_MAPPING:
        if not isinstance(mapping, dict) or mapping.get("answer") not in ("Question", "Remark"):
            return replace(result, reason="invalid_mapping")
    cue = _field_text(fields.get("Question", ""))
    definition = _field_text(fields.get("Remark", ""))
    if not cue or not definition or cue == definition or "≯#" in cue + definition:
        return failure
    for tree, side in ((front, "ak-front"), (back, "ak-back")):
        wrappers = [node for node in elements(tree, include_hidden=True)
                    if node.tag == "template" and node.attrs.get("id") == side]
        if len(wrappers) != 1:
            return failure
        body = Element(children=wrappers[0].children)
        titles = [plain_text(node) for node in elements(body) if node.attrs.get("id") == "classify"]
        if titles != [cue] or (side == "ak-front" and definition in plain_text(body)):
            return failure
    blocks = [plain_text(node) for node in elements(body) if "text-block" in node.classes]
    if len(blocks) != 1:
        return failure
    _, label, text = ("\n" + blocks[0]).partition("\n释义\n")
    if not label or not (text == definition or text.startswith(definition + "\n")):
        return failure
    return replace(result, question=cue, targets=(definition,), supported=True)


def _extract(card: "Card", result: CardContext, field_mappings: dict | None, images: _Images) -> CardContext:
    notetype = card.note_type()
    template = card.template()
    result = replace(result, note_type=notetype["name"], template=template["name"])
    if notetype["type"] not in {MODEL_STD, MODEL_CLOZE}:
        return replace(result, reason="unsupported_card")

    render = card.render_output()
    question_html = render.question_text
    front = rendered_html(TYPE_ANSWER.sub("", question_html))
    back = rendered_html(TYPE_ANSWER.sub("", render.answer_text))
    images.prepare(front, "question")
    images.prepare(back, "back")
    mappings = field_mappings if isinstance(field_mappings, dict) else {}
    if notetype["type"] == MODEL_STD and result.note_type == "1云深成语【加密】+" and result.template == "云深":
        return _yunshen_context(result, front, back, dict(card.note().items()), mappings.get(result.note_type, NO_MAPPING))
    question = plain_text(front)
    result = replace(result, question=question)
    if has_media(front, ignore_images=True) or _audio(render.question_av_tags) or AUDIO_MARKER.search(question_html):
        return replace(result, reason="media_required")
    enhanced = False
    question_tree = front
    if notetype["type"] == MODEL_CLOZE:
        fields = dict(card.note().items())
        enhanced = _enhanced_cloze_template(notetype, template, fields)
        if enhanced:
            if reason := _enhanced_cloze_content_error(fields["Content"], result.ord + 1):
                return replace(result, reason=reason)
            preview = _preview_typed_cloze(card, notetype, template, "Content")
            images.prepare(preview, "question")
            _remove_empty_cloze_masks(preview, result.ord + 1)
            if has_media(preview, ignore_images=True) or AUDIO_MARKER.search(fields["Content"]):
                return replace(result, reason="media_required")
            question_tree = preview
            question = _enhanced_cloze_question(preview)
            result = replace(result, question=question)
    if has_media(question_tree) and not plain_text(question_tree, omit_clozes=True):
        return replace(result, reason="media_required")
    if not question:
        return replace(result, reason="ambiguous_answer")

    targets: tuple[str, ...] = ()
    context = ""
    if notetype["type"] == MODEL_CLOZE:
        targets, context = extract_cloze_targets(preview if enhanced else front, result.ord + 1, images.prepare)
        if enhanced:
            # Other ordinals are masked by the known template's default behavior.
            context = ""
        has_cloze_mask = any("data-cloze" in node.attrs for node in elements(front))
        if not enhanced and not has_cloze_mask and TYPE_ANSWER.search(question_html):
            prefix, field = _typed_field(question_html, dict(card.note().items()))
            if prefix == "cloze" and field:
                preview = _preview_typed_cloze(card, notetype, template, field)
                images.prepare(preview, "question")
                targets, context = extract_cloze_targets(preview, result.ord + 1, images.prepare)
    else:
        marked = [node for node in elements(back) if ANSWER_MARKER in node.attrs]
        if marked:
            if not any(has_media(node) for node in marked):
                targets = tuple(plain_text(node) for node in marked)
        elif TYPE_ANSWER.search(question_html):
            fields = dict(card.note().items())
            prefix, field = _typed_field(question_html, fields)
            if prefix != "cloze" and field:
                targets = (_field_text(fields[field], images, "target"),)
        else:
            fields = dict(card.note().items())
            if (result.note_type == "问答@冰" and result.template == "问答题-Basic"
                    and "答案" in fields and fields.get("问题")
                    and all(EMPTY_FIELD.fullmatch(raw.replace("&nbsp;", " "))
                            for name, raw in fields.items() if name != "问题")
                    and not (_has_interaction(front) or _has_interaction(back)
                             or _audio(render.answer_av_tags) or has_media(back, ignore_images=True))):
                source = _field_text(fields["问题"], images)
                if source and _visible_text(source, question):
                    return replace(result, question="请用自己的话概括这条笔记的核心意思。",
                                   targets=(source,), supported=True, retelling=True)
            targets, context, reason = _standard_target(
                front, back, template, notetype["tmpls"], fields, question,
                mappings.get(result.note_type, NO_MAPPING),
                _audio(render.answer_av_tags) or bool(AUDIO_MARKER.search(render.answer_text)), images,
            )
            if reason:
                return replace(result, reason=reason)

    if not targets or not all(targets):
        return replace(result, reason="ambiguous_answer")

    supplementary = () if enhanced else (
        plain_text(node) for node in elements(back) if CONTEXT_MARKER in node.attrs
    )
    context = "\n".join(dict.fromkeys(
        line for value in (context, *supplementary) for line in value.splitlines() if line
    ))
    return replace(result, targets=targets, context=context, supported=True,
                   original_cloze=notetype["type"] == MODEL_CLOZE)


def extract_card_context(card: "Card", field_mappings: dict | None = None) -> CardContext:
    """Read the active card on Anki's collection thread before starting network work."""
    result = CardContext(card_id=card.id, note_id=card.nid, ord=card.ord)
    try:
        images = _Images()
        return images.snapshot(_extract(card, result, field_mappings, images), card)
    except Exception:
        # A broken template or another add-on's rendering hook must not interrupt review.
        return replace(result, reason="card_context_error")
