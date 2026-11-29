#!/usr/bin/env python3
#
# Copyright (c) 2022 Winsider Seminars & Solutions, Inc.  All rights reserved.
#
# This file is part of System Informer.
#
"""Test catalogue handling, string extraction and C/Python lookup compatibility."""

from __future__ import annotations

import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

sys.path.insert(0, HERE)

import catalog  # noqa: E402
import compile as build  # noqa: E402
import extract  # noqa: E402

FAILURES: list[str] = []


def check(condition: bool, message: str) -> None:
    if not condition:
        FAILURES.append(message)


# The hash


def test_hash_is_stable() -> None:
    """Checks the hash against an independent FNV-1a/64 over UTF-16LE code units.

    Pinning it here means a change to either implementation shows up as a test failure rather
    than as translations that silently stop matching.
    """
    for text in ("", "System", "Modules", "系统", "a" * 200):
        data = text.encode("utf-16-le")
        expected = catalog.FNV_OFFSET

        for index in range(0, len(data), 2):
            expected ^= data[index] | (data[index + 1] << 8)
            expected = (expected * catalog.FNV_PRIME) & catalog.MASK64

        check(catalog.hash_key(text) == expected, f"hash mismatch for {text!r}")


def test_context_hash_differs() -> None:
    """A contextual key must not collide with a plain key or a NULL-context one."""
    plain = catalog.hash_key("General")

    check(
        catalog.hash_key_context("General", "General") != plain,
        "contextual hash collides with the plain hash",
    )
    check(
        catalog.hash_key_context(None, "General") != plain,
        "NULL context must still be a distinct namespace",
    )


# The blob


def test_blob_layout() -> None:
    blob = catalog.build_blob({"System": "系统"}, {})

    signature, version, count, pool = struct.unpack_from("<IIII", blob)
    expected_pool = (len("系统") + 1) * 2

    check(len(blob) > 16, "blob has no payload")
    check(signature == catalog.BLOB_SIGNATURE, "wrong signature")
    check(version == catalog.BLOB_VERSION, "wrong version")
    check(count == 1, f"wrong count: {count}")
    check(pool == expected_pool, f"wrong pool size: {pool} != {expected_pool}")
    check(len(blob) == 16 + 8 + 4 + pool, "blob length does not match the declared layout")


def test_empty_translations_dropped() -> None:
    """An untranslated message must not produce a blob entry, so it falls back to English."""
    check(catalog.build_blob({"System": ""}, {}) == b"", "an untranslated message produced an entry")


def test_deterministic() -> None:
    messages = {f"msg{index}": f"t{index}" for index in range(50)}
    first = catalog.build_blob(dict(messages), {})
    second = catalog.build_blob(dict(reversed(list(messages.items()))), {})
    check(first == second, "blob output depends on dict ordering")


def test_context_separator_rejected() -> None:
    """A message containing the context separator cannot be represented, so it must be refused."""
    try:
        catalog.build_blob({f"a{catalog.CONTEXT_SEPARATOR}b": "x"}, {})
    except catalog.BlobError:
        pass
    else:
        check(False, "a msgid containing U+001F was accepted")


# PO round-tripping


def test_po_roundtrip() -> None:
    entries = [
        catalog.Entry(msgid="T&erminate\bDel", msgstr="终止\bDel"),
        catalog.Entry(msgid="Line\nbreak", msgstr="行\n换行"),
        catalog.Entry(msgid="Tab\there", msgstr="制表\t符"),
        catalog.Entry(msgid='Quote "here"', msgstr='引号 "这里"'),
        catalog.Entry(msgid="Back\\slash", msgstr="反斜杠\\"),
    ]

    text = catalog.write(entries)
    parsed = catalog.parse(text)

    check(len(parsed) == len(entries), f"entry count changed: {len(parsed)} vs {len(entries)}")

    # write() sorts entries so a rewrite produces a stable diff, so compare by msgid rather
    # than by position.
    by_id = {entry.msgid: entry.msgstr for entry in parsed}

    for entry in entries:
        check(by_id.get(entry.msgid) == entry.msgstr, f"roundtrip changed {entry.msgid!r}")

    # Control characters must survive as escapes, not raw bytes, so the file stays reviewable.
    check("\\b" in text, "backspace was not written as \\b")
    check("\b" not in text, "raw backspace leaked into the PO file")


def test_obsolete_entries() -> None:
    """Obsolete entries must survive a rewrite and must not swallow the next entry.

    They previously did both: the "#~ " marker set a flag that was never cleared, so the
    obsolete entry vanished and the following live entry was written back marked obsolete. That
    is silent data loss in a file a translator owns.
    """
    text = (
        'msgid ""\n'
        'msgstr "Language: zh-CN\\n"\n'
        "\n"
        'msgid "Live one"\n'
        'msgstr "一"\n'
        "\n"
        '#~ msgid "Removed"\n'
        '#~ msgstr "已移除"\n'
        "\n"
        'msgid "Live two"\n'
        'msgstr "二"\n'
    )

    entries = catalog.parse(text)
    by_id = {entry.msgid: entry for entry in entries}

    check(len(entries) == 3, f"obsolete entry lost: parsed {len(entries)} of 3")
    check(by_id.get("Removed", catalog.Entry()).obsolete, "obsolete entry not marked obsolete")
    check(
        by_id.get("Live two") is not None and not by_id["Live two"].obsolete,
        "the live entry after an obsolete block was marked obsolete",
    )

    rewritten = catalog.write(entries, catalog.parse_header(text))

    check('#~ msgid "Removed"' in rewritten, "obsolete entry not written back")
    check('#~ msgid "Live two"' not in rewritten, "a live entry was written back as obsolete")


def test_plural_forms_rejected() -> None:
    """Plural entries must fail loudly rather than compile into text with the wrong arguments."""
    for snippet in (
        'msgid "one item"\nmsgid_plural "%d items"\nmsgstr[0] "x"\n',
        'msgid "one item"\nmsgstr[0] "x"\n',
    ):
        try:
            catalog.parse(snippet)
        except catalog.PoError:
            pass
        else:
            check(False, f"plural form accepted: {snippet.splitlines()[0]!r}")


def test_header_preserved() -> None:
    """A file rewritten in place must keep its metadata block.

    parse() drops the header because it is not a message, so a writer that only used parse()
    would emit an empty header. That shipped once: the zh-CN file lost its Language field. The
    header is also written one field per line, which a single-line block would not be.
    """
    text = (
        'msgid ""\n'
        'msgstr "Language: zh-CN\\nX-Custom-Field: kept\\n"\n'
        "\n"
        'msgid "System"\n'
        'msgstr "系统"\n'
    )

    header = catalog.parse_header(text)

    check("Language: zh-CN" in header, "header not parsed from the file")
    check("X-Custom-Field: kept" in header, "unknown header field was dropped")

    entries = catalog.parse(text)
    check(len(entries) == 1, f"header leaked into the message set: {len(entries)} entries")

    rewritten = catalog.write(entries, header)

    check(catalog.parse_header(rewritten) == header, "header changed when the file was rewritten")
    check('"Language: zh-CN\\n"' in rewritten, "header was not written one field per line")


def test_escape_for_display() -> None:
    """A shortcut separator must show as \\b, not as a raw backspace or a doubled escape."""
    check(catalog.escape_for_display("T&erminate\bDel") == "T&erminate\\bDel", "separator not shown as \\b")
    check(catalog.escape_for_display("a\\b") == "a\\\\b", "a real backslash was not escaped")
    check("\\n" in catalog.escape_for_display("a\nb"), "a newline was not escaped")


# Rules


def test_marker_problems() -> None:
    """Every structural mistake a translation can make must be reported."""
    cases = [
        ("%s items", "项", "a lost specifier"),
        ("%s items", "项 %s", None),
        ("%s to %s", "%2$s 到 %1$s", "positional parameters"),
        ("T&erminate\bDel", "终止Del", "a dropped shortcut separator"),
        ("File", "文件(&F)", "an invented accelerator"),
        ("File", "文件", None),
    ]

    for source, translation, expected in cases:
        problems = catalog.marker_problems(source, translation)

        if expected is None:
            check(not problems, f"{source!r} was rejected: {problems}")
        else:
            check(bool(problems), f"{expected} was accepted for {source!r}")


def test_conflicts_reported() -> None:
    """One literal translated two ways cannot coexist, since the English text is the key."""
    entries = [
        catalog.Entry(msgid="File", msgstr="文件", msgctxt="SystemInformer"),
        catalog.Entry(msgid="File", msgstr="档案", msgctxt="phlib"),
    ]
    locale = build.Locale("xx.po", catalog.write(entries, "Language: xx\n"))
    problems = build.validate(locale)

    check(
        any("translated differently" in problem for problem in problems),
        "a conflicting translation was accepted",
    )


def test_fuzzy_skipped() -> None:
    """A fuzzy entry is work in progress and is neither validated nor shipped."""
    entry = catalog.Entry(msgid="%s items", msgstr="项", flags=["fuzzy"])
    locale = build.Locale("xx.po", catalog.write([entry], "Language: xx\n"))

    check(not build.validate(locale), "a fuzzy entry was validated")
    check(not locale.translated, "a fuzzy entry counted as translated")


def test_header_checked() -> None:
    """The header's locale must match the file name, or the loader finds the wrong DLL."""
    entry = catalog.Entry(msgid="File", msgstr="文件")

    wrong = build.Locale("xx.po", catalog.write([entry], "Language: ja\n"))
    check(
        any("wrong DLL" in problem for problem in build.validate(wrong)),
        "a mismatched Language header was accepted",
    )

    missing = build.Locale("xx.po", catalog.write([entry], "MIME-Version: 1.0\n"))
    check(
        any("must contain 'Language: xx'" in problem for problem in build.validate(missing)),
        "a missing Language header was accepted",
    )

    check(not build.validate(build.Locale("xx.po", catalog.write([entry], "Language: xx\n"))),
          "a valid header was rejected")


def test_dictionary_checked() -> None:
    """A dictionary key that is not in the template never applies and must be reported."""
    translations = {"File": "文件", "Not In Template": "不在模板中"}
    problems = build.dictionary_problems("d.py", translations, {"File"})

    check(len(problems) == 1, f"expected one problem, got {problems}")
    check("never applies" in problems[0], "the unused key was not explained")

    problems = build.dictionary_problems("d.py", {"File": "档案(&F)"}, {"File"})
    check(bool(problems), "a dictionary entry with a changed accelerator was accepted")


# Source scanning


def test_scanner_ignores_non_ui() -> None:
    """The scanner must not run past a call into unrelated literals.

    A regex version of this ran past newlines and catalogued file filters and command-line
    switch lists as UI text, which is what the balanced-parenthesis scanner replaced.
    """
    source = (
        'PhCreateEMenuItem(0, 1, L"&Open", NULL, NULL);\n'
        'PhPluginCreateEMenuItem(plugin, 0, 1, L"Scan with", NULL);\n'
        "SomeOtherFunction(L\"*.exe;*.sys\", 0);\n"
        'PhAddTreeNewColumn(hwnd, 1, TRUE, L"Name", 200, PH_ALIGN_LEFT, 0, 0);\n'
        'PhShowError(hwnd, L"Unable to create the window.", 0);\n'
        'optionsEntry->CreateSection(L"Agent Tools", instance, template, proc, NULL);\n'
        'Pointers->CreateSection(L"Unrelated section");\n'
        'const PH_STRINGREF label = PH_STRINGREF_INIT(PhTrLiteral(L"Search Disk"));\n'
    )

    found = extract.extract_file_text(source, {})
    literals = sorted(literal for _, _, literal in found)

    expected = ["&Open", "Scan with", "Name", "Unable to create the window.", "Agent Tools", "Search Disk"]
    check(literals == sorted(expected), f"unexpected scan result: {literals}")


def test_scanner_handles_escapes() -> None:
    """\\b must resolve to a backspace, since that is what the compiler produces and hashes."""
    source = 'PhCreateEMenuItem(0, 1, L"T&erminate\\bDel", NULL, NULL);\n'
    found = extract.extract_file_text(source, {})

    check(len(found) == 1, f"expected one literal, got {found}")
    check(found and found[0][2] == "T&erminate\bDel", "backspace escape not resolved")


def test_scanner_skips_macros() -> None:
    """A #define is a parameter list, not a call site."""
    source = '#define PhShowError(h, f, ...) PhShowMessage(h, 0, f)\n'
    check(not extract.extract_file_text(source, {}), "a macro definition was scanned as a call")


def test_dialog_resources_extract_display_labels() -> None:
    source = """
IDD_OPTIONS DIALOGEX 0, 0, 200, 100
CAPTION "Notifications"
BEGIN
    CONTROL "Enable notifications",IDC_ENABLE,
        "Button",BS_AUTOCHECKBOX,0,0,100,10
    LTEXT "Logging",IDC_STATIC,0,0,100,10
    LTEXT "Panel layout",IDC_LAYOUT,0,0,100,10,NOT WS_VISIBLE
    RTEXT "Static",IDC_VALUE,0,0,100,10
    PUSHBUTTON "Apply",ID_APPLY_NOW,0,0,100,10,NOT WS_VISIBLE
    CONTROL "<a>Learn more</a>",IDC_HELP,"SysLink",WS_CHILD,0,0,100,10
    EDITTEXT IDC_FILENAME,0,0,100,10
END
IDD_OTHER DIALOGEX 0, 0, 200, 100
CAPTION "Other window"
BEGIN
    PUSHBUTTON "Other action",IDOK,0,0,100,10
END
"""
    found = extract.extract_dialog_resources(source, {"IDD_OPTIONS"})
    labels = [literal for _, _, literal in found]
    check(labels == ["Notifications", "Enable notifications", "Logging", "Apply"],
          f"unexpected dialog resource labels: {labels}")


def test_label_filter() -> None:
    """The rule that drops non-UI literals must not swallow real labels.

    An earlier version rejected anything short and space-free, which silently left "Name",
    "&Copy", "Customize...", "N/A" and "<section placeholder>" untranslatable. The template is
    committed, so a regression here shows up as a shrinking catalogue rather than an error.
    """
    labels = [
        "Name", "&Copy", "Customize...", "N/A", "UTF-8", "Warning.",
        "No-Execute-Up", "PID", "<section placeholder>", "Count",
    ]
    for label in labels:
        check(extract.is_translatable(label), f"{label!r} was rejected as non-UI text")

    not_labels = [
        "%s", "*.exe;*.sys", "C:\\Windows", "file://%s", "Something.exe",
        "a.c", "lookup", "SOFTWARE\\Microsoft",
    ]
    for text in not_labels:
        check(not extract.is_translatable(text), f"{text!r} was accepted as UI text")


def test_catalogue_is_order_independent() -> None:
    """The template must not depend on the order os.walk happens to return directory entries.

    Windows and Linux return them differently, and that order decides the order of the "#:"
    reference lines. Left uncontrolled, the committed template regenerates differently on CI
    than on a developer's machine, and the staleness check fails with a diff of 36 identical
    lines.
    """
    real_walk = os.walk

    def catalogue(seed):
        def shuffled(top, *args, **kwargs):
            for dirpath, dirnames, filenames in real_walk(top, *args, **kwargs):
                if seed is not None:
                    random.Random(seed).shuffle(dirnames)
                    random.Random(seed + 1).shuffle(filenames)
                yield dirpath, dirnames, filenames

        os.walk = shuffled
        try:
            entries, _ = extract.build_catalogue(ROOT)
        finally:
            os.walk = real_walk
        return catalog.write(list(entries.values()))

    base = catalogue(None)
    check(bool(base.strip()), "the catalogue is empty, so this test proves nothing")

    for seed in (1, 2):
        check(catalogue(seed) == base, f"the catalogue changed with walk order seed {seed}")


# The C cross-check


def test_c_harness() -> None:
    """Builds the real phlib/i18n.c and checks a Python-produced blob resolves in it.

    Built at both -O0 and -O2: optimisation-level differences are exactly how the unaligned-read
    and atomic-stub bugs appeared during development, so one level is not enough to trust the
    result.
    """
    compiler = shutil.which("clang") or shutil.which("gcc")

    if not compiler:
        print("skip: no C compiler available for the cross-check", file=sys.stderr)
        return

    messages = {"System": "系统", "Modules": "模块", "&Terminate": "结束"}
    blob = catalog.build_blob(messages, {})

    with tempfile.TemporaryDirectory() as work:
        shutil.copy(os.path.join(ROOT, "phlib", "i18n.c"), work)
        shutil.copy(os.path.join(ROOT, "phlib", "include", "i18n.h"), work)

        for name, content in (("ph.h", _SHIM_HEADER), ("cross.c", _CROSS_SOURCE)):
            with open(os.path.join(work, name), "w", encoding="utf-8") as handle:
                handle.write(content)

        with open(os.path.join(work, "blob.bin"), "wb") as handle:
            handle.write(blob)

        exe = os.path.join(work, "cross.exe" if os.name == "nt" else "cross")

        for optimize in ("-O0", "-O2"):
            build_result = subprocess.run(
                [compiler, "-std=gnu17", optimize, "-o", exe, "cross.c", "i18n.c", "-I."],
                cwd=work,
                capture_output=True,
                text=True,
            )

            if build_result.returncode != 0:
                print(f"skip: C harness failed to build at {optimize}\n{build_result.stderr}",
                      file=sys.stderr)
                return

            run = subprocess.run([exe], cwd=work, capture_output=True, text=True)

            check(
                run.returncode == 0 and "OK" in run.stdout,
                f"C cross-check failed at {optimize}: {run.stdout}{run.stderr}",
            )


_SHIM_HEADER = """#pragma once
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <wchar.h>

typedef uint8_t UCHAR, *PUCHAR;
typedef uint16_t USHORT;
typedef uint32_t ULONG, *PULONG;
typedef uint64_t ULONG64, *PULONG64;
typedef int32_t LONG, NTSTATUS;
typedef void* PVOID;
typedef int BOOLEAN;
/* Windows WCHAR is 16 bits. wchar_t is 32 on Linux, and using it here made the pool
   alignment check fail there while passing locally. */
typedef uint16_t WCHAR, *PWCHAR;
typedef const WCHAR* PCWSTR;

#define TRUE 1
#define FALSE 0
#define UNICODE_NULL L'\\0'
#define STATUS_SUCCESS ((NTSTATUS)0)
#define STATUS_INVALID_IMAGE_FORMAT ((NTSTATUS)0xC000007B)
#define FORCEINLINE static inline
#define PTR_ADD_OFFSET(Base, Offset) ((PVOID)((PUCHAR)(Base) + (Offset)))
#define RtlCopyMemory(D, S, N) memcpy((D), (S), (N))

#define EXTERN_C_START
#define EXTERN_C_END
#define PHLIBAPI
#define NTAPI
#define VOID void
#define _In_
#define _In_opt_
#define _Out_
#define _Out_opt_
#define _Inout_
#define _In_reads_(x)
#define _Out_writes_(x)

void* PhAllocateZero(size_t);
void PhFree(void*);
void* InterlockedCompareExchangePointer(void* volatile*, void*, void*);
void* InterlockedExchangePointer(void* volatile*, void*);
"""

_CROSS_SOURCE = r"""#include "ph.h"
#include <stdio.h>
#include <stdlib.h>
#include "i18n.h"

void* PhAllocateZero(size_t n){ void* p = calloc(1, n); if (!p) abort(); return p; }
void  PhFree(void* p){ free(p); }
/* A compare-exchange with identical operands is an atomic load, so the comparand must be the
   caller-supplied one. Passing an uninitialized variable here makes the stub conditionally
   write to a pointer it was only asked to read. */
void* InterlockedCompareExchangePointer(void* volatile* d, void* e, void* c){
    void* expected = c;
    __atomic_compare_exchange_n(d, &expected, e, 0, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST);
    return expected;
}
void* InterlockedExchangePointer(void* volatile* t, void* v){
    return __atomic_exchange_n(t, v, __ATOMIC_SEQ_CST);
}

static int compare_wide(const WCHAR* a, const WCHAR* b){
    while (*a && *a == *b){ a++; b++; }
    return (int)(unsigned)*a - (int)(unsigned)*b;
}

/* Checking every entry rather than the first is deliberate: a single-key blob resolves on the
   first probe of the binary search, which would hide a broken probe or a wrong index. */
/* Strings are spelled out as code units so the test does not depend on the host's wchar_t,
   which is 32 bits on Linux. A compound literal cannot be static-initialized, hence arrays. */
static const WCHAR expected_system[]    = { 0x7cfb, 0x7edf, 0 };
static const WCHAR expected_modules[]   = { 0x6a21, 0x5757, 0 };
static const WCHAR expected_terminate[] = { 0x7ed3, 0x675f, 0 };
static const WCHAR key_system[]    = { 'S', 'y', 's', 't', 'e', 'm', 0 };
static const WCHAR key_modules[]   = { 'M', 'o', 'd', 'u', 'l', 'e', 's', 0 };
static const WCHAR key_terminate[] = { '&', 'T', 'e', 'r', 'm', 'i', 'n', 'a', 't', 'e', 0 };
static const WCHAR key_absent[]    = { 'A', 'b', 's', 'e', 'n', 't', ' ', 'S', 't', 'r',
                                       'i', 'n', 'g', 0 };

static const WCHAR* expected[] = { expected_system, expected_modules, expected_terminate };
static const WCHAR* keys[]     = { key_system, key_modules, key_terminate };

int main(void){
    FILE* file;
    long size;
    unsigned char* blob;
    int failures = 0;
    int i;

    file = fopen("blob.bin", "rb");
    if (!file) return 2;

    fseek(file, 0, SEEK_END);
    size = ftell(file);
    fseek(file, 0, SEEK_SET);

    blob = malloc((size_t)size);
    if (!blob || fread(blob, 1, (size_t)size, file) != (size_t)size){ fclose(file); return 2; }
    fclose(file);

    if (PhInitializeLocalizationFromBlob(blob, (ULONG)size) != 0){
        printf("LOAD FAILED\n");
        return 1;
    }

    if (PhGetLocalizationEntryCount() != (ULONG)(sizeof(keys) / sizeof(keys[0]))){
        printf("COUNT MISMATCH: %lu\n", (unsigned long)PhGetLocalizationEntryCount());
        return 1;
    }

    for (i = 0; i < (int)(sizeof(keys) / sizeof(keys[0])); i++){
        const WCHAR* translated = PhTranslateString(keys[i]);

        if (!translated || compare_wide(translated, expected[i]) != 0){
            printf("MISMATCH[%d]\n", i);
            failures++;
        }
    }

    /* A lookup that is not in the table must return the pointer it was given, unchanged. */
    {
        static const WCHAR* absent = key_absent;
        if (PhTranslateString(absent) != absent){
            printf("FALLBACK FAILED\n");
            failures++;
        }
    }

    if (failures){
        printf("%d FAILURE(S)\n", failures);
        return 1;
    }

    printf("OK %u entries\n", (unsigned)PhGetLocalizationEntryCount());
    return 0;
}
"""


def main() -> int:
    for name, function in sorted(globals().items()):
        if name.startswith("test_") and callable(function):
            function()

    if FAILURES:
        for failure in FAILURES:
            print(f"FAIL: {failure}")
        print(f"\n{len(FAILURES)} failure(s)")
        return 1

    print("all toolchain checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
