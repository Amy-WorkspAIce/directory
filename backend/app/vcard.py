"""vCard (.vcf, versions 2.1, 3.0 and 4.0) and CSV in, vCard 3.0 out.

``parse_vcards`` and ``parse_csv`` turn a file into contacts shaped like the API's input
(``name``, ``names``, ``fields``, ``notes``, ``tags``, ``photo``). Name parts travel as ``N``,
nicknames as ``NICKNAME``, how to say the name as the phone apps' ``X-PHONETIC-*`` and previous
names as ``X-MAIDENNAME`` (Apple) or ``X-AMY-PREVIOUS-NAME``. CSV headers from Google Contacts,
Outlook and plain spreadsheets ("Name", "Email", "Phone", "Company"...) are recognised.
"""

import base64
import csv
import io
import quopri
import re

from app import names as name_parts

LABELS = {"cell": "mobile", "mobile": "mobile", "work": "work", "home": "home", "fax": "fax",
          "main": "main", "pager": "pager", "other": "other", "iphone": "mobile"}  # fmt: skip
IGNORED_TYPES = {"internet", "pref", "voice", "x400", "msg", "text", "uri"}
PHONETIC = {"X-PHONETIC-FIRST-NAME": "phonetic_given", "X-PHONETIC-MIDDLE-NAME": "phonetic_middle",
            "X-PHONETIC-LAST-NAME": "phonetic_family"}  # fmt: skip


def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif lines and lines[-1].endswith("=") and "QUOTED-PRINTABLE" in lines[-1].upper():
            lines[-1] = lines[-1][:-1] + raw
        else:
            lines.append(raw)
    return [line for line in lines if line.strip()]


def _split(value: str, sep: str) -> list[str]:
    """Split on ``sep`` where it isn't escaped with a backslash."""
    parts, cur, i = [], "", 0
    while i < len(value):
        ch = value[i]
        if ch == "\\" and i + 1 < len(value):
            cur += value[i : i + 2]
            i += 2
            continue
        if ch == sep:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
        i += 1
    parts.append(cur)
    return parts


def _unescape(value: str) -> str:
    return re.sub(r"\\([\\,;nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), value)


def _line(line: str) -> tuple[str, dict[str, list[str]], str] | None:
    quoted = False
    for i, ch in enumerate(line):
        if ch == '"':
            quoted = not quoted
        elif ch == ":" and not quoted:
            head, value = line[:i], line[i + 1 :]
            break
    else:
        return None
    name, *raw_params = _split(head, ";")
    name = name.split(".")[-1].upper()
    params: dict[str, list[str]] = {}
    for p in raw_params:
        key, eq, val = p.partition("=")
        if not eq:
            params.setdefault("TYPE", []).append(key)
            continue
        params.setdefault(key.upper(), []).extend(v.strip('"') for v in val.split(","))
    encoding = [e.upper() for e in params.get("ENCODING", [])]
    if "QUOTED-PRINTABLE" in encoding:
        charset = (params.get("CHARSET") or ["utf-8"])[0]
        value = quopri.decodestring(value.encode()).decode(charset, "replace")
    return name, params, value


def _label(params: dict[str, list[str]]) -> str:
    for t in params.get("TYPE", []):
        t = t.strip().lower()
        if t and t not in IGNORED_TYPES:
            return LABELS.get(t, t)
    return ""


def _photo(params: dict[str, list[str]], value: str) -> str:
    value = value.strip()
    if value.startswith("data:image/"):
        return value.replace("\n", "")
    encoding = [e.lower() for e in params.get("ENCODING", [])]
    if "b" in encoding or "base64" in encoding:
        kind = (params.get("TYPE") or ["jpeg"])[0].lower().replace("image/", "")
        kind = "jpeg" if kind in ("jpg", "jpeg") else kind
        if kind not in ("png", "jpeg", "gif", "webp"):
            return ""
        try:
            data = base64.b64decode(re.sub(r"\s", "", value), validate=True)
        except ValueError:
            return ""
        return f"data:image/{kind};base64,{base64.b64encode(data).decode()}"
    return ""


def parse_vcards(text: str) -> list[dict]:
    """Every contact in a .vcf file."""
    cards: list[dict] = []
    card: dict | None = None
    for raw in _unfold(text):
        parsed = _line(raw)
        if parsed is None:
            continue
        name, params, value = parsed
        if name == "BEGIN" and value.strip().upper() == "VCARD":
            card = {"name": "", "n": "", "fields": [], "notes": [], "tags": [], "photo": "",
                    "org": [], "title": [], "names": {}}  # fmt: skip
            continue
        if card is None:
            continue
        if name == "END":
            cards.append(_finish(card))
            card = None
            continue
        label = _label(params)
        if name == "FN":
            card["name"] = _unescape(value).strip()
        elif name == "N":
            parts = [_unescape(p).strip() for p in _split(value, ";")] + [""] * 5
            family, given, middle, prefix, suffix = parts[:5]
            card["names"] |= {"family": family, "given": given, "middle": middle,
                              "prefix": prefix, "suffix": suffix}  # fmt: skip
            card["n"] = " ".join(p for p in (prefix, given, middle, family, suffix) if p)
        elif name in PHONETIC:
            card["names"][PHONETIC[name]] = _unescape(value).strip()
        elif name == "NICKNAME":
            for nick in _split(value, ","):
                card["fields"].append({"kind": "nickname", "label": "", "value": _unescape(nick)})
        elif name in ("X-MAIDENNAME", "X-AMY-PREVIOUS-NAME"):
            label = "maiden" if name == "X-MAIDENNAME" else (params.get("X-LABEL") or [""])[0]
            card["fields"].append(
                {"kind": "previous_name", "label": label, "value": _unescape(value)}
            )
        elif name == "ORG":
            card["org"].append(
                ", ".join(p for p in (_unescape(x).strip() for x in _split(value, ";")) if p)
            )
        elif name in ("TITLE", "ROLE"):
            card["title"].append(_unescape(value).strip())
        elif name == "EMAIL":
            card["fields"].append({"kind": "email", "label": label, "value": _unescape(value)})
        elif name == "TEL":
            card["fields"].append(
                {"kind": "phone", "label": label, "value": _unescape(value).removeprefix("tel:")}
            )
        elif name == "ADR":
            parts = [_unescape(p).strip() for p in _split(value, ";")]
            card["fields"].append(
                {"kind": "address", "label": label, "value": ", ".join(p for p in parts if p)}
            )
        elif name == "BDAY":
            card["fields"].append({"kind": "birthday", "label": "", "value": value.strip()})
        elif name in ("URL", "X-SOCIALPROFILE"):
            card["fields"].append({"kind": "link", "label": label, "value": _unescape(value)})
        elif name in ("IMPP", "X-AIM", "X-SKYPE"):
            card["fields"].append(
                {
                    "kind": "other",
                    "label": name.lower().removeprefix("x-"),
                    "value": _unescape(value),
                }
            )
        elif name == "X-AMY-OTHER":
            label = (params.get("X-LABEL") or [""])[0]
            card["fields"].append({"kind": "other", "label": label, "value": _unescape(value)})
        elif name == "NOTE":
            card["notes"].append(_unescape(value).strip())
        elif name == "CATEGORIES":
            card["tags"] += [_unescape(t).strip() for t in _split(value, ",") if t.strip()]
        elif name == "PHOTO" and not card["photo"]:
            card["photo"] = _photo(params, value)
    return cards


def _finish(card: dict) -> dict:
    fields = list(card["fields"])
    for i, org in enumerate(card["org"] or ([""] if card["title"] else [])):
        title = card["title"][i] if i < len(card["title"]) else ""
        if org or title:
            fields.insert(i, {"kind": "org", "label": title if org else "", "value": org or title})
    for f in fields:
        if f["kind"] == "birthday":
            f["value"] = f["value"].strip()
    return {
        "name": card["name"] or card["n"],
        "names": name_parts.clean(card["names"]),
        "fields": [f for f in fields if str(f["value"]).strip()],
        "notes": "\n\n".join(n for n in card["notes"] if n),
        "tags": card["tags"],
        "photo": card["photo"],
    }


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")


def _fold(line: str) -> str:
    out, cur = [], ""
    for ch in line:
        if len((cur + ch).encode()) > 75:
            out.append(cur)
            cur = " " + ch
        else:
            cur += ch
    out.append(cur)
    return "\r\n".join(out)


def to_vcard(c: dict, sync: bool = False) -> str:
    """One contact as a vCard 3.0, with the fields the caller may see. ``sync`` is for
    CardDAV: details with no vCard property go in X-AMY-OTHER, so they come back as details
    rather than notes when a phone sends the card back."""
    name = c["name"]
    parts = c.get("names") or {}
    if not name_parts.has_parts(parts):
        parts = name_parts.split(name) | {k: parts.get(k, "") for k in name_parts.PHONETIC}
    n = ";".join(_escape(parts.get(k) or "") for k in ("family", "given", "middle", "prefix",
                                                          "suffix"))  # fmt: skip
    lines = ["BEGIN:VCARD", "VERSION:3.0", f"UID:{c['id']}", f"FN:{_escape(name)}", f"N:{n}"]
    for prop, key in PHONETIC.items():
        if parts.get(key):
            lines.append(f"{prop}:{_escape(parts[key])}")
    for f in c["fields"]:
        kind, label, value = f["kind"], f["label"], f["value"]
        typ = (
            f";TYPE={_escape(label.upper())}"
            if label and kind in ("email", "phone", "address", "link")
            else ""
        )
        if kind == "email":
            lines.append(f"EMAIL;TYPE=INTERNET{typ.replace(';TYPE=', ',')}:{_escape(value)}")
        elif kind == "phone":
            lines.append(f"TEL{typ}:{_escape(value)}")
        elif kind == "org":
            lines.append(f"ORG:{_escape(value)}")
            if label:
                lines.append(f"TITLE:{_escape(label)}")
        elif kind == "address":
            lines.append(f"ADR{typ}:;;{_escape(value)};;;;")
        elif kind == "birthday":
            lines.append(f"BDAY:{value}")
        elif kind == "link":
            lines.append(f"URL{typ}:{value}")
        elif kind == "nickname" or (kind == "other" and label == "nickname"):
            lines.append(f"NICKNAME:{_escape(value)}")
        elif kind == "previous_name" and label.casefold() == "maiden":
            lines.append(f"X-MAIDENNAME:{_escape(value)}")
        elif kind == "previous_name":
            safe = re.sub(r'[";:,]', " ", label).strip()
            lines.append(f'X-AMY-PREVIOUS-NAME;X-LABEL="{safe}":{_escape(value)}')
        elif sync:
            safe = re.sub(r'[";:,]', " ", label).strip()
            lines.append(f'X-AMY-OTHER;X-LABEL="{safe}":{_escape(value)}')
        else:
            lines.append(f"NOTE:{_escape((label + ': ' if label else '') + value)}")
    if c.get("notes"):
        lines.append(f"NOTE:{_escape(c['notes'])}")
    if c.get("tags"):
        lines.append("CATEGORIES:" + ",".join(_escape(t) for t in c["tags"]))
    photo = c.get("photo") or ""
    m = re.match(r"data:image/(\w+);base64,(.+)", photo)
    if m:
        lines.append(f"PHOTO;ENCODING=b;TYPE={m.group(1).upper()}:{m.group(2)}")
    lines.append("END:VCARD")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"


def _key(header: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", header.lower()).split())


def _values(raw: str) -> list[str]:
    return [v.strip() for v in raw.split(" ::: ") if v.strip()]


CSV_NAMES = {
    "prefix": ("name prefix", "prefix", "title prefix"),
    "given": ("first name", "given name"),
    "middle": ("middle name", "additional name"),
    "family": ("last name", "family name", "surname"),
    "suffix": ("name suffix", "suffix"),
    "phonetic_given": ("phonetic first name", "given name yomi", "yomi first name"),
    "phonetic_middle": ("phonetic middle name", "additional name yomi"),
    "phonetic_family": ("phonetic last name", "family name yomi", "yomi last name"),
}


def to_csv(contacts: list[dict]) -> str:
    """Contacts as a CSV with Google Contacts' headers, name parts included."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Name", "Name Prefix", "First Name", "Middle Name", "Last Name", "Name Suffix",
                "Phonetic First Name", "Phonetic Middle Name", "Phonetic Last Name", "Nickname",
                "Maiden Name", "E-mail 1 - Value", "Phone 1 - Value", "Organization 1 - Name",
                "Organization 1 - Title", "Birthday", "Notes"])  # fmt: skip
    for c in contacts:
        n = c.get("names") or {}

        def values(kind: str, c=c) -> str:
            return " ::: ".join(f["value"] for f in c["fields"] if f["kind"] == kind)

        org = next((f for f in c["fields"] if f["kind"] == "org"), {"value": "", "label": ""})
        maiden = " ::: ".join(f["value"] for f in c["fields"] if f["kind"] == "previous_name")
        w.writerow([c["name"], *(n.get(k, "") for k in name_parts.COLUMNS), values("nickname"),
                    maiden, values("email"), values("phone"), org["value"], org["label"],
                    values("birthday"), c.get("notes") or ""])  # fmt: skip
    return buf.getvalue()


def parse_csv(text: str) -> list[dict]:
    """Contacts from a CSV export (Google, Outlook) or a simple spreadsheet."""
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    out = []
    for row in rows:
        cells = {_key(k): (v or "").strip() for k, v in row.items() if k}
        name = cells.get("name") or cells.get("full name") or cells.get("display name") or ""
        written = {key: next((cells[c] for c in columns if cells.get(c)), "")
                   for key, columns in CSV_NAMES.items()}  # fmt: skip
        if not name:
            name = name_parts.full(written)
        fields: list[dict] = []
        for nick in _values(cells.get("nickname") or cells.get("nick name") or ""):
            fields.append({"kind": "nickname", "label": "", "value": nick})
        for key, label in (("maiden name", "maiden"), ("birth name", "birth"),
                           ("previous name", ""), ("former name", "")):  # fmt: skip
            if cells.get(key):
                fields.append({"kind": "previous_name", "label": label, "value": cells[key]})
        notes = cells.get("notes") or cells.get("note") or ""
        tags: list[str] = []
        org = (
            cells.get("company")
            or cells.get("organization")
            or cells.get("organization name")
            or cells.get("organization 1 name")
            or ""
        )
        title = (
            cells.get("job title") or cells.get("title") or cells.get("organization 1 title") or ""
        )
        if org or title:
            fields.append({"kind": "org", "label": title if org else "", "value": org or title})
        for key, value in cells.items():
            if not value or key.endswith(" type") or key.endswith(" label"):
                continue
            label_of = ""
            if key.endswith(" value"):
                stem = key.removesuffix(" value")
                label_of = cells.get(f"{stem} type") or cells.get(f"{stem} label") or ""
            label_of = label_of.removeprefix("* ").lower()
            if ("e mail" in key or "email" in key) and "display" not in key:
                kind = "email"
                label = label_of or (
                    "work"
                    if "business" in key or "work" in key
                    else "home"
                    if "home" in key
                    else ""
                )
            elif "phone" in key or "mobile" in key or key in ("tel", "telephone"):
                kind = "phone"
                label = label_of or (
                    "mobile"
                    if "mobile" in key
                    else "work"
                    if "business" in key or "work" in key
                    else "home"
                    if "home" in key
                    else ""
                )
            elif key in ("birthday", "birth date", "date of birth"):
                kind, label = "birthday", ""
            elif key in ("web page", "website", "url", "website 1 value", "personal web page"):
                kind, label = "link", label_of
            elif key in (
                "address",
                "home address",
                "business address",
                "address 1 formatted",
                "address 2 formatted",
            ):
                kind = "address"
                label = label_of or (
                    "work" if "business" in key else "home" if "home" in key else ""
                )
            elif key in ("labels", "group membership", "categories", "tags"):
                tags += [t.strip() for v in _values(value) for t in re.split(r"[;,]", v)
                         if t.strip() and t.strip() != "* myContacts"]  # fmt: skip
                continue
            else:
                continue
            for v in _values(value):
                fields.append({"kind": kind, "label": label, "value": v})
        for prefix in ("business", "home", "other"):
            parts = [
                cells.get(f"{prefix} {k}", "")
                for k in ("street", "city", "state", "postal code", "country region")
            ]
            if any(parts):
                fields.append({"kind": "address", "label": "work" if prefix == "business" else prefix,
                               "value": ", ".join(p for p in parts if p)})  # fmt: skip
        if name or fields:
            out.append({"name": name, "names": name_parts.clean(written), "fields": fields,
                        "notes": notes, "tags": tags, "photo": ""})  # fmt: skip
    return out
