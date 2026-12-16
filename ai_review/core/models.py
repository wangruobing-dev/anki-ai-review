from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class CardContext:
    """A snapshot of the current card for grading."""

    card_id: int
    note_id: int
    ord: int
    question: str = ""
    targets: tuple[str, ...] = ()
    context: str = ""
    supported: bool = False
    reason: str = ""
    note_type: str = ""
    template: str = ""
    deck: str = ""
    tags: tuple[str, ...] = ()
    images: tuple[tuple[str, str], ...] = field(default=(), repr=False)
    retelling: bool = False
    original_cloze: bool = False
    media_dir: str = field(default="", repr=False)
