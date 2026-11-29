/*
 * Copyright (c) 2022 Winsider Seminars & Solutions, Inc.  All rights reserved.
 *
 * This file is part of System Informer.
 *
 */

#include "tests.h"

// Hand-built blobs let the loader tests exercise malformed input.

typedef struct _TEST_ENTRY
{
    PCWSTR Context; // NULL for a plain key, non-NULL for a contextual key.
    PCWSTR Text;    // English text. For a contextual entry this is the "Context<US>Text" form.
    PCWSTR Translation;
} TEST_ENTRY, *PTEST_ENTRY;

typedef struct _TEST_HASHED_ENTRY
{
    ULONG64 Hash;
    ULONG PoolOffset;
    PCWSTR Translation;
} TEST_HASHED_ENTRY, *PTEST_HASHED_ENTRY;

// Independent implementation checks blob compatibility.
static ULONG64 TestHashKey(
    _In_ PCWSTR Text
    )
{
    ULONG64 hash = 0xcbf29ce484222325ull;

    for (; *Text; Text++)
    {
        hash ^= (ULONG64)(ULONG)*Text;
        hash *= 0x100000001b3ull;
    }

    return hash;
}

static int __cdecl TestCompareHashedEntry(
    _In_ void *Context,
    _In_ const void *Entry1,
    _In_ const void *Entry2
    )
{
    const TEST_HASHED_ENTRY *entry1 = Entry1;
    const TEST_HASHED_ENTRY *entry2 = Entry2;

    UNREFERENCED_PARAMETER(Context);

    if (entry1->Hash < entry2->Hash)
        return -1;
    if (entry1->Hash > entry2->Hash)
        return 1;

    return 0;
}

static PVOID TestBuildBlob(
    _In_ PTEST_ENTRY Entries,
    _In_ ULONG Count,
    _Out_ PULONG BlobLength
    )
{
    PPH_I18N_BLOB_HEADER header;
    PTEST_HASHED_ENTRY hashed;
    ULONG totalLength;
    ULONG poolChars = 0;
    PVOID blob;

    hashed = PhAllocateZero(sizeof(TEST_HASHED_ENTRY) * Count);

    for (ULONG i = 0; i < Count; i++)
    {
        hashed[i].Hash = TestHashKey(Entries[i].Text);
        hashed[i].Translation = Entries[i].Translation;
    }

    qsort_s(hashed, Count, sizeof(TEST_HASHED_ENTRY), TestCompareHashedEntry, NULL);

    // Assign pool offsets in sorted order so the pool and the key array agree.
    for (ULONG i = 0; i < Count; i++)
    {
        hashed[i].PoolOffset = poolChars * sizeof(WCHAR);
        poolChars += (ULONG)PhCountStringZ(hashed[i].Translation) + 1;
    }

    totalLength = sizeof(PH_I18N_BLOB_HEADER) +
        Count * sizeof(ULONG64) +
        Count * sizeof(ULONG) +
        poolChars * sizeof(WCHAR);

    blob = PhAllocateZero(totalLength);
    header = blob;
    header->Signature = PH_I18N_BLOB_SIGNATURE;
    header->Version = PH_I18N_BLOB_VERSION;
    header->Count = Count;
    header->PoolSize = poolChars * sizeof(WCHAR);

    {
        PULONG64 keys = (PULONG64)PTR_ADD_OFFSET(blob, sizeof(PH_I18N_BLOB_HEADER));
        PULONG offsets = (PULONG)PTR_ADD_OFFSET(keys, Count * sizeof(ULONG64));
        PWCHAR pool = (PWCHAR)PTR_ADD_OFFSET(offsets, Count * sizeof(ULONG));

        for (ULONG i = 0; i < Count; i++)
        {
            PCWSTR translation = hashed[i].Translation;
            PWCHAR destination;

            keys[i] = hashed[i].Hash;
            offsets[i] = hashed[i].PoolOffset;

            destination = pool + hashed[i].PoolOffset / sizeof(WCHAR);

            for (; *translation; translation++)
                *destination++ = *translation;

            *destination = UNICODE_NULL;
        }
    }

    PhFree(hashed);

    *BlobLength = totalLength;
    return blob;
}

static PVOID TestGetPool(
    _In_ PVOID Blob
    )
{
    PPH_I18N_BLOB_HEADER header = Blob;
    PULONG offsets = (PULONG)PTR_ADD_OFFSET(
        PTR_ADD_OFFSET(Blob, sizeof(PH_I18N_BLOB_HEADER)),
        header->Count * sizeof(ULONG64)
        );

    return (PVOID)PTR_ADD_OFFSET(offsets, header->Count * sizeof(ULONG));
}

//
// Plain lookups, the English fast path, and release behaviour.
//

static VOID Test_i18nBasic(
    VOID
    )
{
    TEST_ENTRY entries[] =
    {
        { NULL, L"&Terminate", L"结束" },
        { NULL, L"Modules", L"模块" },
        { NULL, L"System", L"系统" },
    };
    ULONG blobLength;
    PVOID blob;

    // Before anything is loaded every lookup must return the pointer it was given.
    {
        PCWSTR before = L"System";
        assert(PhTr(before) == before);
        assert(!PhIsLocalizationLoaded());
        assert(PhGetLocalizationEntryCount() == 0);
    }

    blob = TestBuildBlob(entries, RTL_NUMBER_OF(entries), &blobLength);
    assert(NT_SUCCESS(PhInitializeLocalizationFromBlob(blob, blobLength)));

    assert(PhIsLocalizationLoaded());
    assert(PhGetLocalizationEntryCount() == RTL_NUMBER_OF(entries));

    assert(wcscmp(PhTr(L"System"), L"系统") == 0);
    assert(wcscmp(PhTr(L"Modules"), L"模块") == 0);
    assert(wcscmp(PhTranslateString(L"&Terminate"), L"结束") == 0);

    // A miss must return the exact pointer that was passed in, not a copy.
    {
        PCWSTR original = L"Not Translated";
        assert(PhTr(original) == original);
    }

    assert(PhTranslateString(NULL) == NULL);
    assert(PhTranslateStringContext(NULL, NULL) == NULL);

    PhFreeLocalization();
    assert(!PhIsLocalizationLoaded());

    {
        PCWSTR after = L"System";
        assert(PhTr(after) == after);
    }

    PhFree(blob);
}

//
// Contextual keys must be in their own namespace: the plain key "General" and the contextual
// key ("General", "General") resolve independently.
//

static VOID Test_i18nContext(
    VOID
    )
{
    // The blob stores contextual entries under the joined form, exactly as the build-time
    // tool emits them.
    TEST_ENTRY entries[] =
    {
        { L"General", L"General\x1FGeneral", L"常规" },
        { L"General", L"Group\x1FGeneral", L"通用" },
        { NULL, L"General", L"通用设置" },
    };
    ULONG blobLength;
    PVOID blob;

    blob = TestBuildBlob(entries, RTL_NUMBER_OF(entries), &blobLength);
    assert(NT_SUCCESS(PhInitializeLocalizationFromBlob(blob, blobLength)));

    assert(wcscmp(PhTr(L"General"), L"通用设置") == 0);
    assert(wcscmp(PhTrC(L"General", L"General"), L"常规") == 0);
    assert(wcscmp(PhTrC(L"Group", L"General"), L"通用") == 0);

    // An unknown context falls back to the literal rather than to the plain translation.
    {
        PCWSTR untranslated = L"General";
        assert(PhTrC(L"Elsewhere", untranslated) == untranslated);
    }

    PhFreeLocalization();
    PhFree(blob);
}

//
// A rejected blob must be inert and must not disturb a table that is already loaded.
//

static VOID Test_i18nRollback(
    VOID
    )
{
    TEST_ENTRY entries[] = { { NULL, L"System", L"系统" } };
    ULONG goodLength;
    PVOID good;
    PVOID bad;
    PPH_I18N_BLOB_HEADER header;

    good = TestBuildBlob(entries, RTL_NUMBER_OF(entries), &goodLength);

    // A blob claiming far more entries than it contains must be refused outright.
    bad = PhAllocate(goodLength);
    RtlCopyMemory(bad, good, goodLength);
    header = bad;
    header->Count = PH_I18N_MAX_ENTRIES + 1;

    assert(PhInitializeLocalizationFromBlob(bad, goodLength) == STATUS_INVALID_IMAGE_FORMAT);
    assert(!PhIsLocalizationLoaded());

    // With a table loaded, the bad blob must be refused without clearing it.
    assert(NT_SUCCESS(PhInitializeLocalizationFromBlob(good, goodLength)));
    assert(PhInitializeLocalizationFromBlob(bad, goodLength) == STATUS_INVALID_IMAGE_FORMAT);
    assert(PhIsLocalizationLoaded());
    assert(wcscmp(PhTr(L"System"), L"系统") == 0);

    // A buffer shorter than the header is refused rather than read.
    assert(PhInitializeLocalizationFromBlob(good, sizeof(ULONG)) == STATUS_INVALID_IMAGE_FORMAT);
    assert(PhIsLocalizationLoaded());

    // NULL selects English and reports success.
    assert(PhInitializeLocalizationFromBlob(NULL, 0) == STATUS_SUCCESS);
    assert(!PhIsLocalizationLoaded());

    PhFree(bad);
    PhFree(good);
}

//
// Structural violations the build-time tool is supposed to prevent, verified here because a
// hostile blob bypasses the tool entirely.
//

static VOID Test_i18nMalformed(
    VOID
    )
{
    TEST_ENTRY entries[] =
    {
        { NULL, L"Alpha", L"甲" },
        { NULL, L"Beta", L"乙" },
    };
    ULONG length;
    PVOID blob;
    PPH_I18N_BLOB_HEADER header;
    PULONG64 keys = NULL;
    PULONG offsets;
    PWCHAR pool;

    // Wrong signature.
    blob = TestBuildBlob(entries, RTL_NUMBER_OF(entries), &length);
    header = blob;
    header->Signature = 0;
    assert(PhInitializeLocalizationFromBlob(blob, length) == STATUS_INVALID_IMAGE_FORMAT);
    header->Signature = PH_I18N_BLOB_SIGNATURE;

    // Unknown version.
    header->Version = PH_I18N_BLOB_VERSION + 1;
    assert(PhInitializeLocalizationFromBlob(blob, length) == STATUS_INVALID_IMAGE_FORMAT);
    header->Version = PH_I18N_BLOB_VERSION;

    // Duplicate keys break the strictly-ascending invariant lookup relies on.
    keys = (PULONG64)PTR_ADD_OFFSET(blob, sizeof(PH_I18N_BLOB_HEADER));
    keys[1] = keys[0];
    assert(PhInitializeLocalizationFromBlob(blob, length) == STATUS_INVALID_IMAGE_FORMAT);
    PhFree(blob);

    // Offset past the end of the pool.
    blob = TestBuildBlob(entries, RTL_NUMBER_OF(entries), &length);
    header = blob;
    keys = (PULONG64)PTR_ADD_OFFSET(blob, sizeof(PH_I18N_BLOB_HEADER));
    offsets = (PULONG)PTR_ADD_OFFSET(keys, header->Count * sizeof(ULONG64));
    offsets[0] = header->PoolSize;
    assert(PhInitializeLocalizationFromBlob(blob, length) == STATUS_INVALID_IMAGE_FORMAT);

    // Misaligned offset, which would fault on architectures that require WCHAR alignment.
    offsets[0] = 1;
    assert(PhInitializeLocalizationFromBlob(blob, length) == STATUS_INVALID_IMAGE_FORMAT);
    PhFree(blob);

    // Pool whose last string is not terminated.
    blob = TestBuildBlob(entries, RTL_NUMBER_OF(entries), &length);
    header = blob;
    pool = TestGetPool(blob);

    for (ULONG i = 0; i < header->PoolSize / sizeof(WCHAR); i++)
        pool[i] = L'X';

    assert(PhInitializeLocalizationFromBlob(blob, length) == STATUS_INVALID_IMAGE_FORMAT);
    PhFree(blob);

    // Pool size that is not a multiple of WCHAR.
    blob = TestBuildBlob(entries, RTL_NUMBER_OF(entries), &length);
    header = blob;
    header->PoolSize -= 1;
    assert(PhInitializeLocalizationFromBlob(blob, length) == STATUS_INVALID_IMAGE_FORMAT);
    PhFree(blob);

    assert(!PhIsLocalizationLoaded());
}

//
// Every truncation of a valid blob must be refused without reading past the buffer.
//

static VOID Test_i18nTruncated(
    VOID
    )
{
    TEST_ENTRY entries[] = { { NULL, L"Alpha", L"甲" } };
    ULONG length;
    PVOID blob;

    blob = TestBuildBlob(entries, RTL_NUMBER_OF(entries), &length);

    for (ULONG i = 0; i < length; i++)
    {
        assert(PhInitializeLocalizationFromBlob(blob, i) == STATUS_INVALID_IMAGE_FORMAT);
        assert(!PhIsLocalizationLoaded());
    }

    assert(PhInitializeLocalizationFromBlob(blob, length) == STATUS_SUCCESS);
    assert(PhIsLocalizationLoaded());

    PhFreeLocalization();
    PhFree(blob);
}

//
// Loading a second table replaces the first.
//

static VOID Test_i18nReplacement(
    VOID
    )
{
    TEST_ENTRY first[] = { { NULL, L"System", L"系统" } };
    TEST_ENTRY second[] = { { NULL, L"System", L"系统" }, { NULL, L"View", L"界面" } };
    ULONG firstLength;
    ULONG secondLength;
    PVOID firstBlob;
    PVOID secondBlob;

    firstBlob = TestBuildBlob(first, RTL_NUMBER_OF(first), &firstLength);
    secondBlob = TestBuildBlob(second, RTL_NUMBER_OF(second), &secondLength);

    assert(NT_SUCCESS(PhInitializeLocalizationFromBlob(firstBlob, firstLength)));
    assert(PhGetLocalizationEntryCount() == 1);

    assert(NT_SUCCESS(PhInitializeLocalizationFromBlob(secondBlob, secondLength)));
    assert(PhGetLocalizationEntryCount() == 2);
    assert(wcscmp(PhTr(L"View"), L"界面") == 0);

    PhFreeLocalization();
    PhFree(firstBlob);
    PhFree(secondBlob);
}

//
// The blob is a mapped file, so translated pointers must live inside it. Callers rely on that
// to avoid copying, and the test pins the contract.
//

static VOID Test_i18nPointersStayInBlob(
    VOID
    )
{
    TEST_ENTRY entries[] = { { NULL, L"System", L"系统" } };
    ULONG length;
    PVOID blob;
    PCWSTR translation;
    ULONG_PTR low;
    ULONG_PTR high;
    ULONG_PTR value;

    blob = TestBuildBlob(entries, RTL_NUMBER_OF(entries), &length);
    assert(NT_SUCCESS(PhInitializeLocalizationFromBlob(blob, length)));

    translation = PhTr(L"System");
    low = (ULONG_PTR)blob;
    high = low + length;
    value = (ULONG_PTR)translation;

    assert(value >= low && value < high);

    PhFreeLocalization();
    PhFree(blob);
}

VOID Test_i18n(
    VOID
    )
{
    Test_i18nBasic();
    Test_i18nContext();
    Test_i18nRollback();
    Test_i18nMalformed();
    Test_i18nTruncated();
    Test_i18nReplacement();
    Test_i18nPointersStayInBlob();
}
