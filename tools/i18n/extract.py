#!/usr/bin/env python3
#
# Copyright (c) 2022 Winsider Seminars & Solutions, Inc.  All rights reserved.
#
# This file is part of System Informer.
#
"""Extract UI strings and update POT and PO catalogues."""

from __future__ import annotations

import argparse
import os
import re
import sys

# Run as a script from CI with isolated mode, which does not put this directory on sys.path.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import catalog  # noqa: E402

SOURCE_ROOTS = ("SystemInformer", "phlib", "plugins", "tools/peview")
DIALOGS = {
    "SystemInformer.rc": {
        "IDD_OPTIONS", "IDD_OPTGENERAL", "IDD_OPTADVANCED", "IDD_OPTHIGHLIGHTING",
        "IDD_OPTTRAYICON", "IDD_OPTGRAPHS", "IDD_PLUGINS",
        "IDD_PROCGENERAL", "IDD_PROCSTATISTICS", "IDD_PROCPERFORMANCE", "IDD_PROCTHREADS",
        "IDD_PROCMODULES", "IDD_PROCMEMORY", "IDD_PROCINFORMER", "IDD_PROCENVIRONMENT",
        "IDD_PROCHANDLES", "IDD_OBJTOKEN", "IDD_PROCSERVICES", "IDD_PROCWMIPROVIDERS",
        "IDD_PROCVDMHOST", "IDD_THRDSTACK", "IDD_SYSINFO_MEM", "IDD_SYSINFO_MEMPANEL",
        "IDD_MEMLISTS",
    },
    "AgentTools.rc": {"IDD_OPTIONS", "IDD_OPTIONS_AGENTS"},
    "ExtendedNotifications.rc": {"IDD_PROCESSES", "IDD_SERVICES", "IDD_DEVICES", "IDD_LOGGING"},
    "ExtendedTools.rc": {"IDD_OPTIONS", "IDD_PROCDISK", "IDD_PROCGPU", "IDD_PROCNET"},
    "HardwareDevices.rc": {
        "IDD_DISKDRIVE_OPTIONS", "IDD_GPUDEVICE_OPTIONS",
        "IDD_NETADAPTER_OPTIONS", "IDD_RAPLDEVICE_OPTIONS",
    },
    "NetworkTools.rc": {"IDD_OPTIONS"},
    "OnlineChecks.rc": {"IDD_OPTIONS"},
    "ToolStatus.rc": {"IDD_OPTIONS"},
    "Updater.rc": {"IDD_OPTIONS"},
    "UserNotes.rc": {"IDD_OPTIONS", "IDD_PROCCOMMENT"},
    "WindowExplorer.rc": {"IDD_WNDLIST"},
}
_RESOURCE_DIALOG = re.compile(r"^\s*(IDD_\w+)\s+DIALOG(?:EX)?\b")
_RESOURCE_LABEL = re.compile(
    r'^\s*(CAPTION|LTEXT|CTEXT|RTEXT|CONTROL|GROUPBOX|PUSHBUTTON|DEFPUSHBUTTON)'
    r'\s+"((?:[^"\\]|""|\\.)*)"'
)
_RESOURCE_CONTROL_CLASS = re.compile(r'\s*,\s*[^,\n]+,\s*"(?:Button|Static)"', re.IGNORECASE)

# Argument positions (zero based) that carry user-visible text, per function.
_TEXT_ARGUMENTS = {
    # PhShowMessage(WindowHandle, Type, Format, ...)
    "PhShowMessage": (2,),
    # PhShowMessage2(WindowHandle, Buttons, Icon, Title, Format, ...)
    "PhShowMessage2": (3, 4),
    # PhShowMessageOneTime(WindowHandle, Buttons, Icon, Title, Format, ...)
    "PhShowMessageOneTime": (3, 4),
    # PhShowMessageOneTime2(WindowHandle, Buttons, Icon, Title, Checked, Format, ...)
    "PhShowMessageOneTime2": (3, 5),
    # PhShowError(WindowHandle, Format, ...) and friends expand to PhShowMessage.
    "PhShowError": (1,),
    "PhShowWarning": (1,),
    "PhShowInformation": (1,),
    # PhShowError2(WindowHandle, Title, Format, ...)
    "PhShowError2": (1, 2),
    "PhShowWarning2": (1, 2),
    "PhShowInformation2": (1, 2),
    # PhShowStatus(WindowHandle, Message, Status, Win32Result)
    "PhShowStatus": (1,),
    "PhShowStatusHR": (1,),
    "PhShowContinueStatus": (1,),
    # PhSetWindowText(WindowHandle, Text)
    "PhSetWindowText": (1,),
    "PhSetGroupBoxText": (1,),
    "PhOptionsCreateSection": (0,),
    "PhOptionsCreateSectionAdvanced": (0,),
    "optionsEntry->CreateSection": (0,),
    "PhMwpCreateInternalPage": (0,),
}

# Menu text is always argument 2 of PhCreateEMenuItem(Flags, Id, Text, ...).
_MENU_ARGUMENTS = {
    "PhCreateEMenuItem": (2,),
    "PhCreateEMenuItemCallback": (2,),
    "PhPluginCreateEMenuItem": (3,),
}

# Tree header text is always argument 3 of PhAddTreeNewColumn(hwnd, id, Visible, Text, ...).
_COLUMN_FUNCTIONS = ("PhAddTreeNewColumn", "PhAddTreeNewColumnEx", "PhAddTreeNewColumnEx2")
_COLUMN_TEXT_ARGUMENT = 3

_C_STRING_FULL = re.compile(r'^L"((?:[^"\\]|\\.)*)"$')
_TR_MARKER = re.compile(r'\b(?:PhTr|PhTrLiteral)\s*\(\s*L"((?:[^"\\]|\\.)*)"')
_TR_CONTEXT_MARKER = re.compile(
    r'\bPhTrC\s*\(\s*L"((?:[^"\\]|\\.)*)"\s*,\s*L"((?:[^"\\]|\\.)*)"'
)

_SKIP_STRING = re.compile(r"^%[\d.*#hlLqjzt]*[diouxXeEfgGaAcspn]+$")

# Literals that are paths, file filters or globs rather than UI text. Three shapes identify
# them, and each is anchored so ordinary message text cannot match:
#
#   * a drive letter or a URL scheme at the start: "C:\\Windows", "file://%s";
#   * a bare file name with an extension: "setup.exe", "readme.txt";
#   * a token with no spaces at all that contains a glob or path character: "*.exe;*.sys".
#
# The no-spaces condition on the last one is what separates it from a sentence. Treating a '?'
# anywhere as a wildcard silently removed every question the program asks, including "Are you
# sure you want to %s?"; requiring the whole literal to be space-free makes "*.exe;*.sys" match
# while a question cannot. Angle brackets are not path characters either: "<section
# placeholder>" is a real menu label.
_LOOKS_LIKE_PATH = re.compile(
    r"^[A-Za-z]:"
    r"|^[A-Za-z][A-Za-z0-9+.-]*://"
    r"|^[A-Za-z0-9_-]+\.[A-Za-z0-9]{1,5}$"
    r"|^[^\s]*[*?\\|][^\s]*$"
)

_NOT_TRANSLATABLE = {"", " ", ". ", "&", "-", "...", "…"}

# Header fields for a locale created from scratch. A translator's tool may add its own; an
# existing header is always kept as-is.
LOCALE_NAMES = {
    "ar": "Arabic",
    "cs": "Czech",
    "da": "Danish",
    "de": "German",
    "es": "Spanish",
    "fa": "Persian",
    "fi": "Finnish",
    "fr": "French",
    "he": "Hebrew",
    "hi": "Hindi",
    "hu": "Hungarian",
    "id": "Indonesian",
    "it": "Italian",
    "ja": "Japanese",
    "ko": "Korean",
    "nb": "Norwegian Bokmål",
    "nl": "Dutch",
    "pl": "Polish",
    "pt-BR": "Portuguese (Brazil)",
    "pt-PT": "Portuguese (Portugal)",
    "ro": "Romanian",
    "ru": "Russian",
    "sk": "Slovak",
    "sv": "Swedish",
    "th": "Thai",
    "tr": "Turkish",
    "uk": "Ukrainian",
    "vi": "Vietnamese",
    "zh-CN": "Chinese (Simplified)",
    "zh-TW": "Chinese (Traditional)",
}


class SourceError(Exception):
    """Raised when a source file cannot be read or parsed."""


# Reading C source


def iter_sources(root: str):
    for base in SOURCE_ROOTS:
        directory = os.path.join(root, base)

        if not os.path.isdir(directory):
            continue

        for dirpath, dirnames, filenames in os.walk(directory):
            # Both lists must be sorted. os.walk returns them in filesystem order, which differs
            # between Windows and Linux, and that order decides the order of the "#:" reference
            # lines in each entry. Left unsorted, the template regenerates differently on each
            # platform and CI reports it as stale.
            dirnames[:] = sorted(
                name
                for name in dirnames
                if name not in {"bin", "obj", "bin-signed", "thirdparty", "resources", "sdk"}
            )

            for filename in sorted(filenames):
                if filename.endswith((".c", ".cpp")) or filename in DIALOGS:
                    yield os.path.join(dirpath, filename)


_SIMPLE_ESCAPES = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    '"': '"',
    "'": "'",
    "\\": "\\",
    "0": "\0",
    "a": "\a",
    "b": "\b",
    "f": "\f",
    "v": "\v",
    "?": "?",
}


def unescape_c(text: str) -> str:
    """Resolves C escape sequences to the characters the compiler would produce.

    This has to be exact: the string hashed at runtime is the compiled one, so a mismatch here
    would produce a translation that never matches. In particular ``\\b`` is the backspace that
    phlib uses as the menu shortcut separator, not a literal backslash.
    """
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
            result.append("\\")
            break

        escape = text[index]

        if escape in _SIMPLE_ESCAPES:
            result.append(_SIMPLE_ESCAPES[escape])
            index += 1
            continue

        if escape == "x":
            # Hexadecimal escape, one or more digits.
            index += 1
            start = index
            while index < length and text[index] in "0123456789abcdefABCDEF":
                index += 1
            result.append("\\x" if start == index else chr(int(text[start:index], 16)))
            continue

        if escape in "01234567":
            # Octal escape, up to three digits.
            start = index
            while index < length and index - start < 3 and text[index] in "01234567":
                index += 1
            result.append(chr(int(text[start:index], 8)))
            continue

        # Unknown escape: keep it verbatim rather than dropping characters.
        result.append("\\" + escape)
        index += 1

    return "".join(result)


def skip_literal(text: str, index: int) -> int:
    """Returns the index just past the string literal or character literal at ``index``."""
    quote = text[index]
    index += 1

    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == quote:
            return index + 1
        index += 1

    return index


def skip_comment(text: str, index: int) -> int:
    """Returns the index just past the comment starting at ``index``, or ``index`` unchanged."""
    if text.startswith("//", index):
        end = text.find("\n", index)
        return len(text) if end < 0 else end
    if text.startswith("/*", index):
        end = text.find("*/", index + 2)
        return len(text) if end < 0 else end + 2
    return index


def split_arguments(text: str, open_paren: int) -> tuple[list[tuple[int, int]], int] | None:
    """Splits the argument list of the call whose '(' is at ``open_paren``.

    Returns the (start, end) span of each top-level argument and the index just past the closing
    parenthesis, or None when the call is unterminated (for example when the expression is split
    across a macro).

    Nested calls, string literals, character literals and comments are skipped, so a comma
    inside any of them does not split an argument.
    """
    arguments: list[tuple[int, int]] = []
    depth = 0
    argument_start = open_paren + 1
    index = open_paren

    while index < len(text):
        char = text[index]

        comment_end = skip_comment(text, index)
        if comment_end != index:
            index = comment_end
            continue

        if char in "\"'":
            index = skip_literal(text, index)
            continue

        if char in "([{":
            depth += 1
            index += 1
            continue

        if char in ")]}":
            depth -= 1

            if depth == 0:
                if text[argument_start:index].strip():
                    arguments.append((argument_start, index))
                return arguments, index + 1

            index += 1
            continue

        if char == "," and depth == 1:
            arguments.append((argument_start, index))
            argument_start = index + 1

        index += 1

    return None


def find_calls(text: str, names: tuple[str, ...]):
    """Yields (name, arguments, line) for each call to one of ``names``."""
    pattern = re.compile(r"\b(" + "|".join(map(re.escape, names)) + r")\s*\(")

    for match in pattern.finditer(text):
        # Skip macro definitions: the name is followed by "(" but the list is parameters.
        line_start = text.rfind("\n", 0, match.start()) + 1
        prefix = text[line_start:match.start()].strip()
        if prefix.startswith("#define") or prefix.startswith("# define"):
            continue

        result = split_arguments(text, match.end() - 1)
        if not result:
            continue

        arguments, _ = result
        yield match.group(1), arguments, text.count("\n", 0, match.start()) + 1


def literal_from_span(text: str, span: tuple[int, int]) -> str | None:
    """Returns the unescaped contents when the argument is exactly one wide literal."""
    match = _C_STRING_FULL.match(text[span[0]:span[1]].strip())
    return unescape_c(match.group(1)) if match else None


def is_translatable(text: str) -> bool:
    if text in _NOT_TRANSLATABLE or _SKIP_STRING.match(text):
        return False
    if not any(char.isalpha() for char in text):
        return False
    # Bare lower-case identifiers are configuration keys, object type names or setting names.
    # They are passed as literals but carry no meaning to translate.
    if re.fullmatch(r"[A-Za-z0-9_]+", text) and not text[0].isupper():
        return False
    # File filters, paths and globs. This is deliberately narrow: an earlier rule rejected
    # anything short without a space, which silently dropped real labels such as "Name",
    # "&Copy", "Customize...", "N/A" and "UTF-8" and left them untranslatable.
    if _LOOKS_LIKE_PATH.search(text):
        return False
    return True


# Building the catalogue


def extract_file(path: str, stats: dict) -> list[tuple[int, str | None, str]]:
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            text = handle.read()
    except (IOError, UnicodeDecodeError) as error:
        raise SourceError(f"{path}: {error}") from error

    if dialogs := DIALOGS.get(os.path.basename(path)):
        return extract_dialog_resources(text, dialogs)

    return extract_file_text(text, stats)


def extract_dialog_resources(text: str, dialogs: set[str]) -> list[tuple[int, str | None, str]]:
    """Extract captions and Static/Button labels translated during dialog initialization."""
    found = []
    lines = text.splitlines()
    in_dialog = False

    for index, line in enumerate(lines):
        if dialog := _RESOURCE_DIALOG.match(line):
            in_dialog = dialog[1] in dialogs
        elif in_dialog and line.strip() == "END":
            in_dialog = False
        elif in_dialog and (match := _RESOURCE_LABEL.match(line)):
            if match[1] == "CONTROL":
                tail = line[match.end():] + "\n" + "".join(lines[index + 1:index + 2])
                if not _RESOURCE_CONTROL_CLASS.match(tail):
                    continue

            literal = unescape_c(match[2].replace('""', '"'))
            if match[1] in ("LTEXT", "CTEXT", "RTEXT") and "NOT WS_VISIBLE" in line:
                continue
            if literal != "Static" and is_translatable(literal):
                found.append((index + 1, None, literal))

    return found


def extract_file_text(text: str, stats: dict) -> list[tuple[int, str | None, str]]:
    """Returns (line, context, literal) for every translatable literal in one source file."""
    found: list[tuple[int, str | None, str]] = []

    # Every funnel is "find these calls, take the text argument, catalogue it if it is a
    # translatable literal". One table avoids three copies of the same accounting.
    funnels = (
        ("message", tuple(_TEXT_ARGUMENTS), _TEXT_ARGUMENTS),
        ("column", _COLUMN_FUNCTIONS, {name: (_COLUMN_TEXT_ARGUMENT,) for name in _COLUMN_FUNCTIONS}),
        ("menu", tuple(_MENU_ARGUMENTS), _MENU_ARGUMENTS),
    )

    counters = dict.fromkeys(("menu", "column", "message", "explicit", "skipped", "dynamic"), 0)
    counters.update(stats)

    for kind, names, positions in funnels:
        for name, arguments, line in find_calls(text, names):
            for position in positions[name]:
                if position >= len(arguments):
                    counters["skipped"] += 1
                    continue

                literal = literal_from_span(text, arguments[position])

                if literal is None:
                    # The argument is a runtime expression; it cannot be catalogued statically.
                    counters["dynamic"] += 1
                    continue

                if not is_translatable(literal):
                    counters["skipped"] += 1
                    continue

                counters[kind] += 1
                found.append((line, None, literal))

    for match in _TR_CONTEXT_MARKER.finditer(text):
        counters["explicit"] += 1
        found.append(
            (
                text.count("\n", 0, match.start()) + 1,
                unescape_c(match.group(1)),
                unescape_c(match.group(2)),
            )
        )

    for match in _TR_MARKER.finditer(text):
        counters["explicit"] += 1
        found.append((text.count("\n", 0, match.start()) + 1, None, unescape_c(match.group(1))))

    stats.update(counters)

    return found


def build_catalogue(root: str) -> tuple[dict[str, catalog.Entry], dict]:
    """Scans the sources and returns the message entries keyed by msgid, plus counters."""
    entries: dict[str, catalog.Entry] = {}
    stats = dict.fromkeys(
        ("menu", "column", "message", "explicit", "skipped", "dynamic", "files"), 0
    )

    for path in iter_sources(root):
        stats["files"] += 1

        for line, context, literal in extract_file(path, stats):
            reference = f"{os.path.relpath(path, root).replace(os.sep, '/')}:{line}"
            msgid = literal

            if context is not None:
                if catalog.CONTEXT_SEPARATOR in literal:
                    raise SourceError(
                        f"{reference}: literal contains U+001F, which is reserved for contexts"
                    )
                msgid = f"{context}{catalog.CONTEXT_SEPARATOR}{literal}"

            if msgid not in entries:
                entries[msgid] = catalog.Entry(msgid=msgid)

            if reference not in entries[msgid].references:
                entries[msgid].references.append(reference)

    # Keep POT output independent of filesystem traversal order.
    for entry in entries.values():
        entry.references.sort()

    return entries, stats


def read_entries(path: str) -> dict[str, catalog.Entry]:
    """Read messages keyed by msgid, including entries with legacy msgctxt fields."""
    with open(path, "r", encoding="utf-8") as handle:
        return {entry.msgid: entry for entry in catalog.parse(handle.read()) if entry.msgid}


# Writing


def write_template(args: argparse.Namespace) -> int:
    entries, stats = build_catalogue(args.root)

    # A message that left the sources becomes obsolete rather than being deleted, so a
    # translation is not lost when a call site is temporarily commented out.
    previous = read_entries(args.output) if os.path.exists(args.output) else {}

    for key, old in previous.items():
        if key in entries:
            entries[key].comments = old.comments
        else:
            old.obsolete = True
            entries[key] = old

    _write(args.output, list(entries.values()), catalog.DEFAULT_HEADER)

    if not args.quiet:
        print(
            f"scanned {stats['files']} files: "
            f"{stats['menu']} menu, {stats['column']} column, {stats['message']} message, "
            f"{stats['explicit']} explicit, {stats['dynamic']} dynamic (not catalogued)"
        )
        print(f"wrote {sum(1 for e in entries.values() if not e.obsolete)} messages to {args.output}")

    return 0


def locale_header(name: str) -> str:
    return (
        f"Project-Id-Version: System Informer\n"
        f"MIME-Version: 1.0\n"
        f"Content-Type: text/plain; charset=UTF-8\n"
        f"Content-Transfer-Encoding: 8bit\n"
        f"Language: {name}\n"
        f"X-Language-Name: {LOCALE_NAMES.get(name, name)}\n"
        f"X-Generator: tools/i18n/extract.py\n"
    )


def write_locale(args: argparse.Namespace) -> int:
    template = read_entries(args.template) if os.path.exists(args.template) else {}
    name = os.path.splitext(os.path.basename(args.locale))[0]

    existing = read_entries(args.locale) if os.path.exists(args.locale) else {}
    header = locale_header(name)

    if existing:
        with open(args.locale, "r", encoding="utf-8") as handle:
            header = catalog.parse_header(handle.read()) or header

    merged: list[catalog.Entry] = []
    added = 0

    for key, source in template.items():
        old = existing.pop(key, None)

        if old is None:
            merged.append(
                catalog.Entry(
                    msgid=source.msgid, msgctxt=source.msgctxt, references=list(source.references)
                )
            )
            added += 1
            continue

        # Update source references while keeping the translation and notes.
        old.references = list(source.references)
        old.msgctxt = source.msgctxt
        old.obsolete = False
        merged.append(old)

    for entry in existing.values():
        entry.obsolete = True
        merged.append(entry)

    _write(args.locale, merged, header)

    if not args.quiet:
        translated = sum(1 for entry in merged if entry.translated)
        print(f"{len(merged)} messages ({added} new, {translated} translated) -> {args.locale}")

    return 0


def _write(path: str, entries: list[catalog.Entry], header: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(catalog.write(entries, header))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Extract translatable UI text and maintain message files"
    )
    parser.add_argument("--root", default=".", help="repository root")
    parser.add_argument("--output", help="path of the .pot template to write")
    parser.add_argument("--locale", help="locale .po file to create or refresh")
    parser.add_argument(
        "--template",
        default=os.path.join("i18n", "messages.pot"),
        help="template to read when refreshing a locale",
    )
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    if bool(args.output) == bool(args.locale):
        print("error: pass exactly one of --output and --locale", file=sys.stderr)
        return 1

    try:
        return write_locale(args) if args.locale else write_template(args)
    except (SourceError, IOError, OSError, catalog.PoError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
