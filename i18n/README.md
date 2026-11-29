# Translating System Informer

System Informer's interface text lives in the source as English literals. Translations are
contributed as plain text files in this directory, one per language, and are compiled into
data-only DLLs at build time. No compiler is needed to contribute a translation: you edit one
file and open a pull request.

**The repository's working language is English.** Please write pull request titles, commit
messages, code comments and issues in English so maintainers and contributors can review them.
Translation content itself is of course in your language.

## Changing the interface language

In a build with language packs, open **Options > General > Language** and choose
**Follow system**, **English**, or **简体中文**. Restart System Informer to apply
the setting. Follow system selects Simplified Chinese for the Windows display language
in China or Singapore. Other display languages use English.

## Which file do I edit?

Each language has one file named after its locale, for example:

| Locale | File | Language |
|--------|------|----------|
| `de` | `de.po` | German |
| `fr` | `fr.po` | French |
| `ja` | `ja.po` | Japanese |
| `ru` | `ru.po` | Russian |
| `zh-CN` | `zh-CN.po` | Chinese (Simplified) |
| `zh-TW` | `zh-TW.po` | Chinese (Traditional) |

`messages.pot` is the template generated from the source. **Do not edit it**; it is regenerated
by CI and a manual change will be rejected.

If your language has no file yet, create one:

```
python -I tools/i18n/extract.py --locale i18n/de.po
```

This copies every untranslated message into a new file with the correct header.

## How a file looks

A file is a sequence of entries. Each entry has the English text in `msgid` and your
translation in `msgstr`:

```po
#: SystemInformer/mainwnd.c:5025
msgid "T&erminate"
msgstr "结束(&E)"
```

- `#:` lines say where the string is used. They are informational and are refreshed by the
  tooling; do not edit them.
- `msgid` is the **English text and the lookup key at the same time**. **Never edit `msgid`**.
  If you change it, the translation stops matching and the string reverts to English.
- `msgstr ""` means not translated yet. Fill it in.
- To leave a translation unfinished but saved, add `#, fuzzy` above the entry. Fuzzy entries
  are shipped disabled, so a half-finished guess never reaches users.

## Rules that matter

**Keep the ampersand.** `&` marks the keyboard accelerator. `T&erminate` means Alt+E activates
the item. Put it before a letter that suits your language; keep exactly one per entry.

**Keep `\b` and everything after it.** phlib uses a backspace to separate a menu label from its
shortcut hint: `Terminate tree\bShift+Del` displays as *Terminate tree* with `Shift+Del` aligned
to the right. Translate only what is before `\b` and leave the shortcut untouched.

**Keep every `%...` exactly as it appears.** These are format specifiers that the program fills
in at runtime:

| Specifier | Meaning |
|-----------|---------|
| `%s` | a string |
| `%d`, `%u`, `%lu`, `%zu` | an integer |
| `%I64u`, `%I64d` | a 64-bit integer |
| `%.*s` | a string with an explicit length |
| `%hs`, `%S` | a narrow (ANSI) string, not a wide one |
| `%%` | a literal percent sign |

If the English has two `%s`, your translation must have two `%s`. CI checks this and will fail
the pull request with a message naming the entry.

**Do not reorder arguments.** `%1$s` positional syntax is **not supported**: phlib formats with
`_vscwprintf`, which ignores it. Phrase your translation so the arguments stay in the same order
as the English text. CI rejects positional parameters.

**Keep trailing punctuation reasonable but not literal.** Ideographic full stops (`。`) and
question marks (`？`) are expected in Chinese and Japanese where English has `.` and `?`. Do not
add punctuation that the English does not have in a way that changes layout-sensitive strings
such as button labels.

**Do not translate proper nouns that are product names.** *System Informer*, `KSystemInformer`,
driver names, registry keys, and setting identifiers stay as they are.

**Layout is tight.** These are fixed-size dialogs measured in dialog units. Prefer short
translations, especially for buttons, tab labels and column headers. If you find that a
translation is clipped in the running program, note it in the pull request.

## Checking your work before you open a pull request

You need Python 3.10 or newer for the catalogue checks.

```
# validate format specifiers, encodings and structure
python -I tools/i18n/compile.py i18n/zh-CN.po --check

# see how complete the translation is, and which strings are still missing
python -I tools/i18n/compile.py i18n/zh-CN.po --missing
```

`compile.py` exits non-zero and names the entry if anything is wrong: a mismatched or missing
`%` specifier, a changed number of `&` accelerators or `\b` separators, a `Language:` header
that does not match the file name, or the same English text translated two different ways. Fix
those before submitting; CI runs the same checks.

## Etiquette

These follow the conventions Sandboxie established for its translations, which have kept a large
volunteer effort reviewable:

- **Preserve existing attribution.** Do not remove or rename previous translators' names or
  contact details without maintainer approval.
- **Agree before rewriting.** If you want to change established terminology or retranslate a
  whole area, discuss it in an issue first. Different translators using different terms for the
  same concept is the most common source of confusing UI.
- **Explain substantial change.** Include before/after examples and the reason in the pull
  request.
- **Routine fixes need no ceremony.** Typos and missing strings can go straight to a pull
  request.

## Adding a string to the source

Application code keeps plain English literals. To make a literal translatable, either use a
recognised UI funnel or mark it explicitly:

```c
PhCreateEMenuItem(0, ID_PROCESS_TERMINATE, L"T&erminate", NULL, NULL);   // translated automatically
PhAddTreeNewColumn(hwnd, ID, TRUE, L"Name", 200, PH_ALIGN_LEFT, 0, 0);   // translated automatically
PhShowError(hwnd, L"Unable to create the window.", 0);                   // translated automatically

label = PhTr(L"Custom text shown somewhere else");                       // explicit marker
label = PhTrC(L"Menu", L"General");                                      // same word, different meaning
static const PH_STRINGREF banner = PH_STRINGREF_INIT(PhTrLiteral(L"Search Disk"));
```

`PhTrLiteral` marks text in a static initializer. Call `PhTr` on the text when
displaying it.

After adding a string, regenerate the template:

```
python -I tools/i18n/extract.py --output i18n/messages.pot
python -I tools/i18n/extract.py --locale i18n/zh-CN.po    # and for each locale
```

The new string appears untranslated in every locale file. Translators fill it in later; until
then it displays in English, which is the same behaviour as no localization at all.

## One English string, one translation

Identical English strings share a translation. If a word needs different translations in
different places, use `PhTrC` to give each use a context.

## Why the format is what it is

The English literal is used as the lookup key, so there is no string ID table to maintain and
identical literals across call sites share one entry. Translations are stored in a compact
table inside a resource-only DLL. The executable contains the expected SHA-256 digest of
the catalogue from the same build and checks the digest before using the resource. Keep the
language DLL and executable from the same release together. A missing, mismatched or malformed
language pack falls back to English.
