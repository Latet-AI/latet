"""Core data types shared by detectors, masker, vault and rehydrators."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum, StrEnum


class EntityClass(IntEnum):
    """Broad family of a finding. Higher value wins when spans overlap."""

    STRUCT = 5  # strict data mode: any value of a table, JSON or key=value (masked in its structure only)
    NER = 10
    LLM = 15  # found by the local reviewer (best effort, like NER: it never blocks a request)
    PII = 20
    IDENTITY = 30
    CUSTOM = 40
    SECRET = 50


# The fewest letters and digits of a secret's fake that Latet draws itself (0.10.2). A secret shorter than this gets a
# fake with this many (``generators.gen_short_secret``): 0.10.0 gave it one of its own shape (four digits for `1234`,
# ten thousand strings), which a later text could hold by chance inside an id or a number, and which an unmask of the
# whole vault restored there.
SECRET_FAKE_SHORTEST = 12
# A secret's fake of this many characters or fewer is short (``vault.short_fake``): one 0.10.0 gave a short secret, of
# its shape (3 to 8 characters), kept for ever (R7), or one a recognizer of yours gives in its rule's shape. A
# conversation's restore puts it back as 0.10.0 did, inside a word too; an unmask of the whole vault, which reads every
# fake of the vault for every text, only where it stands as a whole word. A fake of 9 to 11 characters is as rare in a
# text by chance as a longer one, and is restored as one.
SHORT_FAKE_LONGEST = 8


class SlotKind(StrEnum):
    """Where a piece of text sits in a request; drives which detectors run."""

    SYSTEM = "system"
    USER_TEXT = "user_text"
    ASSISTANT_TEXT = "assistant_text"
    TOOL_INPUT = "tool_input"
    TOOL_RESULT = "tool_result"
    ATTACHMENT = "attachment"
    TOOL_DESCRIPTION = "tool_description"
    OUTBOUND_TOOL = "outbound_tool"  # the input of a tool that runs outside this computer, as the model wrote it
    IMAGE_TEXT = "image_text"  # the text read in an image of the request
    NEW_MEMBER = "new_member"  # a request member Latet has no rule for: read as a person's text, every class blocks
    OTHER = "other"

    @property
    def natural_language(self) -> bool:
        return self in (SlotKind.USER_TEXT, SlotKind.ASSISTANT_TEXT)


class Policy(StrEnum):
    MASK = "mask"  # reversible: surrogate out, original restored on the way back
    REDACT = "redact"  # one-way: a fixed marker out, never restored
    ALLOW = "allow"  # left as is (still reported)


@dataclass(frozen=True, slots=True)
class Span:
    """A detected sensitive range ``text[start:end]``."""

    start: int
    end: int
    etype: str  # e.g. "AWS_ACCESS_KEY", "EMAIL", "IT_FISCAL_CODE", "CUSTOM"
    eclass: EntityClass
    rule: str  # detector/rule id, for the dashboard
    score: float = 1.0
    # The value as it reads, where the text writes it in escapes (`Niccol%C3%B2`, found where they read as what they
    # stand for: ``escapes.decoded``); None: as it is written there. Never in a log line.
    value: str | None = field(default=None, repr=False)
    # Found by a field rule of another type in a field that a rule which did not apply types EMAIL: in a project, the
    # first rule for it of another layer, or your company's first (Latet Enterprise: ``FieldDetector``). Its addresses
    # bring their domains along as a value typed EMAIL's do (``Masker._brought``), whichever rule took the field.
    email_field: bool = False

    def __post_init__(self) -> None:
        if not 0 <= self.start < self.end:
            raise ValueError(f"invalid span {self.start}:{self.end}")

    @property
    def length(self) -> int:
        return self.end - self.start

    def of(self, text: str) -> str:
        """The value it found in ``text``: as it reads (``value``), or as ``text`` writes it."""
        return self.value if self.value is not None else text[self.start : self.end]


@dataclass(frozen=True, slots=True)
class Replacement:
    """One substitution made in a masked text."""

    start: int  # offsets in the ORIGINAL text
    end: int
    original: str = field(repr=False)  # never in a log line
    replacement: str
    etype: str
    eclass: EntityClass
    rule: str
    policy: Policy
    entity_id: str | None  # vault id when reversible


@dataclass(slots=True)
class MaskedText:
    text: str
    replacements: list[Replacement] = field(default_factory=list)
    # The vault's version its values were read at, where that was before its masking: a text of an applications call
    # read joined, answered by its part's reading (``Masker.joined``). None: read as it was masked.
    read_at: int | None = None

    @property
    def changed(self) -> bool:
        return bool(self.replacements)
