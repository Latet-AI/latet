"""Word lists for realistic surrogates: Italian and English names, towns and street words, fictional companies.

A fake person, user name, street or town is drawn from the lists of its original's language (``ITALIAN`` or
``ENGLISH``, which ``generators.language`` picks): an Italian name gets an Italian one, an English name an
English one, and an address keeps the shape of its country.
"""

import unicodedata
from dataclasses import dataclass

from latet.engine.surrogates.data.name_lists import (
    ENGLISH_FIRST_NAMES,
    ENGLISH_LAST_NAMES,
    ITALIAN_FIRST_NAMES,
    ITALIAN_LAST_NAMES,
)

FIRST_NAMES = ITALIAN_FIRST_NAMES + ENGLISH_FIRST_NAMES
LAST_NAMES = ITALIAN_LAST_NAMES + ENGLISH_LAST_NAMES

# Ordinary words of the five languages (English, Italian, German, French, Spanish) that are, or may be, a part of a
# person's name, casefolded: such a part of a fake is restored only inside the whole fake, never alone ("Gentile
# cliente" is a greeting, not Luca Gentile's surname), and a guard reports it alone only for a person in scope
# (``rehydrate.restores_for``, ``guard.leftovers``). An explicit list, no dictionary behind it. The lists drawn from
# since 0.18.0 (``name_lists``) need none of it: no name of theirs is one of these words, and no surname of theirs is a
# noun or an adjective of the five languages (the build leaves them out by Wikidata's lexemes and review:
# scripts/name_lists/dictionary_surnames.csv). The names below are those of the lists before 0.18.0, which the fakes
# kept in a vault since then still hold.
ORDINARY_WORDS = frozenset(
    {
        # The surnames of the lists before 0.18.0 that are a common noun or adjective of a dictionary of one of the five
        # languages, singular and plural alike. Italian ("vini rossi", "la costa", "effetto serra", "il conte", "carne
        # ai ferri", a drink: "martini"):
        *("barbieri", "bianchi", "bianco", "bruno", "caruso", "colombo", "conte", "conti", "coppola", "costa"),
        *("fabbri", "ferri", "fontana", "galli", "gallo", "gentile", "greco", "leone", "lombardi", "mancini"),
        *("marino", "martini", "moretti", "ricci", "romano", "rossi", "russo", "serra", "villa", "vitale"),
        # English ("the Green button", "a baker", the bird "martin", a wrestling hold "nelson"), German ("mit allen",
        # "die Moore", "der Turner") and French ("le carter"):
        *("allen", "baker", "brown", "carter", "green", "hall", "king", "lewis", "martin", "miller", "moore"),
        *("nelson", "smith", "turner", "walker", "white", "wright", "young"),
        # Their first names whose ordinary sense is common: Italian ("una risposta chiara", "la mia"), Spanish
        # ("en el marco de", "la camilla") and English ("grace", "a lily", "a jack").
        *("camilla", "chiara", "marco", "mia", "serena", "grace", "jack", "lily"),
        # Salutations and forms of address that a name may hold. English:
        *("dear", "dearest", "hello", "hey", "greetings", "sir", "madam", "miss", "mister", "lord", "lady", "dame"),
        *("doctor", "professor"),
        # Italian:
        *("caro", "cara", "cari", "care", "carissimo", "carissima", "carissimi", "carissime", "gentili"),
        *("gentilissimo", "gentilissima", "gentilissimi", "gentilissime", "egregio", "egregia", "egregi"),
        *("spettabile", "ciao", "salve", "buongiorno", "buonasera", "signore", "signora", "signori", "signorina"),
        *("illustre", "pregiatissimo", "pregiatissima", "pregiatissimi", "pregiatissime"),
        *("signor", "dottore", "dottoressa", "dottor", "professore", "professoressa", "don", "donna"),
        # German:
        *("lieber", "liebe", "liebes", "lieben", "sehr", "geehrter", "geehrte", "geehrten", "hallo", "herr", "herrn"),
        *("frau", "fräulein", "doktor", "guten"),
        # French:
        *("cher", "chère", "chers", "chères", "madame", "mademoiselle", "monsieur", "messieurs", "mesdames"),
        *("bonjour", "bonsoir", "salut", "docteur", "professeur"),
        # Spanish:
        *("querido", "querida", "queridos", "queridas", "estimado", "estimada", "estimados", "estimadas", "hola"),
        *("señor", "señora", "señores", "señorita", "doña", "doctora", "apreciado", "apreciada", "apreciados"),
        *("apreciadas", "distinguido", "distinguida", "distinguidos", "distinguidas", "buenos", "buenas"),
    }
)


def ordinary(word: str) -> bool:
    """Whether ``word``, whatever its case, is one of ``ORDINARY_WORDS``: read as a list's word is written (NFC: `è`,
    not `e` and U+0300), casefolded (ASCII: lowered, the same)."""
    read = word.lower() if word.isascii() else unicodedata.normalize("NFC", word).casefold()
    return read in ORDINARY_WORDS


COMPANIES = (
    "Contoso",
    "Fabrikam",
    "Northwind",
    "Tailspin",
    "Litware",
    "Proseware",
    "Woodgrove",
    "Coho",
    "Lucerne",
    "Wingtip",
    "Adatum",
    "Alpine",
    "Trey",
    "Margie",
    "Humongous",
    "Wideworld",
    "Southridge",
    "Blueyonder",
    "Graphicdesign",
    "Relecloud",
    "Fourthcoffee",
    "Lamna",
    "Tasmanian",
    "Consolidated",
    "Liberty",
    "Woodford",
)

# Towns for city surrogates: real, common, unremarkable (a collision with the text is rejected).
ITALIAN_CITIES = (
    "Lecco",
    "Rovigo",
    "Cremona",
    "Pavia",
    "Arezzo",
    "Lucca",
    "Asti",
    "Teramo",
    "Matera",
    "Sondrio",
    "Biella",
    "Rieti",
)

ENGLISH_CITIES = (
    "Bristol",
    "Leeds",
    "Dayton",
    "Tulsa",
    "Reading",
    "Derby",
    "Exeter",
    "Salem",
    "Akron",
    "Fresno",
    "Boise",
    "Peoria",
)

CITIES = ITALIAN_CITIES + ENGLISH_CITIES

# Towns made from a family name, once a vault holds more towns than the lists have: an Italian village's word before
# it ("Borgo Ferri", "Castel Rinaldi"), an English town's ending after it ("Walkerton", "Turner Falls").
ITALIAN_TOWN_WORDS = ("Borgo", "Villa", "Castel", "Monte", "Poggio", "Ponte", "Porto", "Torre", "Colle", "Pieve")
ENGLISH_TOWN_ENDINGS = ("ton", "ville", "field", "ford", "bury", "wood", " Falls", " Springs", " Heights", " Creek")
# The word beside a town's name that tells one part of it from another: "Lecco Alta", "North Leeds".
ITALIAN_TOWN_PARTS = ("Alta", "Bassa", "Terme", "Marina", "Scalo", "Nuova", "Vecchia", "Superiore", "Inferiore", "Lido")
ENGLISH_TOWN_PARTS = ("North", "South", "East", "West", "New", "Old", "Upper", "Lower", "Mount", "Lake")

# State and province codes, as an address writes them: "Springfield, IL", "00186 Roma RM".
US_STATES = (
    *("AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS", "KY"),
    *("LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND"),
    *("OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY", "DC"),
)
IT_PROVINCES = (
    *("AG", "AL", "AN", "AO", "AP", "AQ", "AR", "AT", "AV", "BA", "BG", "BI", "BL", "BN", "BO", "BR", "BS"),
    *("BT", "BZ", "CA", "CB", "CE", "CH", "CL", "CN", "CO", "CR", "CS", "CT", "CZ", "EN", "FC", "FE", "FG"),
    *("FI", "FM", "FR", "GE", "GO", "GR", "IM", "IS", "KR", "LC", "LE", "LI", "LO", "LT", "LU", "MB", "MC"),
    *("ME", "MI", "MN", "MO", "MS", "MT", "NA", "NO", "NU", "OR", "PA", "PC", "PD", "PE", "PG", "PI", "PN"),
    *("PO", "PR", "PT", "PU", "PV", "PZ", "RA", "RC", "RE", "RG", "RI", "RM", "RN", "RO", "SA", "SI", "SO"),
    *("SP", "SR", "SS", "SU", "SV", "TA", "TE", "TN", "TO", "TP", "TR", "TS", "TV", "UD", "VA", "VB", "VC"),
    *("VE", "VI", "VR", "VT", "VV"),
)

# Words naming the kind of street: kept as they are, so the address keeps its shape and language.
ITALIAN_STREET_TYPES = frozenset(
    "via viale piazza piazzale corso largo vicolo strada contrada borgo lungomare lungotevere località".split()  # noqa: SIM905
)
ENGLISH_STREET_TYPES = frozenset(
    """street st road rd avenue ave lane ln drive dr boulevard blvd way place pl court ct square sq
    terrace""".split()  # noqa: SIM905
)
STREET_TYPES = (
    ITALIAN_STREET_TYPES
    | ENGLISH_STREET_TYPES
    | frozenset(
        """straße strasse str weg platz allee gasse rue chemin impasse quai calle avenida plaza paseo
        camino""".split()  # noqa: SIM905
    )
)
APOSTROPHES = "'" + chr(0x2019)  # straight and typographic apostrophes, as in D'Amico
# What never begins or ends a name: an apostrophe, a dash, and every quote mark around one (console.table's 'Ann Ross',
# “Ann Ross”, «Ann Ross»).
NAME_EDGES = (
    APOSTROPHES
    + "-"
    + '"'
    + "\N{LEFT SINGLE QUOTATION MARK}\N{LEFT DOUBLE QUOTATION MARK}"
    + (
        "\N{RIGHT DOUBLE QUOTATION MARK}\N{LEFT-POINTING DOUBLE ANGLE QUOTATION MARK}"
        "\N{RIGHT-POINTING DOUBLE ANGLE QUOTATION MARK}"
    )
)
# Particles inside street names ("Piazza della Signoria"), kept too.
STREET_PARTICLES = frozenset("de del della dei di da la le du des van von der of the".split())  # noqa: SIM905
# The details of an address after its street ("scala C", "Apt 4B"): kept, as the street type is.
ADDRESS_WORDS = frozenset(
    "scala sc interno int piano palazzina edificio apt apartment flat suite ste unit floor fl building bldg".split()  # noqa: SIM905
)


@dataclass(frozen=True)
class Names:
    """The lists a fake of one language is drawn from."""

    first: tuple[str, ...]
    last: tuple[str, ...]
    cities: tuple[str, ...]
    regions: tuple[str, ...]
    street_types: frozenset[str]

    def known(self) -> frozenset[str]:
        """Its names and towns, in lower case: an original among them is of this language."""
        return frozenset(w.lower() for w in (*self.first, *self.last, *self.cities))


ITALIAN = Names(ITALIAN_FIRST_NAMES, ITALIAN_LAST_NAMES, ITALIAN_CITIES, IT_PROVINCES, ITALIAN_STREET_TYPES)
ENGLISH = Names(ENGLISH_FIRST_NAMES, ENGLISH_LAST_NAMES, ENGLISH_CITIES, US_STATES, ENGLISH_STREET_TYPES)

# Public mailbox providers: the domain identifies nobody, so it is kept as is.
PUBLIC_MAIL_DOMAINS = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "outlook.com",
        "hotmail.com",
        "hotmail.it",
        "live.com",
        "live.it",
        "msn.com",
        "yahoo.com",
        "yahoo.it",
        "icloud.com",
        "me.com",
        "mac.com",
        "aol.com",
        "proton.me",
        "protonmail.com",
        "pm.me",
        "gmx.com",
        "gmx.net",
        "gmx.de",
        "web.de",
        "libero.it",
        "virgilio.it",
        "tiscali.it",
        "alice.it",
        "tim.it",
        "tin.it",
        "fastwebnet.it",
        "email.it",
        "inwind.it",
        "zoho.com",
        "yandex.com",
        "mail.com",
        "fastmail.com",
        "hey.com",
        "tutanota.com",
        "tuta.io",
    }
)
