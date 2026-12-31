/*
 * PROJECT:     LiberNT host-native tests
 * LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
 * PURPOSE:     Check ownership of the shell format enumerator's private copy
 * COPYRIGHT:   Copyright 2026 LiberNT
 */

#include "../shell32/dataobjectworld.h"

int main()
{
    FORMATETC Formats[2] = {}, Output[2] = {};
    CComPtr<IEnumFORMATETC> First, Failed, Second;
    ULONG Fetched = 0;

    Formats[0].cfFormat = 1;
    Formats[1].cfFormat = 2;
    HOST_CHECK(SHCreateStdEnumFmtEtc(2, Formats, &First) == S_OK);
    HOST_CHECK_MSG(HostMemory == 1, "%d copies", HostMemory);
    HostNoMemory = TRUE;
    HOST_CHECK(SHCreateStdEnumFmtEtc(2, Formats, &Failed) == E_OUTOFMEMORY && !Failed);
    HostNoMemory = FALSE;
    HOST_CHECK_MSG(HostMemory == 1, "%d copies", HostMemory);
    Formats[0].cfFormat = 3;
    HOST_CHECK(SHCreateStdEnumFmtEtc(2, Formats, &Second) == S_OK);
    HOST_CHECK_MSG(HostMemory == 2, "%d copies", HostMemory);
    Second.Release();
    HOST_CHECK_MSG(HostMemory == 1, "%d copies", HostMemory);
    HOST_CHECK(First->Next(2, Output, &Fetched) == S_OK);
    HOST_CHECK(Fetched == 2);
    HOST_CHECK(Output[0].cfFormat == 1);
    HOST_CHECK(Output[1].cfFormat == 2);
    First.Release();
    HOST_CHECK_MSG(!HostMemory, "%d copies", HostMemory);
    HOST_CHECK(Formats[0].cfFormat == 3);
    HOST_CHECK(Formats[1].cfFormat == 2);
    return HOST_CHECK_DONE();
}
