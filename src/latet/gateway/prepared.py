"""A request as Latet prepared it (``Mediator.prepare``, ``Mediator.mask_ws_frame``): how it leaves, what was
masked or found in it, why it was refused, and what its decision and its record are made of; and a company's
approval of its texts, taken once it leaves (``DeciderApproval``)."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import InitVar, dataclass, field
from itertools import chain
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from latet.engine.session import Session
from latet.engine.types import Replacement, SlotKind
from latet.engine.verifier import Leak
from latet.gateway import body_selectors
from latet.gateway.approvals import Batch
from latet.gateway.body_coverage import BodyFreeze, BodyProof, ContentEpoch, Ledger, UnknownMembers
from latet.gateway.coverage import EnvelopeRefused
from latet.gateway.frozen import FrozenText, freeze_text
from latet.gateway.lease import ExchangeLease
from latet.gateway.new_parts import NewPart, waiting
from latet.gateway.provenance import ECHO_RULE, EchoCheck
from latet.gateway.recorder import (
    EncodedImage,
    _Block,
    _Image,
    build_record_blocks,
    build_record_images,
    record_positions,
)
from latet.gateway.routes import Upstream
from latet.protocols.base import BodyScan, JsonRef, NumberRef, SlotRef, dumps_compact
from latet.protocols.rewrite import Checked, RestoreContext
from latet.vision.masking import WITHHELD, ImageWork

if TYPE_CHECKING:
    from latet.gateway.mediate import Ahead, LiveItem, Masked, ReviewItem

_NO_RECORD_POSITIONS: Mapping[tuple[int, Any], tuple[int, ...]] = MappingProxyType({})


@dataclass(frozen=True, slots=True, repr=False)
class DeciderApproval:
    """A decider of the company's approval of a request's texts (Latet Enterprise), to take in its conversation once the
    request leaves (``Mediator.approval_given``): its batch, its texts, and the texts as the request carries them.
    Printed, it shows its type alone: it holds those texts."""

    batch: Batch
    items: tuple[LiveItem, ...]
    sent: tuple[str, ...]


@dataclass(slots=True, repr=False)
class Prepared:
    """A request as Latet prepared it, up to its decision and the record of its exchange. Printed, it shows its type
    alone: it holds the client's body as it came where Latet only checks it, its parsed JSON and its texts as the client
    sent them."""

    mode: str
    protocol: str | None
    body: bytes
    session: Session | None = None
    leaks: list[Leak] = field(default_factory=list)
    uninspected: list[str] = field(default_factory=list)
    masked_count: int = 0
    degraded: list[str] = field(default_factory=list)
    block_reason: str | None = None
    stream: bool = False
    model: str | None = None
    # For the dashboard: the parsed body and its slots, each with the replacements made in it and
    # whether their offsets are exact (False: found again in the masked text when recording).
    document: Any = None
    pending: list[tuple[SlotRef, list[Replacement], bool]] = field(default_factory=list)
    review: bool = False  # Claude Code's auto mode reviewer
    off: bool = False  # Latet is off in its project: refused, never sent
    # The project whose rules it was decided by and how it came: ``trusted`` (a binding Latet made) or ``claimed`` (what
    # the request said, whose rules only add protection; it binds no conversation). For the dashboard.
    project: str | None = None
    binding: str | None = None
    # The folders of its route's project exceptions that name the project Latet trusts it to be in
    # (``request_policy.trusted_folders``), compared as it was prepared, in its worker, never on the event loop.
    excepted: frozenset[str] = frozenset()
    # The body selectors of the exceptions its project allows (``request_policy.ProfileGrants.chosen``), read again by
    # its final check (``_check``) as by its first: what an undeclared member of its body may be admitted by.
    body_grants: Any = field(default=None, repr=False)
    withheld: int = 0  # tool outputs the dump guard withheld, the first time they were sent
    history: bool = False  # Claude Code: the values in clear are in history Latet never masked
    reviews: list[ReviewItem] = field(default_factory=list)  # texts for the local reviewer
    masked: list[Masked] = field(default_factory=list)  # each slot as masked, with its original
    # Tools that ran outside this computer with stand-ins in their input (first seen in this request),
    # and those inputs, for the dashboard.
    outbound: list[str] = field(default_factory=list)
    outbound_slots: list[SlotRef] = field(default_factory=list)
    # The numbers the last step hid in the tool calls the model wrote as objects (``_step_numbers``), each with the
    # number as it leaves and what was hidden in it: a text of the request's record each, at its place (the dashboard
    # lists them, as it lists those a call's JSON text holds).
    number_blocks: list[tuple[NumberRef, str, tuple[Replacement, ...]]] = field(default_factory=list)
    encoding: str | None = None  # the body's content-encoding, to encode it again after a review
    shape: str | None = None  # a cloud's model call (Bedrock, Vertex): checked, never rewritten
    bypass: bool = False  # a Claude Code session whose requests do not go through Latet
    images: list[ImageWork] = field(default_factory=list)  # the images read: masked, clean or withheld
    # What its conversation's vault holds for its answer (``Engine.hold``, which ``_mask_slots`` asks once it has
    # masked, through the lease that owns the handle it returns): released once, by whoever ends the exchange, and only
    # for a request that held.
    lease: ExchangeLease | None = None
    # The ids of the entities masked for the first time in it: those of its texts new to its conversation (``Call.new``,
    # and the values the Live Reviewer had masked in it), never those of the history it sends again as it left. What
    # its answer restores a `DATA` number by value for, in a tool call's arguments.
    current: frozenset[str] = frozenset()
    # Whether the tool calls of its answer put numbers back: through the gateway, yes, but for a request that asks for
    # its calls' arguments streamed in pieces (Gemini's ``streamFunctionCallArguments``); False for one Latet does not
    # rewrite.
    numbers_back: bool = False
    # Its texts kept as they leave (``Call.ahead``): read by the last step of masking once it has left
    # (``Mediator.left``, ``read_next``), as the next request that sends them again reads them, while the model answers.
    ahead: tuple[Ahead, ...] = field(default=(), repr=False)
    # What its answer was restored with (``Mediator.restore_context``): the recorder reads its answer by the same, and
    # finds what the client got whatever the conversation learnt or judged meanwhile.
    restored_by: RestoreContext | None = field(default=None, repr=False)
    # Whether its answer is of a content type Latet does not read, passed on as it came under the rule "report": its
    # first byte flags it `not-checked` (``Forwarder``, ``RestoreContext.unread``); an empty answer is not flagged.
    unread_answer: bool = False
    # Each block of its answer as the guard read it once restored (``rewrite.Checked``), in order: the places where a
    # fake of its conversation may still be, which the report on the exchange reads.
    checked: list[Checked] = field(default_factory=list, repr=False)
    # The local reviewer or you changed it after it was masked (a text masked again, an image withheld or covered): it
    # leaves written anew from ``document``, a WebSocket turn as a body is.
    amended: bool = False
    # Claude Code's: what its answer's model writes is read as the answer passes (``Mediator.read_written``).
    claude_code: bool = False
    # What it was when its request's decision was made (``outcome.finalize``, once, after its last change): set there
    # alone. Any change made to it afterwards (a reviewer's, a late writer's) means that decision sends nothing.
    sealed: object | None = None
    authority: Any = field(default=None, repr=False)
    route_authority: Any = field(default=None, repr=False)
    control_target: str | None = field(default=None, repr=False)
    control_current: Callable[[], bool] | None = field(default=None, repr=False)
    protected_unavailable: bool = False
    protected_current: Callable[[], Awaitable[bool]] | None = field(default=None, repr=False)
    # What its launch was decided as (``launch_authority.LAUNCH_CATEGORIES``), for the history and the dashboard.
    launch: str | None = None
    # Immutable, checked-only envelope values. Never pending/body slots and never recorded as conversation text.
    envelope_checked: tuple[str, ...] = field(default=(), repr=False)
    body_checked: tuple[str, ...] = field(default=(), repr=False)
    # How it read a member no request profile declares (``Mediator.unknown_members``, refined by its project): by the
    # new rule, held for a person's approval, or refused. Its decision is made under that mode's rules
    # (``outcome.policy_for``). Read once, as it was prepared, never from the request.
    unknown_members: UnknownMembers = "check"
    # The texts the new rule read of those members as it leaves (``BodyInspection.new_members``, its final check's): a
    # request Latet rewrote records them as left with its slots' (``record_left``). Never checked-only texts.
    body_new_members: tuple[str, ...] = field(default=(), repr=False)
    # Their values as their fields (``BodyInspection.new_member_fields``), read by the final check with field rules and
    # recorded as left with them; and how the request was refused before the new rule (``new_member_refusal``), what
    # refuses it where the final check cannot read its new members in time.
    body_new_member_fields: tuple[str, ...] = field(default=(), repr=False)
    body_new_member_refusal: tuple[str, bool] | None = field(default=None, repr=False)
    body_semantic: tuple[str, ...] = field(default=(), repr=False)
    body_metadata: tuple[str, ...] = field(default=(), repr=False)
    body_rules: tuple[str, ...] = ()
    opaque_required: bool = field(default=False, init=False, repr=False)
    body_authority: tuple[str, ...] = ()
    body_input: bytes | str = field(default=b"", repr=False)
    body_ledger: Ledger | None = field(default=None, repr=False)
    body_upstream: Upstream | None = field(default=None, repr=False)
    # A Gemini cache's creation, whose model the GenAI SDK names as models/{id}.
    body_cache_create: bool = field(default=False, repr=False)
    opaque_check: EchoCheck | None = field(default=None, repr=False)
    body_scan: BodyScan | None = field(default=None, repr=False)
    body_structure: BodyFreeze | None = field(default=None, repr=False)
    # The shape its ledger last accounted (``inspect_body``'s ``accounted``): the final check accounts again only a body
    # whose shape changed since. Worker-owned, as the ledger is.
    body_shape: BodyFreeze | None = field(default=None, repr=False, compare=False)
    body_epoch: ContentEpoch | None = field(default=None, repr=False)
    body_verified_token: object | None = field(default=None, repr=False)
    body_verified: bool = False
    body_verified_payload: bytes | None = field(default=None, repr=False)
    frame_verified_payload: str | None = field(default=None, repr=False)
    body_proof: BodyProof | None = field(default=None, init=False, repr=False)
    envelope_refusal: str | None = None  # explicit safe category, independent of agent-facing wording
    # The envelope's open list (``request_profiles.Admission.open``): the headers it let through at the envelope that
    # this request was prepared with, by name; and, on a request Latet rewrites, the refusal the first of them had
    # without it, which its forwarder answers (its name to the agent alone), nothing of the request masked or learnt.
    envelope_open: tuple[str, ...] = field(default=(), repr=False)
    open_refusal: EnvelopeRefused | None = field(default=None, repr=False)
    # What it carries that Latet does not know yet (``new_parts.NewPart``), each once, in reading order: its envelope's
    # (``envelope_parts``: a new model in its path, ``request_profiles.Admission.new_parts``), then its body's as it
    # leaves (its final check's reading: ``BodyInspection.new_parts``; a cancel frame's new response id). Each read with
    # every detector; its decision blocks it while one waits for a person's approval (``outcome.finalize``). Its
    # envelope's from its construction on (``__post_init__``), so that a path that never carries its body's still
    # holds them (fails closed); set whole by ``carry``. The client's text: never in its repr.
    new_parts: tuple[NewPart, ...] = field(default=(), repr=False)
    envelope_parts: tuple[NewPart, ...] = field(default=(), repr=False)
    # Of its parts that wait under its way, those approvals admitted before its reviewers were asked (by
    # ``NewParts.admission``'s reading, each by ``NewPart.key``): set on the event loop by its sender, so that a request
    # every part of which is approved is read by its reviewers as any other (``waiting``), and one any part of which
    # still waits is shown to none. Empty until then.
    parts_admitted: frozenset[tuple[str, str, str, str, str]] = field(default=frozenset(), repr=False)
    # The IDs and cache keys as its body sent them, by part (``BodyInspection.part_examples``): what a card's example
    # is cut from where it waits (``CardBook.blocked``), and dropped by its sender once its decision is made. The
    # client's text: never in its repr.
    part_examples: dict[tuple[str, str, str, str, str], str] = field(default_factory=dict, repr=False, compare=False)
    # Whether the approvals its decision used are still in force as they are held now (its sender's, vetted again as
    # it leaves: ``outcome.sendable``), None for a decision that used none.
    parts_current: Callable[[], bool] | None = field(default=None, repr=False, compare=False)
    # A request Latet only checks whose texts were not kept as sent by its check because parts of it waited: the
    # conversation's scope they are kept in once it leaves (``Mediator.left``), its new members' texts never.
    record_scope: str | None = field(default=None, repr=False, compare=False)
    # The request profile its WebSocket's handshake was admitted by (a turn's), which its words are told by when it
    # waits (``profile_ids.agent_label``). A request over HTTP has its envelope proof's.
    profile: str | None = None
    # A decider of the company's approval of its texts (Latet Enterprise, ``live_prepared``), not taken yet: taken in
    # its conversation once it leaves (``Mediator.approval_given``), never before.
    decider_approval: DeciderApproval | None = field(default=None, repr=False, compare=False)
    # Declared removable body members taken out before the send (Codex's client_metadata), by name.
    body_removed: tuple[str, ...] = ()
    # A worker construction index for selected occurrence ordinals. Discarded once immutable blocks/images own
    # their selected ordinals; the finishing event loop shares those tuples directly.
    record_positions: Mapping[tuple[int, Any], tuple[int, ...]] = field(init=False, repr=False, compare=False)
    # An edited refusal's logical JSON, only when the unsent original bytes no longer describe its arena.
    record_body: bytes | str | None = field(default=None, init=False, repr=False, compare=False)
    record_error: str | None = field(default=None, init=False, repr=False, compare=False)

    # Worker-owned representations. Only JsonRef subtrees retain container checks, private to this arena;
    # decisions and snapshots share their immutable strings alone.
    freeze_generation: object = field(default_factory=object, init=False, repr=False, compare=False)
    frozen_slots: tuple[SlotRef, ...] = field(default=(), init=False, repr=False, compare=False)
    frozen_texts: tuple[str, ...] = field(default=(), init=False, repr=False, compare=False)
    frozen_outbound: tuple[str, ...] = field(default=(), init=False, repr=False, compare=False)
    frozen_json: dict[int, FrozenText] = field(default_factory=dict, init=False, repr=False, compare=False)
    frozen_image_data: tuple[tuple[object, str, str | EncodedImage | None], ...] = field(
        default=(), init=False, repr=False, compare=False
    )
    record_blocks: tuple[_Block, ...] = field(default=(), init=False, repr=False, compare=False)
    record_images: tuple[_Image, ...] = field(default=(), init=False, repr=False, compare=False)
    # A WS frame's exact final representation, set/refreshed in the worker. None for an HTTP arena.
    frame_payload: str | None = field(default=None, init=False, repr=False, compare=False)
    # Whether a request exception may apply to its body at all: never a WebSocket frame's, which an unknown member's
    # refusal then says (``BodyRefused``).
    body_excepted: bool = field(default=True, init=False, repr=False, compare=False)
    frame_body: bytes | None = field(default=None, init=False, repr=False, compare=False)
    frame_count: int | None = field(default=None, init=False, repr=False, compare=False)
    frame_compact: bool = field(default=False, init=False, repr=False, compare=False)
    # Built by a worker that refreshes its recording itself once its final check is done, on every way out
    # (``_mark_outbound``, ``mask_ws_frame``, ``discard_unadmitted_content``): not refreshed as it is built too.
    recorded_later: InitVar[bool] = False

    def passed_unread(self) -> None:
        """A byte of its answer passed on as it came (``Forwarder``): where Latet does not read its content type
        (``unread_answer``), the answer is `not-checked`, once (``RestoreContext.unread``); an empty one never is."""
        if self.unread_answer:
            self.unread_answer = False
            if self.restored_by is not None:
                self.restored_by.unread()

    def carry(
        self, parts: Sequence[NewPart], examples: Mapping[tuple[str, str, str, str, str], str] | None = None
    ) -> None:
        """``parts``, what its body carries that Latet does not know yet as it leaves, after its envelope's: its
        ``new_parts``; ``examples``, its IDs and cache keys as sent, by part. A new model among them is recorded by its
        category alone: the name the client chose is no longer the model it is recorded with."""
        self.new_parts = (*self.envelope_parts, *parts)
        self.part_examples = dict(examples or {})
        if any(part.kind == "model" for part in self.new_parts):
            self.model = None

    def waiting(self) -> tuple[NewPart, ...]:
        """Its parts that wait for a person's approval under its way (``new_parts.waiting``) and that no approval
        admitted before its reviewers were asked (``parts_admitted``): while any does, its decision blocks it, and no
        reviewer is asked about it first."""
        return tuple(
            part for part in waiting(self.unknown_members, self.new_parts) if part.key() not in self.parts_admitted
        )

    def discard_unadmitted_content(self, reason: str, code: str | None = None) -> None:
        """Keep the exchange's categorical refusal and its release owner."""
        self.block_reason = reason
        self.envelope_refusal = code
        self.body = self.body_input = b""
        self.document = None
        self.model = None
        self.pending = []
        self.masked = []
        self.reviews = []
        self.outbound = []
        self.outbound_slots = []
        self.number_blocks = []
        self.images = []
        self.body_scan = self.body_ledger = self.body_structure = self.body_shape = None
        self.body_checked = self.body_semantic = self.body_metadata = self.body_new_members = ()
        self.body_new_member_fields = ()
        self.body_new_member_refusal = None
        self.part_examples = {}
        self.body_rules = self.body_authority = ()
        self.leaks = []
        self.close_receipt()
        self.opaque_check = None
        self.body_proof = None
        self.body_verified = False
        self.body_verified_payload = None
        self.frame_payload = self.frame_verified_payload = None
        self.frame_body = None
        self.refresh_recording()

    def __post_init__(self, recorded_later: bool) -> None:
        if self.envelope_parts and not self.new_parts:  # a new model in its path waits even if nothing carries more
            self.new_parts = self.envelope_parts
        if any(part.kind == "model" for part in self.new_parts):  # recorded by its category alone, as ``carry`` does
            self.model = None
        if not recorded_later:
            self.refresh_recording(logical=bool(self.block_reason and any(w.state == WITHHELD for w in self.images)))

    def refresh_recording(self, *, logical: bool = False, serialized: bytes | None = None) -> None:
        """Refresh selected occurrence identities after a worker changes the document or its references. Production
        document constructors and all calls here run in workers; recording an exchange never walks its arena.
        Failure loses the record alone, latched by its type without retaining an exception or its traceback."""
        self.freeze_inputs()  # transport correctness is independent of recording allocation/failure
        if self.record_error is not None:
            return
        try:
            self._refresh_recording(logical=logical, serialized=serialized)
        except Exception as exc:
            self.record_positions = _NO_RECORD_POSITIONS
            self.record_body = None
            self.record_blocks = self.record_images = ()
            self.frozen_image_data = ()
            self.record_error = type(exc).__name__

    def _refresh_recording(self, *, logical: bool, serialized: bytes | None) -> None:
        needed = set()
        for slot in chain((slot for slot, _, _ in self.pending), self.outbound_slots):
            needed.add((id(slot.container), slot.key))
            given = slot.source_input if slot.kind == SlotKind.TOOL_RESULT else None
            if given is not None and isinstance(given[0], dict):
                needed.add((id(given[0]), given[1]))
        needed.update((id(work.ref.holder), work.ref.key) for work in self.images)
        needed.update((id(ref.container), ref.key) for ref, _, _ in self.number_blocks)
        self.record_positions = MappingProxyType(record_positions(self.document, needed))
        self.record_body = None
        if logical and self.document is not None:
            self.record_body = serialized if serialized is not None else dumps_compact(self.document)
        self._freeze_images()  # image recording allocation failures drop only the record
        self.record_blocks = build_record_blocks(self)
        self.record_images = build_record_images(self)
        # The immutable blocks/images now own the selected ordinal tuples; their construction map is redundant.
        self.record_positions = _NO_RECORD_POSITIONS

    def freeze_inputs(self) -> None:
        """Called only in preparation workers, after every edit, including exceptional reviewer exits."""
        if self.body_verified and (
            self.body is not self.body_verified_payload or self.frame_payload is not self.frame_verified_payload
        ):
            self.body_verified = False
            self.block_reason = (
                self.block_reason or "request bytes changed after the final check; send the request again"
            )
        previous = self.frozen_json
        frozen: dict[int, FrozenText] = {}

        def text_of(slot: SlotRef) -> str:
            if isinstance(slot, JsonRef):
                held = frozen.get(id(slot)) or freeze_text(slot, previous.get(id(slot)))
                frozen[id(slot)] = held
                return held.text
            value = slot.get()
            return value if isinstance(value, str) else ""

        self.frozen_slots = tuple(slot for slot, _, _ in self.pending)
        self.frozen_texts = tuple(text_of(slot) for slot in self.frozen_slots)
        self.frozen_outbound = tuple(text_of(slot) for slot in self.outbound_slots)
        self.frozen_json = frozen
        if self.frame_payload is not None and not self.block_reason:
            if self.amended and self.body is not self.frame_body:
                # Reviews already wrote the final body here. Decode only a newly written body, off the event loop.
                self.frame_payload = self.body.decode()
                self.frame_body, self.frame_compact = self.body, True
            elif self.frame_count != self.masked_count and not self.frame_compact:
                # The baseline relay rewrites on a count-only review too, even with no changed slot text.
                self.frame_payload = dumps_compact(self.document)
                self.frame_compact = True
            self.frame_count = self.masked_count
            self.frame_verified_payload = self.frame_payload
        self.freeze_generation = object()  # any later worker refresh invalidates an already minted seal
        self.body_proof = None
        self.opaque_required = ECHO_RULE in self.body_rules
        if self.body_structure is not None and not self.body_structure.unchanged():
            self.body_verified = False
            self.block_reason = (
                self.block_reason or "request body changed after the final check; send the request again"
            )
        if (
            self.body_epoch is not None
            and self.body_verified_token is not None
            and self.body_verified_token is not self.body_epoch.token
        ):
            self.body_verified = False
            self.block_reason = (
                self.block_reason or "request values changed after the final check; send the request again"
            )
        # The body revision its protocol is read by (``body_selectors.revision``): a protocol with none mints no proof.
        read_by = self.protocol
        known = read_by is not None and read_by in body_selectors.HISTORY
        profile = body_selectors.revision(read_by) if known and read_by is not None else None
        if self.body_verified and not self.block_reason and self.body_ledger is not None and profile is not None:
            self.body_proof = BodyProof(
                self.body_input,
                self.frame_payload if self.frame_payload is not None else self.body,
                self.freeze_generation,
                len(self.body_ledger.raw),
                len(self.body_ledger.active),
                self.body_ledger.retained,
                self.body_rules,
                self.body_checked,
                profile,
                self.body_verified_token,
                self.body_ledger.receipts,
                tuple(self.body_ledger.final[path][0] for path in self.body_ledger.active),
                self.body_authority,
            )

    def _freeze_images(self) -> None:
        """Freeze recording-only image carriers without making an extra canonical payload before review."""
        images = []
        for n, work in enumerate(self.images):
            raw = work.ref.holder.get(work.ref.key)
            old = self.frozen_image_data[n] if n < len(self.frozen_image_data) else None
            if work.state == WITHHELD:
                data = None
            elif (canonical := work.current_original) is not None:
                data = canonical
            elif work.ref.form == "base64":
                data = raw
            elif old is not None and old[0] is raw and old[1] == work.ref.form and old[2] is not None:
                data = old[2]
            else:
                if not isinstance(raw, str):
                    raise TypeError("an image carrier is not text")
                data = EncodedImage(raw, work.ref.form)
            images.append((raw, work.ref.form, data))
        self.frozen_image_data = tuple(images)

    def opaque_current(self) -> bool:
        """Constant-time receipt gate after any await, before the sealed request/frame is authorized."""
        check = self.opaque_check
        return not self.opaque_required or (
            check is not None and bool(check.found) and time.monotonic() < check.expires
        )

    def slots_unchanged(self) -> bool:
        """Its selected texts as frozen: the very slots, each holding the text frozen (a JSON document's nested objects
        too, never serialized again); its body's whole shape is not walked here (``freeze_inputs`` walks it, in the
        worker). What the event loop checks before a decision is sent (``outcome.sendable``), in the slots' count."""
        if len(self.pending) != len(self.frozen_slots):
            return False
        try:
            for (slot, _, _), held, text in zip(self.pending, self.frozen_slots, self.frozen_texts, strict=True):
                if slot is not held:
                    return False
                json_text = self.frozen_json.get(id(slot))
                if json_text is not None:
                    if not json_text.unchanged(slot):
                        return False
                elif slot.get() is not text:
                    return False
        except Exception:
            return False
        return True

    @property
    def held(self) -> bool:
        """Whether its conversation's vault held for its answer (a hold taken, released since or not)."""
        return self.lease is not None and self.lease.taken

    @property
    def hold(self) -> object | None:
        """The handle its lease holds (what the vault counted its hold in), None without one."""
        return self.lease.handle if self.lease is not None else None

    @property
    def released(self) -> bool:
        return self.lease is not None and self.lease.released

    def close_receipt(self) -> None:
        """Release the input evidence after its final send/refusal; capture keeps only the scope/hash interface."""
        if self.opaque_check is not None:
            self.opaque_check.close()
