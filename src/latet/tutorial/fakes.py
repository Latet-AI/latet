"""The fakes the tutorial shows for its demo people and their e-mail addresses: plain, common names, the same at every
run and at every Start over, chosen here rather than drawn from Latet's lists of thousands, whose names a reader may
find odd in a first look at Latet (the owner's decision of 2026-12-11). Every other value of the sandbox, and every
value anywhere else, gets the fake its generator draws. An address keeps its domain's fake as drawn (the domain is a
value of its own), and one written out (`daniel dot okafor at ...`) gets its fake written out too.

The sandbox's vault tries these first (``Vault.chosen``), and refuses one as it refuses a drawn fake (another value's,
or in the text), then draws as everywhere."""

from __future__ import annotations

from typing import Final

from latet.engine.surrogates.generators import written_email

# The chapters' people (`live`: the customer you mask by hand, whole or a part of her name; `llm`: the patient the
# Tutorial Reviewer finds), each with a plain name; a part of a name gets the same part.
PEOPLE: Final[dict[str, str]] = {
    "Emily Carter": "Laura Bennett",
    "Emily": "Laura",
    "Carter": "Bennett",
    "Daniel Okafor": "Thomas Reed",
}
# The chapters' e-mail addresses, each with the mailbox its fake has (its domain: the domain's fake).
MAILBOXES: Final[dict[str, str]] = {
    "james.wilson@acme.com": "anna.walsh",  # basics
    "emily.carter@acme.com": "laura.bennett",  # live: as her name
    "daniel.okafor@stmarys-health.org": "thomas.reed",  # llm, written out: as his name
    "sarah.jones@acme.com": "rachel.morris",  # settings
    "david.brown@acme.com": "peter.collins",
    "mary.johnson@acme.com": "helen.foster",  # data
    "james.smith@acme.com": "steven.taylor",
    "linda.brown@acme.com": "karen.mitchell",
    "kevin.hughes@acme.com": "paul.richards",
    "susan.clark@acme.com": "julia.howard",
    "amelia.hughes@acme.com": "claire.dawson",  # images
}


def chosen(etype: str, original: str, domain_surrogate: str | None) -> str | None:
    """The fake the tutorial shows for ``original``, a value of type ``etype`` (``domain_surrogate``: its address's
    domain's fake), or None: drawn as everywhere (``Vault.chosen``)."""
    if etype == "PERSON":
        return PEOPLE.get(original)
    if etype != "EMAIL":
        return None
    written = written_email(original)
    address = written.address if written is not None else original
    mailbox = MAILBOXES.get(address.lower())
    if mailbox is None:
        return None
    fake = f"{mailbox}@{domain_surrogate or address.rpartition('@')[2]}"
    return written.write(fake) if written is not None else fake
