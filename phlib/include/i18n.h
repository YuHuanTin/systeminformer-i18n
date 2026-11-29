/*
 * Copyright (c) 2022 Winsider Seminars & Solutions, Inc.  All rights reserved.
 *
 * This file is part of System Informer.
 *
 */

#ifndef _PH_I18N_H
#define _PH_I18N_H

EXTERN_C_START

// Little-endian blob: header, sorted ULONG64 hashes, ULONG pool offsets, UTF-16 strings.
#define PH_I18N_BLOB_SIGNATURE 0x314E4931ul // '1IN1'
#define PH_I18N_BLOB_VERSION 1
#define PH_I18N_MAX_ENTRIES 65536
#define PH_I18N_MAX_POOL_SIZE (64 * 1024 * 1024)
#define PH_I18N_CONTEXT_SEPARATOR L'\x1F'

typedef struct _PH_I18N_BLOB_HEADER
{
    ULONG Signature;
    ULONG Version;
    ULONG Count;
    ULONG PoolSize;
} PH_I18N_BLOB_HEADER, *PPH_I18N_BLOB_HEADER;

// Install a caller-owned blob, or pass NULL to select English. Invalid blobs preserve the table.
// Keep the blob mapped while translations are in use. Replace it only with no active readers.
PHLIBAPI
NTSTATUS
NTAPI
PhInitializeLocalizationFromBlob(
    _In_opt_ PVOID Blob,
    _In_ ULONG BlobLength
    );

// Release the table after lookups and use of translated pointers have finished.
PHLIBAPI
VOID
NTAPI
PhFreeLocalization(
    VOID
    );

// Returns a borrowed translation, or Text when the key is absent or localization is inactive.
PHLIBAPI
PCWSTR
NTAPI
PhTranslateString(
    _In_opt_ PCWSTR Text
    );

// Select a translation by hashing Context, PH_I18N_CONTEXT_SEPARATOR and Text.
PHLIBAPI
PCWSTR
NTAPI
PhTranslateStringContext(
    _In_opt_ PCWSTR Context,
    _In_opt_ PCWSTR Text
    );

PHLIBAPI
BOOLEAN
NTAPI
PhIsLocalizationLoaded(
    VOID
    );

PHLIBAPI
ULONG
NTAPI
PhGetLocalizationEntryCount(
    VOID
    );

EXTERN_C_END

#define PhTr(Text) PhTranslateString(Text)
#define PhTrC(Context, Text) PhTranslateStringContext(Context, Text)
// Mark a literal for extraction when a static initializer is required.
#define PhTrLiteral(Text) Text

#endif
