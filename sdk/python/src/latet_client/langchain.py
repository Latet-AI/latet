"""The LangChain extra (``pip install "latet-client[langchain]"``): :class:`LatetMasker`, a document transformer that
masks documents before they are indexed, and :func:`mask_runnable` and :func:`unmask_runnable`, runnables that mask a
question and restore an answer, for a chain or a node of a LangGraph graph.

    masked = LatetMasker(latet).transform_documents(documents)  # before indexing them
    # the model sees fakes, the person reads values
    chain = mask_runnable(latet) | model | StrOutputParser() | unmask_runnable(latet)

A chat model answers a message (``AIMessage``): ``StrOutputParser`` (``langchain_core.output_parsers``) gives its text,
and ``unmask_runnable`` takes the message too, and gives its text back restored. It also takes a mapping
``{"text": answer, "shown": masked prompt}``, the masked text the model was given as the unmask's ``shown`` (a text, a
prompt template's value or a message). ``unmask_runnable(latet, result=True)`` gives the whole ``UnmaskResult``.

Only a document's text is masked: its metadata is kept as it is, and holds ``latet_counts``, how many values of each
type were masked in the text."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal, overload

try:
    from langchain_core.documents import BaseDocumentTransformer, Document
    from langchain_core.messages import BaseMessage
    from langchain_core.prompt_values import PromptValue
    from langchain_core.runnables import Runnable, RunnableLambda
except ImportError as exc:  # pragma: no cover - the message is the point
    raise ImportError('latet_client.langchain needs LangChain\'s core: pip install "latet-client[langchain]"') from exc

from .client import AsyncLatet, Kind, Latet
from .errors import Blocked
from .results import MaskResult, UnmaskResult

__all__ = ["Blocked", "LatetMasker", "mask_runnable", "unmask_runnable"]

COUNTS = "latet_counts"  # the metadata a masked document gets


def _masked(results: Sequence[MaskResult]) -> list[str]:
    """The masked texts; ``Blocked`` for the first the server stopped."""
    texts = []
    for index, result in enumerate(results):
        if result.text is None:
            raise Blocked(index, result.blocked or "the server did not answer this text")
        texts.append(result.text)
    return texts


class LatetMasker(BaseDocumentTransformer):
    """Documents masked by a Latet server, for a pipeline that indexes them: the same value gets the same fake in every
    document, today and in a year, and the question that asks about it (``mask_runnable``) the same one.

    ``transform_documents`` returns copies with the masked text and ``metadata["latet_counts"]``, and leaves the
    documents it was given as they are. A document the server stopped raises :class:`Blocked` with its index and
    nothing is returned, so no document of that batch is indexed unmasked.

    ``client`` is a :class:`Latet` for ``transform_documents`` and ``atransform_documents`` (which then runs it in a
    thread), or an :class:`AsyncLatet` for ``atransform_documents`` alone. ``kind`` is ``prose`` for text people wrote,
    ``data`` for logs or records."""

    def __init__(self, client: Latet | AsyncLatet, *, kind: Kind = "prose") -> None:
        self.client = client
        self.kind: Kind = kind

    def transform_documents(self, documents: Sequence[Document], **kwargs: Any) -> Sequence[Document]:
        if not isinstance(self.client, Latet):
            raise TypeError("this masker has an AsyncLatet: use atransform_documents")
        results = self.client.mask([document.page_content for document in documents], kind=self.kind)
        return self._copies(documents, results)

    async def atransform_documents(self, documents: Sequence[Document], **kwargs: Any) -> Sequence[Document]:
        if not isinstance(self.client, AsyncLatet):
            return await super().atransform_documents(documents, **kwargs)  # the sync client, in a thread
        results = await self.client.mask([document.page_content for document in documents], kind=self.kind)
        return self._copies(documents, results)

    @staticmethod
    def _copies(documents: Sequence[Document], results: Sequence[MaskResult]) -> list[Document]:
        texts = _masked(results)
        return [
            document.model_copy(
                update={
                    "page_content": text,
                    "metadata": {**document.metadata, COUNTS: dict(result.counts)},
                }
            )
            for document, text, result in zip(documents, texts, results, strict=True)
        ]


def mask_runnable(client: Latet | AsyncLatet, *, kind: Kind = "prose") -> Runnable[str, str]:
    """A runnable from a text to the same text masked, for the question of a RAG chain. A text the server stopped
    raises :class:`Blocked`. With an :class:`AsyncLatet` it can only be awaited (``ainvoke``)."""
    if isinstance(client, AsyncLatet):

        async def amask(text: str) -> str:
            return _masked([await client.mask(text, kind=kind)])[0]

        return RunnableLambda(amask, name="latet_mask")

    def mask(text: str) -> str:
        return _masked([client.mask(text, kind=kind)])[0]

    return RunnableLambda(mask, name="latet_mask")


Answer = str | BaseMessage | Mapping[str, Any]  # what unmask_runnable takes: a model's answer, alone or with its shown
_NOT_A_TEXT = "unmask_runnable takes a message whose content is a text: put StrOutputParser() before it"
_WRONG = (
    'unmask_runnable takes a text, a chat model\'s message, or a mapping {"text": answer, "shown": the masked text the'
    " model was given (a text, a prompt template's value or a message), or None}"
)


def _text(answer: str | BaseMessage) -> str:
    """The text of a model's answer: a text as it is, a chat model's message (``AIMessage``) by its content, which must
    be a text (a message of several parts, an image's, raises TypeError)."""
    if isinstance(answer, BaseMessage):
        if not isinstance(answer.content, str):
            raise TypeError(_NOT_A_TEXT)
        return answer.content
    return answer


def _shown(shown: object) -> str | None:
    """A mapping's ``shown`` as the text the model was given: a text or None as it is, a prompt template's value
    (``PromptValue``) as ``to_string`` writes it (a chat prompt's messages each on a line of its own), a message by its
    content, which must be a text; anything else raises TypeError."""
    if shown is None or isinstance(shown, str):
        return shown
    if isinstance(shown, PromptValue):
        return shown.to_string()
    if isinstance(shown, BaseMessage):
        return _text(shown)
    raise TypeError(_WRONG)


def _asked(answer: Answer) -> tuple[str, str | None]:
    """The text of a model's answer and the masked text the model was given (``shown``): a text or a chat model's
    message alone has none; a mapping ``{"text": answer, "shown": masked text or None}`` gives both (its other keys are
    left; its shown as ``_shown`` reads it), and one without a text, or whose shown is none of those, raises
    TypeError."""
    if not isinstance(answer, Mapping):
        return _text(answer), None
    if "text" not in answer:
        raise TypeError(_WRONG)
    return _text(answer["text"]), _shown(answer.get("shown"))


@overload
def unmask_runnable(client: Latet | AsyncLatet, *, result: Literal[False] = ...) -> Runnable[Answer, str]: ...
@overload
def unmask_runnable(client: Latet | AsyncLatet, *, result: Literal[True]) -> Runnable[Answer, UnmaskResult]: ...
@overload
def unmask_runnable(
    client: Latet | AsyncLatet, *, result: bool
) -> Runnable[Answer, str] | Runnable[Answer, UnmaskResult]: ...
def unmask_runnable(
    client: Latet | AsyncLatet, *, result: bool = False
) -> Runnable[Answer, str] | Runnable[Answer, UnmaskResult]:
    """A runnable from a text to the same text with every fake of the API key's vault replaced by its value, for the
    answer of a model that was shown fakes: a text, or a chat model's message, whose text it gives back restored; or a
    mapping ``{"text": answer, "shown": what the model was given}``, which puts the fakes of ``shown`` in scope (see
    :meth:`Latet.unmask`): a text, a prompt template's value (``PromptValue``, as ``to_string`` writes it) or a
    message. It gives the text alone; with ``result=True``, the whole :class:`UnmaskResult` (``unrestored``,
    ``shown_mismatch``, ``restored_parts``), for a chain that looks where a fake may still be before the answer goes
    on. With an :class:`AsyncLatet` it can only be awaited (``ainvoke``)."""
    if isinstance(client, AsyncLatet):

        async def aunmasked(answer: Answer) -> UnmaskResult:
            text, shown = _asked(answer)
            return await client.unmask(text, shown=shown)

        async def aunmask(answer: Answer) -> str:
            return (await aunmasked(answer)).text

        if result:
            return RunnableLambda(aunmasked, name="latet_unmask")
        return RunnableLambda(aunmask, name="latet_unmask")

    def unmasked(answer: Answer) -> UnmaskResult:
        text, shown = _asked(answer)
        return client.unmask(text, shown=shown)

    def unmask(answer: Answer) -> str:
        return unmasked(answer).text

    if result:
        return RunnableLambda(unmasked, name="latet_unmask")
    return RunnableLambda(unmask, name="latet_unmask")
