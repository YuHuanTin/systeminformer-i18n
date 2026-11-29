/*
 * Copyright (c) 2022 Winsider Seminars & Solutions, Inc.  All rights reserved.
 *
 * This file is part of System Informer.
 */

#ifndef PHAPP_LOCALIZATION_H
#define PHAPP_LOCALIZATION_H

typedef enum _PH_UI_LANGUAGE
{
    PhUiLanguageSystem,
    PhUiLanguageEnglish,
    PhUiLanguageChineseSimplified,
    PhUiLanguageMaximum
} PH_UI_LANGUAGE;

VOID PhInitializeAppLocalization(
    VOID
    );

VOID PhTranslateDialog(
    _In_ HWND WindowHandle
    );

#endif
