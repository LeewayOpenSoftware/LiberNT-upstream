/*
 * PROJECT:     LiberNT network configuration
 * LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
 * PURPOSE:     Installation of a network component and start of its services
 * COPYRIGHT:   Copyright 2026 LiberNT
 */

#include "precomp.h"

#include <netinst.h>

static
VOID
StartComponentService(
    _In_ SC_HANDLE Manager,
    _In_ PCWSTR ServiceName)
{
    SC_HANDLE Service = OpenServiceW(Manager, ServiceName, SERVICE_START);

    if (Service == NULL)
    {
        ERR("The service %S was not opened (Error %lu)\n", ServiceName, GetLastError());
        return;
    }

    if (!StartServiceW(Service, 0, NULL) && GetLastError() != ERROR_SERVICE_ALREADY_RUNNING)
        ERR("The service %S was not started (Error %lu)\n", ServiceName, GetLastError());

    CloseServiceHandle(Service);
}

static
VOID
StartServices(
    _In_ PCWSTR ServiceNames)
{
    SC_HANDLE Manager = OpenSCManagerW(NULL, NULL, SC_MANAGER_CONNECT);
    PCWSTR Name;

    if (Manager == NULL)
    {
        ERR("The service manager was not opened (Error %lu)\n", GetLastError());
        return;
    }

    for (Name = ServiceNames; *Name != UNICODE_NULL; Name += wcslen(Name) + 1)
        StartComponentService(Manager, Name);

    CloseServiceHandle(Manager);
}

static
VOID
StartComponentServices(
    _In_ HKEY InstanceKey)
{
    PWSTR ServiceNames;
    DWORD Size = 0;

    if (RegGetValueW(InstanceKey, L"Ndi", L"CoServices", RRF_RT_REG_MULTI_SZ, NULL, NULL, &Size) != ERROR_SUCCESS)
        return;

    ServiceNames = HeapAlloc(GetProcessHeap(), 0, Size);
    if (ServiceNames == NULL)
        return;

    if (RegGetValueW(InstanceKey, L"Ndi", L"CoServices", RRF_RT_REG_MULTI_SZ, NULL, ServiceNames, &Size) == ERROR_SUCCESS)
        StartServices(ServiceNames);

    HeapFree(GetProcessHeap(), 0, ServiceNames);
}

BOOL
InstallNetworkComponent(
    _In_ PCWSTR pszComponentId)
{
    HKEY InstanceKey;

    if (!InstallComponentFromInf(pszComponentId, FALSE, &InstanceKey))
        return FALSE;

    /* FIXME: The services must start when INetCfg::Apply is called */
    StartComponentServices(InstanceKey);
    RegCloseKey(InstanceKey);
    return TRUE;
}
