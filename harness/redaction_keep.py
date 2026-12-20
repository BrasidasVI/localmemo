"""Words and phrases the local name finder never redacts on its own: the built-in keep-list.

A capitalised phrase on this list is not sent to the local model and is not added to the redaction
list. It is matched as a whole phrase only (ignoring case, a leading "the", a trailing possessive and
surrounding punctuation): "Commission" is kept, "Larkspur Commission" is not. Names on the matter
list are always redacted, even if they appear here.

To extend: add the phrase to the set it belongs to. Never add a word that is also a common given name
or surname ("Hope", "Grant", "King"): tests/test_redaction_rules.py checks a list of them. The user's
own per-matter "never redact" list is separate and lives with the matter.
"""

from __future__ import annotations

import re
import unicodedata

# Pronouns, determiners and everyday words that appear capitalised at the start of a clause.
COMMON_WORDS = {
    "he", "she", "his", "her", "hers", "him", "they", "them", "their", "its", "we", "our", "you", "your",
    "these", "those", "such", "other", "every", "both", "upon", "under", "within", "without", "after",
    "before", "until", "unless", "except", "where", "when", "whether", "however", "notwithstanding",
    "internet", "email", "e-mail", "website", "online", "intranet", "portal", "copy", "copies",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "january", "february", "september", "october", "november", "december",   # not April, May, June, August: names
}

# Contract roles and legal vocabulary, singular and plural.
LEGAL_WORDS = {
    "party", "parties", "third party", "third parties", "employee", "employees", "employer", "employers",
    "representative", "representatives", "agent", "agents", "officer", "officers", "director", "directors",
    "affiliate", "affiliates", "successor", "successors", "assign", "assigns", "contractor", "contractors",
    "company", "companies", "corporation", "agreement", "agreements", "contract", "deed", "schedule",
    "supplier", "suppliers", "buyer", "buyers", "seller", "sellers", "purchaser", "purchasers", "customer",
    "customers", "vendor", "vendors", "client", "clients", "consultant", "consultants", "licensor",
    "licensee", "lessor", "lessee", "landlord", "tenant", "borrower", "lender", "guarantor", "recipient",
    "discloser", "disclosing party", "receiving party", "releasor", "releasee", "released parties",
    "commission", "commissions", "agency", "agencies", "governmental agency", "government agency",
    "governmental authority", "government", "federal", "state", "local", "court", "courts", "tribunal",
    "board", "regulator", "authority", "department", "attorney", "counsel", "witness", "notary",
    "business day", "business days", "effective date", "confidential information", "intellectual property",
}

TIME_ZONES = {
    "pacific time", "pacific standard time", "pacific daylight time", "mountain time", "mountain standard time",
    "central time", "central standard time", "eastern time", "eastern standard time", "eastern daylight time",
    "alaska time", "hawaii time", "atlantic time", "utc", "gmt", "coordinated universal time",
    "greenwich mean time", "british summer time", "central european time", "pt", "pst", "pdt", "mt", "mst",
    "ct", "cst", "et", "est", "edt", "bst", "cet", "aest", "aedt", "acst", "acdt", "awst",
    "australian eastern standard time", "australian eastern daylight time",
}

# Places too large to identify anyone. Smaller places (cities, suburbs, counties) are left to the model.
GENERIC_PLACES = {
    "us", "u.s.", "usa", "united states", "united states of america", "us & canada", "us and canada",
    "canada", "australia", "new zealand", "united kingdom", "uk", "europe", "european union", "eu",
    "north america", "asia", "commonwealth", "commonwealth of australia",
}

# Public bodies and their usual acronyms: public, so never private.
PUBLIC_AGENCIES = {
    "equal employment opportunity commission", "eeoc", "securities and exchange commission", "sec",
    "internal revenue service", "irs", "national labor relations board", "nlrb",
    "occupational safety and health administration", "osha", "department of labor", "dol",
    "federal trade commission", "ftc", "department of justice", "doj",
    "australian taxation office", "ato", "australian securities and investments commission", "asic",
    "australian competition and consumer commission", "accc", "fair work commission", "fair work ombudsman",
    "office of the australian information commissioner", "oaic", "hm revenue and customs", "hmrc",
    "information commissioner's office", "ico", "companies house", "acas",
}

# Company-name suffixes. A suffix belongs to the name before it; it is never a name on its own.
CORPORATE_SUFFIXES = (
    "Pty Ltd", "Pty Limited", "Pty. Ltd", "Proprietary Limited", "Inc", "Incorporated", "LLC", "L.L.C",
    "Ltd", "Limited", "Corp", "Corporation", "Co", "Company", "PLC", "LLP", "LP", "GmbH", "AG", "SA",
    "S.A", "BV", "B.V", "NV", "N.V", "SAS", "SARL", "Oy", "AB", "KK", "PC", "P.C",
)

# Titles before a name. "Mr. Rose" is not the end of a sentence (used by the sentence-start rule).
HONORIFICS = {"Mr", "Mrs", "Ms", "Mx", "Dr", "Prof", "St", "Sr", "Jr", "Hon", "Rev", "Capt", "Gen", "Col", "Lt",
              "Sgt", "Mt", "Ft", "No", "Nos"}

_SETS = (COMMON_WORDS, LEGAL_WORDS, TIME_ZONES, GENERIC_PLACES, PUBLIC_AGENCIES)
_SUFFIX = "|".join(re.escape(s).replace(r"\ ", r"\s+").replace(r"\.", r"\.?")
                   for s in sorted(CORPORATE_SUFFIXES, key=len, reverse=True))
# A suffix at the end of a phrase, with an optional comma before it and a full stop after it.
SUFFIX_AT_END = re.compile(rf"(?:,\s*|\s+)(?:{_SUFFIX})\.?$", re.I)
SUFFIX_ONLY = re.compile(rf"^(?:{_SUFFIX})\.?$", re.I)


def normalise(phrase: str) -> str:
    p = unicodedata.normalize("NFC", phrase).strip().strip(".,;:()[]\"“”'’").strip()
    p = re.sub(r"['’]s$", "", p, flags=re.I)
    p = re.sub(r"^(?:the|a|an|any|each|all)\s+", "", p, flags=re.I)
    return " ".join(p.split()).casefold()


_ALL = {normalise(x) for s in _SETS for x in s}
_COMMON = {normalise(x) for x in COMMON_WORDS}


def is_kept(phrase: str) -> bool:
    """True if the whole phrase is on the built-in keep-list."""
    return normalise(phrase) in _ALL


def is_common_word(word: str) -> bool:
    """True for an everyday word (COMMON_WORDS) that may start a phrase without being part of a name:
    "Under Mireille Dupont" is the name "Mireille Dupont"."""
    return normalise(word) in _COMMON


def is_suffix(phrase: str) -> bool:
    """True if the phrase is only a company suffix ("Inc", "Pty Ltd")."""
    return bool(SUFFIX_ONLY.match(phrase.strip().strip(",")))


def strip_suffix(phrase: str) -> str:
    """'Acme Robotics, Inc.' -> 'Acme Robotics'. A phrase with no suffix comes back unchanged."""
    return SUFFIX_AT_END.sub("", phrase.strip()).strip(" ,")
