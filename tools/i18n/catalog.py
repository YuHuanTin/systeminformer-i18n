#!/usr/bin/env python3
#
# Copyright (c) 2022 Winsider Seminars & Solutions, Inc.  All rights reserved.
#
# This file is part of System Informer.
#
"""Read PO files, validate translations and serialize the phlib blob format."""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field

# PO text

DEFAULT_HEADER = """\
Project-Id-Version: System Informer
MIME-Version: 1.0
Content-Type: text/plain; charset=UTF-8
Content-Transfer-Encoding: 8bit
X-Generator: tools/i18n
"""

_QUOTED = re.compile(r'^"((?:[^"\\]|\\.)*)"\s*$')
_KEYWORD = re.compile(r"^(msgctxt|msgid|msgid_plural|msgstr|msgstr\[(\d+)\])\s+(.*)$")
_FLAG = re.compile(r"^#,\s*(.*)$")


class PoError(Exception):
    """Raised when a PO file cannot be parsed."""


@dataclass
class Entry:
    msgid: str = ""
    msgstr: str = ""
    msgctxt: str | None = None
    flags: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    comments: list[str] = field(default_factory=list)
    obsolete: bool = False

    @property
    def fuzzy(self) -> bool:
        return "fuzzy" in self.flags

    @property
    def translated(self) -> bool:
        return bool(self.msgstr) and not self.fuzzy and not self.obsolete

    def key(self) -> tuple[str | None, str]:
        return (self.msgctxt, self.msgid)


def parse_header(text: str) -> str:
    """Returns the header entry's msgstr (the metadata block), or an empty string.

    parse() deliberately drops the header, since it is not a message. Callers that rewrite a
    file in place still need to carry it over, and reconstructing it would lose fields added by
    a translator's tool.
    """
    for entry in _parse(text, keep_header=True):
        if not entry.msgid and entry.msgctxt is None:
            return entry.msgstr

    return ""


def parse(text: str) -> list[Entry]:
    """Parses PO text into message entries, dropping the header and preserving order."""
    return _parse(text, keep_header=False)


def _parse(text: str, keep_header: bool) -> list[Entry]:
    entries: list[Entry] = []
    current: Entry | None = None
    last_field: str | None = None
    obsolete_block = False

    def flush() -> None:
        nonlocal current
        if current is not None and (current.msgid or current.msgctxt or keep_header):
            entries.append(current)
        current = None

    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()

        if not line:
            flush()
            last_field = None
            obsolete_block = False
            continue

        if line.startswith("#~"):
            # An obsolete block is "#~ " followed by an ordinary field. Stripping the marker and
            # continuing lets the entry be parsed normally, with the obsolete flag set, so a
            # translation that is temporarily unused survives a rewrite instead of being
            # silently dropped.
            rest = line[2:]
            if rest.startswith(" "):
                rest = rest[1:]
            line = rest
            obsolete_block = True

        if line.startswith("#,"):
            if current is None:
                current = Entry()
            match = _FLAG.match(line)
            if match:
                current.flags.extend(
                    part.strip() for part in match.group(1).split(",") if part.strip()
                )
            current.obsolete = current.obsolete or obsolete_block
            last_field = None
            continue

        if line.startswith("#:"):
            if current is None:
                current = Entry()
            current.references.extend(line[2:].split())
            current.obsolete = current.obsolete or obsolete_block
            last_field = None
            continue

        if line.startswith("#"):
            if current is None:
                current = Entry()
            current.comments.append(line[1:].strip())
            current.obsolete = current.obsolete or obsolete_block
            last_field = None
            continue

        match = _KEYWORD.match(line)
        if match:
            keyword = match.group(1)
            rest = match.group(3)

            if keyword == "msgctxt":
                # A msgctxt starts a new entry, except inside an obsolete block where it
                # follows the block marker for the same entry.
                if not obsolete_block or current is None or current.msgctxt is not None:
                    flush()
                    current = Entry()
                current.msgctxt = _unquote(rest, lineno)
                last_field = "msgctxt"
            elif keyword == "msgid":
                if current is None:
                    current = Entry()
                if current.msgid:
                    raise PoError(f"line {lineno}: unexpected msgid")
                current.msgid = _unquote(rest, lineno)
                last_field = "msgid"
            elif keyword.startswith("msgstr"):
                if current is None:
                    raise PoError(f"line {lineno}: msgstr without msgid")
                if match.group(2) is not None:
                    raise PoError(
                        f"line {lineno}: plural forms (msgstr[n]) are not supported; "
                        "phlib's formatter has no plural handling"
                    )
                current.msgstr = _unquote(rest, lineno)
                last_field = "msgstr"
            else:  # msgid_plural
                raise PoError(
                    f"line {lineno}: plural forms (msgid_plural) are not supported; "
                    "phlib's formatter has no plural handling"
                )

            if obsolete_block:
                current.obsolete = True

            continue

        match = _QUOTED.match(line)
        if match:
            if current is None or last_field is None:
                raise PoError(f"line {lineno}: continuation without a keyword")

            value = _unescape(match.group(1), lineno)

            if last_field == "msgctxt":
                current.msgctxt = (current.msgctxt or "") + value
            elif last_field == "msgid":
                current.msgid += value
            else:
                current.msgstr += value

            continue

        raise PoError(f"line {lineno}: cannot parse {raw!r}")

    flush()
    return entries


def _unquote(text: str, lineno: int) -> str:
    match = _QUOTED.match(text)
    if not match:
        raise PoError(f"line {lineno}: expected a quoted string, got {text!r}")
    return _unescape(match.group(1), lineno)


_ESCAPES = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    '"': '"',
    "\\": "\\",
    "a": "\a",
    "b": "\b",
    "f": "\f",
    "v": "\v",
    "0": "\0",
}


def _unescape(text: str, lineno: int) -> str:
    result = []
    index = 0
    length = len(text)

    while index < length:
        char = text[index]

        if char != "\\":
            result.append(char)
            index += 1
            continue

        index += 1

        if index >= length:
            raise PoError(f"line {lineno}: trailing backslash")

        escape = text[index]

        if escape == "x":
            index += 1
            start = index
            while index < length and text[index] in "0123456789abcdefABCDEF":
                index += 1
            if start == index:
                raise PoError(f"line {lineno}: \\x without digits")
            result.append(chr(int(text[start:index], 16)))
            continue

        result.append(_ESCAPES.get(escape, escape))
        index += 1

    return "".join(result)


_OUTPUT_ESCAPES = {
    "\\": "\\\\",
    '"': '\\"',
    "\n": "\\n",
    "\t": "\\t",
    "\r": "\\r",
    # The menu shortcut separator is a backspace followed by the shortcut text. Emitting it as
    # \b keeps the PO file editable and reviewable, and forces a translator to keep it.
    "\b": "\\b",
    "\f": "\\f",
    "\v": "\\v",
    "\a": "\\a",
}


def _escape(text: str) -> str:
    result = []

    for char in text:
        replacement = _OUTPUT_ESCAPES.get(char)

        if replacement is not None:
            result.append(replacement)
        elif ord(char) < 0x20:
            # Any other control character has no short escape, so it is written as hex.
            result.append(f"\\x{ord(char):02x}")
        else:
            result.append(char)

    return "".join(result)


def write(entries: list[Entry], header: str = DEFAULT_HEADER) -> str:
    """Serializes entries back to PO text with stable formatting.

    Stability matters because these files are reviewed in pull requests: an unnecessary
    reordering or re-wrapping would turn a one-line translation fix into an unreadable diff.
    """
    ordered = sorted(
        (entry for entry in entries if not entry.obsolete),
        key=lambda entry: ((entry.msgctxt or ""), entry.msgid),
    )
    obsolete = sorted(
        (entry for entry in entries if entry.obsolete),
        key=lambda entry: ((entry.msgctxt or ""), entry.msgid),
    )

    blocks = [_format_header(header)]
    blocks.extend(_format_entry(entry) for entry in ordered)
    blocks.extend(_format_entry(entry) for entry in obsolete)

    return "\n".join(blocks)


def _format_entry(entry: Entry) -> str:
    lines: list[str] = []

    if entry.flags:
        lines.append("#, " + ", ".join(entry.flags))
    for reference in entry.references:
        lines.append("#: " + reference)
    for comment in entry.comments:
        lines.append("# " + comment if comment else "#")

    prefix = "#~ " if entry.obsolete else ""

    if entry.msgctxt is not None:
        lines.extend(_format_field(prefix + "msgctxt", entry.msgctxt))
    lines.extend(_format_field(prefix + "msgid", entry.msgid))
    lines.extend(_format_field(prefix + "msgstr", entry.msgstr))

    return "\n".join(lines) + "\n"


def _format_header(header: str) -> str:
    """Writes the header with one field per line, the way gettext tools do.

    A single-line header is valid PO but unreadable: every field lands on the same line, so
    changing one produces a diff of the whole block, and a check that looks for a field has to
    account for the escape sequence rather than simply matching a line.
    """
    fields = [field for field in header.split("\n") if field]

    if not fields:
        return 'msgid ""\nmsgstr ""\n'

    lines = ['msgid ""', 'msgstr ""', *(f'"{_escape(field)}\\n"' for field in fields)]

    return "\n".join(lines) + "\n"


def _format_field(keyword: str, value: str) -> list[str]:
    if value == "":
        return [f'{keyword} ""']
    return [f'{keyword} "{_escape(value)}"']


# Compiled blob
#
# Layout, all little-endian, as defined in phlib/include/i18n.h:
#
#   PH_I18N_BLOB_HEADER { signature, version, count, poolSize }
#   ULONG64 Keys[count]        FNV-1a/64 of the English text, strictly ascending
#   ULONG   Offsets[count]     byte offset of each translation within the pool
#   WCHAR   Pool[]             NUL-terminated translations, concatenated
#
# The key array is sorted so a lookup is one binary search. Untranslated messages are omitted
# rather than stored blank, so a partial translation costs and behaves exactly like no
# translation for the strings it is missing.
#

BLOB_SIGNATURE = 0x314E4931  # '1','I','N','1' as stored, matching PH_I18N_BLOB_SIGNATURE
BLOB_VERSION = 1
BLOB_HEADER = struct.Struct("<IIII")

MAX_ENTRIES = 65536
MAX_POOL_SIZE = 64 * 1024 * 1024

# Separates a context from its text in a contextual key. Must equal PH_I18N_CONTEXT_SEPARATOR.
CONTEXT_SEPARATOR = "\x1f"

FNV_OFFSET = 0xCBF29CE484222325
FNV_PRIME = 0x100000001B3
MASK64 = 0xFFFFFFFFFFFFFFFF


class BlobError(Exception):
    """Raised when a message set cannot be packed into a blob."""


def hash_key(text: str) -> int:
    """Hash UTF-16 code units, including both halves of surrogate pairs."""
    digest = FNV_OFFSET
    for unit in _utf16_units(text):
        digest ^= unit
        digest = (digest * FNV_PRIME) & MASK64
    return digest


def hash_key_context(context: str | None, text: str) -> int:
    """FNV-1a/64 over the joined contextual key."""
    return hash_key(f"{context or ''}{CONTEXT_SEPARATOR}{text}")


def _utf16_units(text: str):
    data = text.encode("utf-16-le")
    for index in range(0, len(data), 2):
        yield data[index] | (data[index + 1] << 8)


def build_blob(messages: dict[str, str], contextual: dict[tuple[str, str], str]) -> bytes:
    """Packs translations into the blob consumed by PhInitializeLocalizationFromBlob.

    ``messages`` maps English text to its translation; ``contextual`` maps (context, text)
    pairs. Entries with an empty translation are dropped, so an incomplete translation file
    falls back to English for the strings it is missing.

    Raises BlobError when the input cannot be represented.
    """
    entries: list[tuple[int, str]] = []

    for text, translation in messages.items():
        if translation:
            _require_text(text, "msgid")
            entries.append((hash_key(text), translation))

    for (context, text), translation in contextual.items():
        if translation:
            _require_text(text, "msgid")
            _require_text(context, "msgctxt")
            entries.append((hash_key_context(context, text), translation))

    if not entries:
        return b""

    if len(entries) > MAX_ENTRIES:
        raise BlobError(f"too many entries: {len(entries)} exceeds {MAX_ENTRIES}")

    entries.sort(key=lambda item: item[0])

    seen: set[int] = set()
    for key, _ in entries:
        if key in seen:
            raise BlobError(
                "two messages collide under FNV-1a/64; give one of them a context with PhTrC "
                "to move it to a different namespace"
            )
        seen.add(key)

    pool = bytearray()
    offsets: list[int] = []

    for _, translation in entries:
        offsets.append(len(pool))
        pool += translation.encode("utf-16-le") + b"\x00\x00"

    if len(pool) > MAX_POOL_SIZE:
        raise BlobError(f"string pool too large: {len(pool)} exceeds {MAX_POOL_SIZE}")

    blob = bytearray()
    blob += BLOB_HEADER.pack(BLOB_SIGNATURE, BLOB_VERSION, len(entries), len(pool))
    blob += b"".join(struct.pack("<Q", key) for key, _ in entries)
    blob += b"".join(struct.pack("<I", offset) for offset in offsets)
    blob += pool

    return bytes(blob)


def _require_text(text: str, field: str) -> None:
    if not text:
        raise BlobError(f"empty {field}")
    if CONTEXT_SEPARATOR in text:
        raise BlobError(f"{field} contains U+001F, which separates context from text: {text!r}")


# Translation rules
#
# A translation is not free text: it is formatted by the program at runtime and rendered into a
# dialog measured for the English string. These are the structural properties it has to keep.
# compile.py applies them to a locale and extract.py to a translation dictionary, so an entry
# cannot pass one path and fail the other.
#

# printf specifiers, matching what _vscwprintf accepts.
SPECIFIER = re.compile(
    r"%(?:\d+\$)?[-+ #0]*(?:\*|\d+)?(?:\.(?:\*|\d+))?(?:hh|h|ll|l|L|j|z|t|q)?[diouxXeEfgGaAcspn%]"
)

# Positional parameters are rejected rather than translated: _vscwprintf does not support them,
# so a reordered translation would print the arguments in the wrong slots at runtime with no
# error reported anywhere.
POSITIONAL = re.compile(r"%\d+\$")

# The character phlib puts between a menu label and its shortcut hint.
SHORTCUT_SEPARATOR = "\b"


def format_specifiers(text: str) -> list[str]:
    """Returns the printf specifiers in ``text``, in order."""
    return [match.group(0) for match in SPECIFIER.finditer(text) if match.group(0) != "%%"]


def escape_for_display(text: str) -> str:
    """Shows control characters as their escapes so a message fits on one line.

    A raw backspace is invisible or garbles a log line, and a raw newline splits the entry in
    two. The shortcut separator is shown as ``\\b``, the same form it takes in the PO file a
    translator edits. repr() is not used because it would escape the backslash itself.
    """
    return (
        text.replace("\\", "\\\\")
        .replace(SHORTCUT_SEPARATOR, "\\b")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
        .replace("\r", "\\r")
    )


def display(text: str) -> str:
    """Renders a message for a report, quoted and escaped for a single line."""
    return f"'{escape_for_display(text)}'"


def marker_problems(source: str, translation: str) -> list[str]:
    """Returns problems with markers the translation must share with the English text.

    The messages name the source text, so a report is actionable without opening the file.
    """
    problems: list[str] = []
    label = display(source)

    if POSITIONAL.search(translation):
        problems.append(
            f"{label}: positional parameters (%1$s) are not supported by phlib's formatter; "
            "keep the arguments in the same order as the English text"
        )

    if format_specifiers(source) != format_specifiers(translation):
        problems.append(
            f"{label}: format specifiers differ (source: {format_specifiers(source)}, "
            f"translation: {format_specifiers(translation)})"
        )

    if source.count(SHORTCUT_SEPARATOR) != translation.count(SHORTCUT_SEPARATOR):
        problems.append(
            f"{label}: shortcut separator (\\b) count changed; it is part of the lookup key "
            "and separates a menu label from its shortcut"
        )

    if source.count("&") != translation.count("&"):
        problems.append(
            f"{label}: accelerator ampersand count changed; the translation must keep exactly "
            "the ones the English text has"
        )

    return problems
