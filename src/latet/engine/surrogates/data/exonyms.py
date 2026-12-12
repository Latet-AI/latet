"""The names of the towns a city's fake is drawn from in the other languages Latet speaks, where a town has one of its
own: a model that writes a fake in another language (`Lucques` for `Lucca`) leaves it where no restore finds it, and
the guard reports the place (``engine.guard``, reason `translated`).

The towns are those of ``names.ITALIAN_CITIES`` and ``names.ENGLISH_CITIES``, the lists ``generators.gen_city`` draws
from (``generators._town``). Each key is a town of them, casefolded; each value, its common names in English, Italian,
German, French and Spanish other than its own, casefolded. A town of the lists that every one of those languages calls
by its own name (Lecco, Asti, Bristol, Leeds, ...) has no entry; a town made from a family name (`Borgo Ferri`) has
none either.
"""

from collections.abc import Mapping

EXONYMS: Mapping[str, frozenset[str]] = {
    "cremona": frozenset({"crémone"}),  # French
    "lucca": frozenset({"lucques"}),  # French
    "pavia": frozenset({"pavie", "pavía"}),  # French, Spanish
}
