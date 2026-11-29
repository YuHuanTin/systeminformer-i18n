# i18n tooling

See the [translator guide](../../i18n/README.md) for PO editing conventions.

## Update the catalogues

```sh
python -I tools/i18n/extract.py --output i18n/messages.pot
python -I tools/i18n/extract.py --locale i18n/zh-CN.po
python -I tools/i18n/compile.py i18n/zh-CN.po --check
```

`extract.py` reads known UI calls and the options templates in `OPTIONS_DIALOGS`.
Use `PhTr` for explicit lookups, `PhTrC` for context and `PhTrLiteral` for
static initializers. Tab and option section identifiers keep their English
values. Their display text is translated when it reaches the control.

The PO file holds the translations. `compile.py --dictionary` fills empty
entries from a seed dictionary. It preserves existing translations by default.

## Build a language pack

For MSBuild, set `SiBuildTranslations=true` before running
`build/build_release.cmd` with Python on PATH. For CMake, configure with
`-DSI_BUILD_TRANSLATIONS=ON`.

`build_pack.py` packages the blob in a resource-only DLL and generates the
expected SHA-256 digest for the executable. The build stages the DLL in
`translations/` next to `SystemInformer.exe` for each architecture.

## Lookup keys and validation

Plain keys use the English literal. A contextual key joins context and text
with U+001F. A change to the English text requires updating the catalogue.

The [blob header](../../phlib/include/i18n.h) is followed by sorted FNV-1a/64
keys, byte offsets and NUL-terminated UTF-16 strings. The loader checks bounds
and the application verifies the digest before installing the table. Missing
or fuzzy entries fall back to English.

The validator checks locale headers, format arguments, keyboard accelerators,
menu shortcut separators and duplicate keys. The toolchain tests cover PO
round trips, extraction and a C/Python lookup of the same blob.

```sh
python -I tools/i18n/test_catalog.py
```

Plural forms, right-to-left layout and automatic resizing of dialog controls
are outside the current implementation.

## CI and releases

The i18n workflow tests the toolchain, checks catalogue consistency and reports
coverage. Windows CI uses `verify_release.py` to check the three architecture
packages and exercise language fallback with the packaged x64 executable.

Pushes to `dev` upload build artifacts. Tags matching `v*` publish a GitHub
prerelease with the combined portable ZIP, the installers, symbols and checksums.
The combined ZIP includes x86, x64 and ARM64.
