#!/usr/bin/env python3
#
# Copyright (c) 2022 Winsider Seminars & Solutions, Inc.  All rights reserved.
#
# This file is part of System Informer.
#
"""Validate a locale and optionally write its translation blob."""

from __future__ import annotations

import argparse
import ast
import os
import sys

# Run as a script from CI with isolated mode, which does not put this directory on sys.path.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import catalog  # noqa: E402

# Reading a locale


class Locale:
    """A parsed locale file: its header fields and its live message entries."""

    def __init__(self, path: str, text: str):
        self.path = path
        self.name = os.path.splitext(os.path.basename(path))[0]
        self.header = catalog.parse_header(text)

        # The header entry has an empty msgid and carries metadata only.
        self.entries = [entry for entry in catalog.parse(text) if entry.msgid]

    @property
    def live(self) -> list[catalog.Entry]:
        return [entry for entry in self.entries if not entry.obsolete]

    @property
    def translated(self) -> list[catalog.Entry]:
        return [entry for entry in self.live if entry.translated]

    @property
    def missing(self) -> list[catalog.Entry]:
        return [entry for entry in self.live if not entry.msgstr and not entry.fuzzy]

    @property
    def fuzzy(self) -> list[catalog.Entry]:
        return [entry for entry in self.live if entry.fuzzy]


def read_locale(path: str) -> Locale:
    with open(path, "r", encoding="utf-8") as handle:
        return Locale(path, handle.read())


def header_fields(header: str) -> dict[str, str]:
    """Splits a header block into its ``Name: value`` fields, keeping the first of each name."""
    fields: dict[str, str] = {}

    for line in header.split("\n"):
        name, separator, value = line.partition(":")
        if separator:
            fields.setdefault(name.strip(), value.strip())

    return fields


# Validation


def validate(locale: Locale) -> list[str]:
    """Returns every problem in a locale, one message per problem."""
    problems: list[str] = []

    fields = header_fields(locale.header)

    if not locale.header:
        problems.append(f"{locale.path}: file has no header entry")
    elif "Language" not in fields:
        problems.append(f"{locale.path}: header must contain 'Language: {locale.name}'")
    elif fields["Language"] != locale.name:
        problems.append(
            f"{locale.path}: header says 'Language: {fields['Language']}' but the file is named "
            f"'{locale.name}', so the loader would look for the wrong DLL"
        )

    # Anything that would reach the blob must survive runtime formatting. A fuzzy or
    # untranslated entry is deliberately incomplete, so it is skipped rather than reported.
    for entry in locale.translated:
        for problem in catalog.marker_problems(entry.msgid, entry.msgstr):
            problems.append(f"{locale.path}: {problem}")

    problems.extend(_conflicts(locale))

    return problems


def _conflicts(locale: Locale) -> list[str]:
    """Reports a literal translated two different ways under one key.

    The blob key is the English text, so the PO msgctxt (the source area) cannot separate two
    translations of the same literal: only one would ever be reached. Report it instead of
    letting the later entry silently win. A literal that genuinely needs two translations gets
    a context from PhTrC, which is folded into the msgid and so becomes a different key.
    """
    seen: dict[tuple[str | None, str], str] = {}
    problems: list[str] = []

    for entry in locale.translated:
        context, text = split_context(entry.msgid)
        key = (context, text)
        previous = seen.get(key)

        if previous is None:
            seen[key] = entry.msgstr
        elif previous != entry.msgstr:
            label = catalog.display(text) if context is None else f"[{context}] {text!r}"
            problems.append(
                f"{locale.path}: {label} is translated differently in two places and the "
                f"lookup key is the English text: {previous!r} vs {entry.msgstr!r}"
            )

    return problems


def split_context(msgid: str) -> tuple[str | None, str]:
    """Splits a "Context<US>Text" msgid back into its parts."""
    if catalog.CONTEXT_SEPARATOR in msgid:
        context, _, text = msgid.partition(catalog.CONTEXT_SEPARATOR)
        return context, text
    return None, msgid


def collect(locale: Locale) -> tuple[dict[str, str], dict[tuple[str, str], str]]:
    """Groups a locale's translations the way the blob keys them."""
    messages: dict[str, str] = {}
    contextual: dict[tuple[str, str], str] = {}

    for entry in locale.translated:
        context, text = split_context(entry.msgid)

        if context is None:
            messages.setdefault(text, entry.msgstr)
        else:
            contextual.setdefault((context, text), entry.msgstr)

    return messages, contextual


# Dictionary seeding


def read_dictionary(path: str) -> dict[str, str]:
    """Loads TRANSLATIONS from a dictionary file, without executing anything but the literal.

    The file is parsed rather than imported: it is a contributor's data file, and running
    arbitrary code to read a dict would be a strange thing to do in CI.
    """
    try:
        with open(path, "r", encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
    except (IOError, OSError, SyntaxError) as error:
        raise catalog.PoError(f"{path}: {error}") from error

    translations: dict[str, str] = {}

    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue

        for key, value in zip(node.keys, node.values):
            if not isinstance(key, ast.Constant) or not isinstance(value, ast.Constant):
                raise catalog.PoError(
                    f"{path}:{getattr(key, 'lineno', '?')}: entry is not a string literal"
                )
            if key.value in translations:
                raise catalog.PoError(f"{path}:{key.lineno}: duplicate key {key.value!r}")
            translations[key.value] = value.value

    if not translations:
        raise catalog.PoError(f"{path}: defines no TRANSLATIONS entries")

    return translations


def seed(locale: Locale, path: str, translations: dict[str, str], overwrite: bool) -> int:
    """Fills a locale's empty translations from a dictionary, writing the file back.

    Only empty entries are filled unless ``overwrite`` is given, so a translator may edit the PO
    directly without losing the change the next time the dictionary is applied.

    Returns the number of entries filled.
    """
    filled = 0

    for entry in locale.entries:
        if entry.obsolete or (entry.msgstr and not overwrite):
            continue

        translation = translations.get(entry.msgid)

        if translation is None:
            continue

        entry.msgstr = translation

        # A translation that just arrived should not stay flagged as fuzzy.
        if "fuzzy" in entry.flags:
            entry.flags.remove("fuzzy")

        filled += 1

    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(catalog.write(locale.entries, locale.header))

    return filled


def dictionary_problems(path: str, translations: dict[str, str], known: set[str]) -> list[str]:
    """Checks a dictionary against the message template and the marker rules."""
    problems: list[str] = []

    for english, translated in translations.items():
        if not translated:
            problems.append(f"{path}: {english!r}: empty translation")
            continue
        for problem in catalog.marker_problems(english, translated):
            problems.append(f"{path}: {problem}")
        # A key that is not in the template looks translated but never applies.
        if english not in known:
            problems.append(
                f"{path}: {english!r}: not in the message template, so this translation "
                "never applies"
            )

    return problems


# Entry point


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a locale and compile it into an i18n blob",
        epilog="With several inputs, every locale is validated and nothing is written.",
    )
    parser.add_argument("locales", nargs="+", help="locale .po files")
    parser.add_argument("-o", "--output", help="blob file to write (requires one locale)")
    parser.add_argument("--check", action="store_true", help="validate only; the default")
    parser.add_argument(
        "--allow-empty",
        action="store_true",
        help="write an empty blob instead of failing when nothing is translated",
    )
    parser.add_argument("--missing", action="store_true", help="list untranslated messages")
    parser.add_argument("--limit", type=int, default=40, help="maximum missing to list")
    parser.add_argument("--dictionary", help="fill empty translations from this dictionary")
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="with --dictionary, replace existing translations too",
    )
    parser.add_argument("--template", help="messages.pot to check dictionary keys against")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    if args.output and (len(args.locales) != 1 or args.check):
        print("error: --output takes exactly one locale and no --check", file=sys.stderr)
        return 1

    if args.dictionary and len(args.locales) != 1:
        print("error: --dictionary takes exactly one locale", file=sys.stderr)
        return 1

    # A second positional argument is almost always a blob path written the way the old
    # interface took it. Say so rather than trying to parse the blob as a locale.
    for path in args.locales[1:]:
        if path.endswith(".bin"):
            print(
                f"error: {path} looks like a blob output; pass it with -o/--output",
                file=sys.stderr,
            )
            return 1

    try:
        locales = [read_locale(path) for path in args.locales]
    except (IOError, OSError, catalog.PoError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    if args.dictionary:
        return _run_dictionary(args, locales[0])

    problems: list[str] = []

    for locale in locales:
        problems.extend(validate(locale))

    if problems:
        for problem in problems:
            print(f"error: {problem}", file=sys.stderr)
        print(f"{len(problems)} problem(s) across {len(locales)} locale(s)", file=sys.stderr)
        return 3

    if args.missing:
        for locale in locales:
            print(f"## {locale.name}: {len(locale.missing)} missing")
            print()
            for entry in locale.missing[: args.limit]:
                print(f"- `{catalog.escape_for_display(entry.msgid)}`")
            if len(locale.missing) > args.limit:
                print(f"- ... and {len(locale.missing) - args.limit} more")
            print()
        return 0

    if args.output:
        return _write_blob(args, locales[0])

    _report(locales, args.quiet)
    return 0


def _write_blob(args: argparse.Namespace, locale: Locale) -> int:
    messages, contextual = collect(locale)

    if not messages and not contextual and not args.allow_empty:
        print(
            "error: no translated messages, the blob would be empty. "
            "Pass --allow-empty to write it anyway.",
            file=sys.stderr,
        )
        return 1

    try:
        blob = catalog.build_blob(messages, contextual)
    except catalog.BlobError as error:
        print(f"error: {error}", file=sys.stderr)
        return 3

    with open(args.output, "wb") as handle:
        handle.write(blob)

    if not args.quiet:
        print(
            f"{len(locale.translated)} translated, {len(locale.missing)} untranslated, "
            f"{len(locale.fuzzy)} fuzzy, {len(blob)} byte blob -> {args.output}"
        )

    return 0


def _run_dictionary(args: argparse.Namespace, locale: Locale) -> int:
    try:
        translations = read_dictionary(args.dictionary)
    except catalog.PoError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    problems: list[str] = []

    if args.template:
        try:
            with open(args.template, "r", encoding="utf-8") as handle:
                known = {entry.msgid for entry in catalog.parse(handle.read()) if entry.msgid}
        except (IOError, OSError, catalog.PoError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        problems.extend(dictionary_problems(args.dictionary, translations, known))

    filled = seed(locale, locale.path, translations, args.overwrite)

    for problem in problems:
        print(f"error: {problem}", file=sys.stderr)

    if not args.quiet:
        print(f"{filled} translation(s) written to {locale.path}")

    if problems:
        print(f"{len(problems)} problem(s) in {args.dictionary}", file=sys.stderr)
        return 3

    return 0


def _report(locales: list[Locale], quiet: bool) -> None:
    """Prints a coverage table, the maintainer-facing view of the translation effort."""
    if quiet:
        return

    print("| Locale | Translated | Missing | Fuzzy | Coverage |")
    print("|--------|-----------:|--------:|------:|---------:|")

    for locale in locales:
        live = len(locale.live)
        coverage = (len(locale.translated) / live * 100) if live else 0.0
        print(
            f"| {locale.name} | {len(locale.translated)} | {len(locale.missing)} | "
            f"{len(locale.fuzzy)} | {coverage:.1f}% |"
        )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
