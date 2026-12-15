from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CardContext:
    """A text-only snapshot of the current card for grading."""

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
