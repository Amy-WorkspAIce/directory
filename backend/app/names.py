"""A person's name in parts (AMY-253): prefix, given, middle, family and suffix, with how to say
them (phonetic), as vCard's N and the phone apps' phonetic fields keep them.

A contact's display ``name`` is what lists and other apps show. It follows the parts
(``name_auto``) until someone writes a display name of their own; then it stays as written.
Nicknames and previous names (maiden, birth, former) are details like an email is, so each can
be shared or kept private on its own.
"""

PARTS = ("prefix", "given", "middle", "family", "suffix")
PHONETIC = ("phonetic_given", "phonetic_middle", "phonetic_family")
COLUMNS = PARTS + PHONETIC
MAX_PART = 100
PREFIXES = {"dr", "mr", "mrs", "ms", "mx", "miss", "prof", "sir", "dame", "rev", "fr", "hon"}
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v", "phd", "md", "esq", "dds", "mba", "bsc", "msc"}
PARTICLES = {"van", "von", "de", "der", "den", "da", "di", "du", "la", "le", "del", "della",
             "dos", "das", "ter", "ten", "bin", "ibn", "al", "el", "st"}  # fmt: skip


def empty() -> dict:
    return dict.fromkeys(COLUMNS, "")


def clean(names: dict | None) -> dict:
    """Only the known parts, each one line, at most ``MAX_PART`` characters."""
    out: dict[str, str] = {}
    if not isinstance(names, dict):
        return out
    for key, value in names.items():
        if key in COLUMNS and value is not None:
            out[key] = " ".join(str(value).split())[:MAX_PART]
    return out


def of(row: dict) -> dict:
    """A contact row's name parts."""
    return {k: row.get(k) or "" for k in COLUMNS}


def has_parts(names: dict) -> bool:
    return any((names.get(k) or "").strip() for k in PARTS)


def full(names: dict) -> str:
    """The name the parts spell: "Dr. Sam Lee Jr."."""
    return " ".join(p for p in (names.get(k) or "" for k in PARTS) if p)


def _bare(word: str) -> str:
    return word.casefold().strip(".,")


def split(name: str) -> dict:
    """A best guess at the parts of a written name, for filling in the form and for a vCard
    ``N`` when no parts were saved: "Dr. Alex van der Berg Jr." is prefix Dr., given Alex,
    family van der Berg, suffix Jr. Never saved on its own."""
    words = (name or "").replace(",", " , ").split()
    out = empty()
    if not words:
        return out
    if len(words) > 1 and _bare(words[0]) in PREFIXES:
        out["prefix"] = words.pop(0)
    while len(words) > 1 and (words[-1] == "," or _bare(words[-1]) in SUFFIXES):
        last = words.pop()
        if last != ",":
            out["suffix"] = f"{last} {out['suffix']}".strip()
    words = [w for w in words if w != ","]
    if len(words) == 1:
        out["given"] = words[0]
        return out
    family_start = len(words) - 1
    while family_start > 1 and _bare(words[family_start - 1]) in PARTICLES:
        family_start -= 1
    out["given"] = words[0]
    out["middle"] = " ".join(words[1:family_start])
    out["family"] = " ".join(words[family_start:])
    return out


def search_words(names: dict) -> list[str]:
    return [v for v in (names.get(k) or "" for k in COLUMNS) if v]


def _tokens(text: str) -> list[str]:
    return [t for t in (w.casefold().strip(".,'\"()") for w in (text or "").split()) if t]


def may_be(name: str, username: str, own_name: str = "", loose: bool = False) -> bool:
    """Whether ``name`` looks like a guess at this member's own name: spelled from their
    username ("Alexjvan", "Alex J. Van" for alexjvan), or, ``loose`` (a name an app guessed,
    not one a person typed), their first name with made-up parts ("Alex van der Veen" for
    alex). Only a suggestion to merge; the person decides."""
    user = "".join(ch for ch in (username or "").casefold() if ch.isalnum())
    words = _tokens(name)
    own = _tokens(own_name)
    if not user or not words or words == own:
        return False
    glued = "".join(ch for ch in "".join(words) if ch.isalnum())
    if len(user) >= 4 and glued == user:
        return True
    first_name = own[0] if own else user
    first = "".join(ch for ch in words[0] if ch.isalnum())
    if loose and len(first_name) >= 3:
        if first == first_name or (len(words) == 1 and first.startswith(first_name)):
            return True
    if len(first) >= 3 and user.startswith(first) and user != first:
        rest = user.removeprefix(first)
        return any(w.strip(".") and w.strip(".") in rest for w in words[1:])
    return False
