/*
 * Copyright (c) 2022 Winsider Seminars & Solutions, Inc.  All rights reserved.
 *
 * This file is part of System Informer.
 *
 */

#include <ph.h>
#include <i18n.h>

#define PH_FNV_OFFSET_BASIS 0xcbf29ce484222325ull
#define PH_FNV_PRIME 0x100000001b3ull

typedef struct _PH_I18N_TABLE
{
    PVOID Blob;
    ULONG Count;
    ULONG KeysOffset;
    ULONG OffsetsOffset;
    ULONG PoolOffset;
} PH_I18N_TABLE, *PPH_I18N_TABLE;

static PPH_I18N_TABLE PhpActiveTable = NULL;

FORCEINLINE
PPH_I18N_TABLE
PhpReadActiveTable(
    VOID
    )
{
    return InterlockedCompareExchangePointer((PVOID volatile *)&PhpActiveTable, NULL, NULL);
}

static VOID PhpSetActiveTable(
    _In_opt_ PPH_I18N_TABLE Table
    )
{
    PPH_I18N_TABLE previousTable;

    previousTable = InterlockedExchangePointer((PVOID volatile *)&PhpActiveTable, Table);

    if (previousTable)
        PhFree(previousTable);
}

// RCDATA does not guarantee alignment for the key and offset arrays.
FORCEINLINE
ULONG64
PhpReadKey(
    _In_ PPH_I18N_TABLE Table,
    _In_ ULONG Index
    )
{
    ULONG64 key;

    RtlCopyMemory(&key, PTR_ADD_OFFSET(Table->Blob, Table->KeysOffset + Index * sizeof(ULONG64)), sizeof(key));

    return key;
}

FORCEINLINE
ULONG
PhpReadOffset(
    _In_ PPH_I18N_TABLE Table,
    _In_ ULONG Index
    )
{
    ULONG offset;

    RtlCopyMemory(&offset, PTR_ADD_OFFSET(Table->Blob, Table->OffsetsOffset + Index * sizeof(ULONG)), sizeof(offset));

    return offset;
}

// FNV-1a over UTF-16 code units, as in tools/i18n/catalog.py.
static ULONG64 PhpHashText(
    _In_ PCWSTR Text,
    _In_ ULONG64 Hash
    )
{
    for (; *Text; Text++)
    {
        Hash ^= (ULONG64)(ULONG)*Text;
        Hash *= PH_FNV_PRIME;
    }

    return Hash;
}

static PPH_I18N_TABLE PhpValidateBlob(
    _In_ PVOID Blob,
    _In_ ULONG BlobLength
    )
{
    PH_I18N_BLOB_HEADER header;
    PPH_I18N_TABLE table;
    ULONG64 keyBytes;
    ULONG64 offsetBytes;
    ULONG64 requiredLength;

    if (BlobLength < sizeof(PH_I18N_BLOB_HEADER))
        return NULL;

    RtlCopyMemory(&header, Blob, sizeof(header));

    if (header.Signature != PH_I18N_BLOB_SIGNATURE || header.Version != PH_I18N_BLOB_VERSION)
        return NULL;

    if (header.Count == 0 || header.Count > PH_I18N_MAX_ENTRIES)
        return NULL;
    if (header.PoolSize > PH_I18N_MAX_POOL_SIZE || (header.PoolSize & (sizeof(WCHAR) - 1)) != 0)
        return NULL;

    // Compute offsets in 64 bits before comparing with BlobLength.
    keyBytes = (ULONG64)header.Count * sizeof(ULONG64);
    offsetBytes = (ULONG64)header.Count * sizeof(ULONG);
    requiredLength = sizeof(PH_I18N_BLOB_HEADER) + keyBytes + offsetBytes + header.PoolSize;

    if (requiredLength > BlobLength)
        return NULL;

    table = PhAllocateZero(sizeof(PH_I18N_TABLE));

    if (!table)
        return NULL;

    table->Blob = Blob;
    table->Count = header.Count;
    table->KeysOffset = sizeof(PH_I18N_BLOB_HEADER);
    table->OffsetsOffset = (ULONG)(table->KeysOffset + keyBytes);
    table->PoolOffset = (ULONG)(table->OffsetsOffset + offsetBytes);

    for (ULONG i = 0; i < table->Count; i++)
    {
        ULONG offset = PhpReadOffset(table, i);
        PWCHAR translation;
        ULONG remainingChars;

        if (i > 0 && PhpReadKey(table, i - 1) >= PhpReadKey(table, i))
            goto InvalidBlob;

        if (offset >= header.PoolSize || (offset & (sizeof(WCHAR) - 1)) != 0)
            goto InvalidBlob;

        translation = (PWCHAR)PTR_ADD_OFFSET(Blob, table->PoolOffset + offset);
        remainingChars = (header.PoolSize - offset) / sizeof(WCHAR);

        while (remainingChars && *translation != UNICODE_NULL)
        {
            translation++;
            remainingChars--;
        }

        if (!remainingChars)
            goto InvalidBlob;
    }

    return table;

InvalidBlob:
    PhFree(table);
    return NULL;
}

static PCWSTR PhpLookupKey(
    _In_ PPH_I18N_TABLE Table,
    _In_ ULONG64 Key
    )
{
    ULONG low = 0;
    ULONG high = Table->Count;

    while (low < high)
    {
        ULONG middle = low + (high - low) / 2;
        ULONG64 middleKey = PhpReadKey(Table, middle);

        if (middleKey < Key)
            low = middle + 1;
        else if (middleKey > Key)
            high = middle;
        else
            return (PCWSTR)PTR_ADD_OFFSET(Table->Blob, Table->PoolOffset + PhpReadOffset(Table, middle));
    }

    return NULL;
}

NTSTATUS PhInitializeLocalizationFromBlob(
    _In_opt_ PVOID Blob,
    _In_ ULONG BlobLength
    )
{
    PPH_I18N_TABLE table = NULL;

    if (Blob && !(table = PhpValidateBlob(Blob, BlobLength)))
        return STATUS_INVALID_IMAGE_FORMAT;

    PhpSetActiveTable(table);
    return STATUS_SUCCESS;
}

VOID PhFreeLocalization(
    VOID
    )
{
    PhpSetActiveTable(NULL);
}

PCWSTR PhTranslateString(
    _In_opt_ PCWSTR Text
    )
{
    PPH_I18N_TABLE table;
    PCWSTR translation;

    if (!Text)
        return NULL;

    table = PhpReadActiveTable();

    if (!table)
        return Text;

    translation = PhpLookupKey(table, PhpHashText(Text, PH_FNV_OFFSET_BASIS));

    return translation ? translation : Text;
}

PCWSTR PhTranslateStringContext(
    _In_opt_ PCWSTR Context,
    _In_opt_ PCWSTR Text
    )
{
    PPH_I18N_TABLE table;
    PCWSTR translation;
    ULONG64 hash = PH_FNV_OFFSET_BASIS;

    if (!Text)
        return NULL;

    table = PhpReadActiveTable();

    if (!table)
        return Text;

    if (Context)
        hash = PhpHashText(Context, hash);

    hash = (hash ^ (ULONG64)PH_I18N_CONTEXT_SEPARATOR) * PH_FNV_PRIME;
    translation = PhpLookupKey(table, PhpHashText(Text, hash));

    return translation ? translation : Text;
}

BOOLEAN PhIsLocalizationLoaded(
    VOID
    )
{
    return !!PhpReadActiveTable();
}

ULONG PhGetLocalizationEntryCount(
    VOID
    )
{
    PPH_I18N_TABLE table;

    table = PhpReadActiveTable();

    return table ? table->Count : 0;
}
