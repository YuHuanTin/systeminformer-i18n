/*
 * Copyright (c) 2022 Winsider Seminars & Solutions, Inc.  All rights reserved.
 *
 * This file is part of System Informer.
 */

#include <phapp.h>
#include <guisup.h>
#include <i18n.h>
#include <localization.h>
#include <phsettings.h>
#include <settings.h>

#ifdef PHAPP_BUILD_TRANSLATIONS
#include <mapldr.h>
#include <phcrypt.h>
#include <localization-data.h>
#endif

VOID PhInitializeAppLocalization(
    VOID
    )
{
#ifdef PHAPP_BUILD_TRANSLATIONS
    ULONG language = PhGetIntegerSetting(SETTING_UI_LANGUAGE);
    PPH_STRING path;
    PVOID module;
    ULONG size;
    PVOID blob;
    NTSTATUS status;
    UCHAR digest[PH_SYMCRYPT_SHA256_RESULT_SIZE];

    if (language == PhUiLanguageSystem || language >= PhUiLanguageMaximum)
    {
        LANGID uiLanguage = GetUserDefaultUILanguage();

        if (uiLanguage != MAKELANGID(LANG_CHINESE, SUBLANG_CHINESE_SIMPLIFIED) &&
            uiLanguage != MAKELANGID(LANG_CHINESE, SUBLANG_CHINESE_SINGAPORE))
            return;
    }
    else if (language != PhUiLanguageChineseSimplified)
    {
        return;
    }

    path = PhGetApplicationDirectoryFileNameZ(L"translations\\SystemInformer.zh-CN.dll", TRUE);

    if (!path)
        return;

    status = PhLoadLibraryAsImageResource(&path->sr, TRUE, &module);
    PhDereferenceObject(path);

    if (!NT_SUCCESS(status))
        return;

    if (NT_SUCCESS(PhLoadResource(module, MAKEINTRESOURCE(1), RT_RCDATA, &size, &blob)) &&
        size == PHAPP_ZH_CN_BLOB_SIZE)
    {
        PhSymCryptSha256(blob, size, digest);

        if (RtlEqualMemory(digest, LocalizationZhCNDigest, sizeof(digest)) &&
            NT_SUCCESS(PhInitializeLocalizationFromBlob(blob, size)))
        {
            // The table returns pointers into this mapping for the lifetime of the process.
            return;
        }
    }

    PhFreeLibraryAsImageResource(module);
#endif
}

static VOID PhpTranslateDialogControl(
    _In_ HWND WindowHandle
    )
{
    PPH_STRING text = PhGetWindowText(WindowHandle);

    if (!text)
        return;

    PCWSTR translated = PhTr(text->Buffer);

    if (translated != text->Buffer)
        PhSetWindowText(WindowHandle, translated);

    PhDereferenceObject(text);
}

VOID PhTranslateDialog(
    _In_ HWND WindowHandle
    )
{
    if (!WindowHandle || !PhIsLocalizationLoaded())
        return;

    PhpTranslateDialogControl(WindowHandle);

    for (HWND child = GetWindow(WindowHandle, GW_CHILD); child; child = GetWindow(child, GW_HWNDNEXT))
    {
        WCHAR className[32];

        if (!GetClassName(child, className, RTL_NUMBER_OF(className)) ||
            (_wcsicmp(className, L"Button") != 0 && _wcsicmp(className, L"Static") != 0))
            continue;

        PhpTranslateDialogControl(child);
    }
}
