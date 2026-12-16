"""Read text and active cloze markers from Anki's rendered template HTML."""

from dataclasses import dataclass, field
from html.parser import HTMLParser
import re
from typing import Iterator
from urllib.parse import urlsplit


VOID_TAGS = frozenset("area base br col embed hr img input link meta param source track wbr".split())
BLOCK_TAGS = frozenset(
    "address article blockquote br dd div dl dt h1 h2 h3 h4 h5 h6 hr li ol p pre section "
    "table tbody td th tr ul".split()
)
HIDDEN_TAGS = frozenset({"head", "script", "style", "template", "noscript"})
MEDIA_TAGS = frozenset({"audio", "canvas", "embed", "iframe", "img", "object", "svg", "video"})
HIDDEN_STYLE = re.compile(
    r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\s*(?:!important\s*)?(?:;|$)",
    re.IGNORECASE,
)
OBSIDIAN_URI = re.compile(r"obsidian://[^\s<>]+", re.IGNORECASE)
AUDIO_MARKER = re.compile(r"\[sound:[^\]]+\]|\[anki:play:[^\]]+\]", re.IGNORECASE)


@dataclass(slots=True)
class Element:
    tag: str = ""
    attrs: dict[str, str] = field(default_factory=dict)
    children: list["Element | str"] = field(default_factory=list)

    @property
    def classes(self) -> set[str]:
        return set(self.attrs.get("class", "").split())

    @property
    def hidden(self) -> bool:
        return (
            self.tag in HIDDEN_TAGS
            or "hidden" in self.attrs
            or bool(HIDDEN_STYLE.search(self.attrs.get("style", "")))
        )


class _RenderedHTML(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Element()
        self.stack = [self.root]

    def _append(self, tag: str, attrs: list[tuple[str, str | None]]) -> Element:
        node = Element(tag, {key: value or "" for key, value in attrs})
        self.stack[-1].children.append(node)
        return node

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = self._append(tag, attrs)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._append(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(data)


def rendered_html(source: str) -> Element:
    parser = _RenderedHTML()
    parser.feed(source)
    parser.close()
    return parser.root


def elements(root: Element, *, include_hidden: bool = False) -> Iterator[Element]:
    pending = [root]
    while pending:
        node = pending.pop()
        if include_hidden or not node.hidden:
            yield node
            pending.extend(child for child in reversed(node.children) if isinstance(child, Element))


def is_obsidian_link(node: Element) -> bool:
    if node.tag != "a":
        return False
    href = node.attrs.get("href", "").strip()
    try:
        link = urlsplit(href)
        if link.scheme == "obsidian" or link.hostname in {"obsidian.md", "publish.obsidian.md"}:
            return True
    except ValueError:
        pass
    # A template can use a dynamic href or route through a generic redirect.
    label = " ".join(plain_text(Element(children=node.children), omit_obsidian_links=False).casefold().split())
    return label in {"\u8fd4\u56de obsidian \u539f\u6587", "\u5728 obsidian \u4e2d\u6253\u5f00", "open in obsidian"}


def plain_text(
    root: Element, *, mask_clozes: bool = False, omit_clozes: bool = False,
    omit_obsidian_links: bool = True,
) -> str:
    def pieces(node: Element | str) -> Iterator[str]:
        if isinstance(node, str):
            yield node
            return
        if node.hidden or node.tag in MEDIA_TAGS or (omit_obsidian_links and is_obsidian_link(node)):
            return
        if (omit_clozes or mask_clozes) and (_is_mask(node) or _is_inactive_cloze(node)):
            if not omit_clozes:
                yield " […] "
            return
        if node.tag in BLOCK_TAGS:
            yield "\n"
        for child in node.children:
            yield from pieces(child)
        if node.tag in BLOCK_TAGS:
            yield "\n"

    text = AUDIO_MARKER.sub("", "".join(pieces(root)))
    if omit_obsidian_links:
        text = OBSIDIAN_URI.sub("", text)
    return "\n".join(line for line in (" ".join(line.split()) for line in text.splitlines()) if line)


def has_media(root: Element, *, ignore_images: bool = False) -> bool:
    def visible_media(node: Element) -> bool:
        if node.hidden or is_obsidian_link(node):
            return False
        if "data-shape" in node.attrs or (node.tag in MEDIA_TAGS and not (ignore_images and node.tag == "img")):
            return True
        return any(visible_media(child) for child in node.children if isinstance(child, Element))

    return visible_media(root)


def _is_mask(node: Element) -> bool:
    return node.tag == "span" and "cloze" in node.classes and "data-cloze" in node.attrs


def _is_inactive_cloze(node: Element) -> bool:
    return node.tag == "span" and "cloze-inactive" in node.classes and "data-ordinal" in node.attrs


def extract_cloze_targets(question: Element, ordinal: int, prepare_images=None) -> tuple[tuple[str, ...], str]:
    """Return one answer per native front-side mask and visible inactive context."""
    targets: list[str] = []
    context: list[str] = []

    def collect(root: Element) -> bool:
        for node in elements(root):
            if _is_inactive_cloze(node):
                context.append(plain_text(node))
            if not _is_mask(node) or str(ordinal) not in node.attrs.get("data-ordinal", "").split(","):
                continue
            payload = node.attrs["data-cloze"]
            answer = rendered_html(payload)
            if prepare_images:
                prepare_images(answer, "target")
            if has_media(answer) or AUDIO_MARKER.search(payload):
                return False
            target = plain_text(answer, mask_clozes=True)
            if target.replace("[…]", "").strip():
                targets.append(target)
            elif not any(_is_mask(child) for child in elements(answer)):
                return False
            if not collect(answer):
                return False
        return True

    if not collect(question):
        return (), ""
    return tuple(targets), "\n".join(dict.fromkeys(filter(None, context)))
