/*
 * PROJECT:     LiberNT host-native tests
 * LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
 * PURPOSE:     Installing a network component closes only the keys it opened and reports the step that failed
 * COPYRIGHT:   Copyright 2026 LiberNT
 */

#include "dll/win32/syssetup/netinstall.c"
#include "network_component.h"

static BOOL Install(PCWSTR ComponentId, BOOL Offline)
{
    WCHAR Id[32];
    BOOL Result;

    ResetFakes();
    wcscpy(Id, ComponentId);
    Result = InstallNetworkComponent(Id, Offline);
    CheckAllReleased();
    return Result;
}

static VOID TestInstall(VOID)
{
    HOST_CHECK(Install(L"PROTOCOL_ID", FALSE));
    HOST_CHECK(KeysCreated == 1 && InstallCount == 1 && ValueCount == 5);
    CheckInstanceKey();
    HOST_CHECK(!wcscmp(OnlineServices, L"Protocol.Install.Services"));

    Fail.UuidCreate = RPC_S_UUID_LOCAL_ONLY;
    HOST_CHECK(Install(L"protocol_id", FALSE));
    Fail.UuidCreate = RPC_S_OK;
}

static VOID TestInstallOffline(VOID)
{
    HOST_CHECK(Install(L"PROTOCOL_ID", TRUE));
    HOST_CHECK(KeysCreated == 3 && InstallCount == 3);
    CheckInstanceKey();
    HOST_CHECK(OnlineServices[0] == 0);

    HOST_CHECK(!wcscmp(KeyPath[1], SERVICE_KEY L"Proto"));
    CheckNumber(1, L"Type", SERVICE_KERNEL_DRIVER);
    CheckNumber(1, L"Start", SERVICE_SYSTEM_START);
    CheckNumber(1, L"ErrorControl", SERVICE_ERROR_NORMAL);
    CHECK_TYPED_TEXT(1, L"ImagePath", REG_EXPAND_SZ, L"\\SystemRoot\\system32\\drivers\\proto.sys");
    CHECK_TEXT(1, L"DisplayName", L"Protocol driver");
    CHECK_TEXT(1, L"Group", L"PNP_TDI");
    CHECK_TYPED_TEXT(1, L"DependOnService", REG_MULTI_SZ, L"Afd\0Nsi\0");
    CHECK_TYPED_TEXT(1, L"DependOnGroup", REG_MULTI_SZ, L"TDI\0");
    HOST_CHECK(GetValue(1, L"ObjectName") == NULL && GetValue(1, L"Description") == NULL);
    HOST_CHECK(!wcscmp(Installed[1], L"Proto.Service") && InstallFlags[1] == SPINST_REGISTRY);

    HOST_CHECK(!wcscmp(KeyPath[2], SERVICE_KEY L"ProtoHelper"));
    CheckNumber(2, L"Type", SERVICE_WIN32_SHARE_PROCESS);
    CHECK_TYPED_TEXT(2, L"ImagePath", REG_EXPAND_SZ, L"%SystemRoot%\\system32\\svchost.exe");
    CHECK_TEXT(2, L"DisplayName", L"ProtoHelper");
    CHECK_TEXT(2, L"ObjectName", L"LocalSystem");
    HOST_CHECK(GetValue(2, L"DependOnService") == NULL && GetValue(2, L"DependOnGroup") == NULL);
}

static VOID CheckFailure(PCSTR Step, DWORD Error, ULONG Keys)
{
    BOOL Result = Install(L"PROTOCOL_ID", FALSE);

    HOST_CHECK_MSG(!Result && GetLastError() == Error, "%s: result %d, error %u, expected %u", Step, Result, GetLastError(), Error);
    HOST_CHECK_MSG(KeysCreated == Keys, "%s: %u keys", Step, KeysCreated);
    HOST_CHECK(OnlineServices[0] == 0);
}

static VOID TestFailures(VOID)
{
    Fail.UuidCreate = RPC_S_UUID_NO_ADDRESS;
    CheckFailure("UuidCreate", RPC_S_UUID_NO_ADDRESS, 0);
    Fail.UuidCreate = RPC_S_OK;

    Fail.UuidToString = RPC_S_OUT_OF_MEMORY;
    CheckFailure("UuidToString", RPC_S_OUT_OF_MEMORY, 0);
    Fail.UuidToString = RPC_S_OK;

    Fail.CreateKey = ERROR_ACCESS_DENIED;
    CheckFailure("RegCreateKeyEx", ERROR_ACCESS_DENIED, 0);
    Fail.CreateKey = ERROR_SUCCESS;

    Fail.SetValue = ERROR_NO_SYSTEM_RESOURCES;
    for (Fail.SetValueAt = 0; Fail.SetValueAt < 5; Fail.SetValueAt++)
        CheckFailure("RegSetValueEx", ERROR_NO_SYSTEM_RESOURCES, 1);
    Fail.SetValue = ERROR_SUCCESS;

    Fail.InstallSection = ERROR_BAD_ENVIRONMENT;
    CheckFailure("SetupInstallFromInfSection", ERROR_BAD_ENVIRONMENT, 1);
    Fail.InstallSection = ERROR_SUCCESS;

    HOST_CHECK(!Install(L"UNKNOWN_ID", FALSE) && GetLastError() == ERROR_NO_MORE_FILES && KeysCreated == 0);
}

int main(void)
{
    TestInstall();
    TestInstallOffline();
    TestFailures();
    return HOST_CHECK_DONE();
}
