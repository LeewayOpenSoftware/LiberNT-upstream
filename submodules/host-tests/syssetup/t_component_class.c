/*
 * PROJECT:     LiberNT host-native tests
 * LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
 * PURPOSE:     A class of network components says what it did: nothing that failed or is not there is a success
 * COPYRIGHT:   Copyright 2026 LiberNT
 */

#define INITGUID
#include "precomp.h"
#include <ndk/exfuncs.h>
#include <hostcheck.h>
#include <sys/wait.h>
#include <unistd.h>

#define NETWORK_KEY L"SYSTEM\\CurrentControlSet\\Control\\Network\\"
#define ADAPTER_KEY L"SYSTEM\\CurrentControlSet\\Control\\Class\\"
#define TRANSPORT L"{4D36E975-E325-11CE-BFC1-08002BE10318}"
#define CLIENT L"{4D36E973-E325-11CE-BFC1-08002BE10318}"
#define SERVICE L"{4D36E974-E325-11CE-BFC1-08002BE10318}"
#define ADAPTER_INSTANCE L"{00000000-0000-0000-0000-000000000001}"
#define LOCK ((HANDLE)(ULONG_PTR)0x700)
#define DEVICES ((HDEVINFO)(ULONG_PTR)0x800)
#define ADAPTER ((HKEY)(ULONG_PTR)0x900)
#define UNTOUCHED ((PVOID)(ULONG_PTR)0x1234)

HRESULT WINAPI INetCfg_Constructor(IUnknown *Outer, REFIID InterfaceId, LPVOID *Object);

typedef struct
{
    PCWSTR Class;
    PCWSTR Instance;
    WCHAR Id[300];
} COMPONENT;

static const PCWSTR ClassNames[] = { TRANSPORT, CLIENT, SERVICE };
static COMPONENT Components[16];
static ULONG ComponentCount, Installs;
static PCWSTR InstallClass;
static DWORD InstallError, LastError;
static LONG Blocks;
static BOOL Locked;

DWORD WINAPI GetLastError(VOID) { return LastError; }
VOID WINAPI SetLastError(DWORD Error) { LastError = Error; }
int ros_dbg_log(enum __wine_debug_class Class, struct __wine_debug_channel *Channel, const char *File,
                const char *Function, const int Line, const char *Format, ...) { return 0; }

LPVOID WINAPI CoTaskMemAlloc(SIZE_T Size)
{
    Blocks++;
    return malloc(Size);
}

VOID WINAPI CoTaskMemFree(LPVOID Block)
{
    Blocks -= Block != NULL;
    free(Block);
}

HRESULT WINAPI StringFromCLSID(REFCLSID Id, LPOLESTR *Text)
{
    static const BYTE Order[] = { 3, 2, 1, 0, 5, 4, 7, 6, 8, 9, 10, 11, 12, 13, 14, 15 };
    PWSTR Next = CoTaskMemAlloc(39 * sizeof(WCHAR));
    ULONG Index;

    *Text = Next;
    *Next++ = L'{';
    for (Index = 0; Index < ARRAYSIZE(Order); Index++)
    {
        if (Index == 4 || Index == 6 || Index == 8 || Index == 10)
            *Next++ = L'-';
        *Next++ = L"0123456789ABCDEF"[((const BYTE *)Id)[Order[Index]] >> 4];
        *Next++ = L"0123456789ABCDEF"[((const BYTE *)Id)[Order[Index]] & 15];
    }
    *Next++ = L'}';
    *Next = 0;
    return S_OK;
}

/* The instances differ in their last digit only */
HRESULT WINAPI CLSIDFromString(LPCOLESTR Text, LPCLSID Id)
{
    ZeroMemory(Id, sizeof(*Id));
    Id->Data4[7] = (BYTE)Text[36];
    return S_OK;
}

HANDLE WINAPI CreateMutexW(LPSECURITY_ATTRIBUTES Security, BOOL Owned, LPCWSTR Name) { return LOCK; }
DWORD WINAPI WaitForSingleObject(HANDLE Handle, DWORD Time)
{
    HOST_CHECK(Handle == LOCK);
    Locked = TRUE;
    return WAIT_OBJECT_0;
}
BOOL WINAPI ReleaseMutex(HANDLE Handle)
{
    HOST_CHECK(Handle == LOCK);
    Locked = FALSE;
    return TRUE;
}
NTSTATUS NTAPI NtQueryMutant(HANDLE Handle, MUTANT_INFORMATION_CLASS Class, PVOID Information, ULONG Size, PULONG Returned)
{
    MUTANT_BASIC_INFORMATION *Basic = Information;

    HOST_CHECK(Handle == LOCK && Class == MutantBasicInformation && Size == sizeof(*Basic));
    Basic->CurrentCount = Locked ? 0 : 1;
    Basic->OwnedByCaller = (BOOLEAN)Locked;
    Basic->AbandonedState = FALSE;
    return STATUS_SUCCESS;
}

LONG WINAPI RegCreateKeyExW(HKEY Root, LPCWSTR Path, DWORD Reserved, LPWSTR Class, DWORD Options, REGSAM Access,
                            const LPSECURITY_ATTRIBUTES Security, PHKEY Key, LPDWORD Disposition) { return ERROR_ACCESS_DENIED; }
LONG WINAPI RegCloseKey(HKEY Key) { return ERROR_SUCCESS; }

/* The key of a class is its number, the key of a component is behind those */
LONG WINAPI RegOpenKeyExW(HKEY Root, LPCWSTR Path, DWORD Options, REGSAM Access, PHKEY Key)
{
    ULONG Index;

    if (Root == HKEY_LOCAL_MACHINE && !_wcsnicmp(Path, ADAPTER_KEY, wcslen(ADAPTER_KEY)))
    {
        *Key = ADAPTER;
        return ERROR_SUCCESS;
    }
    for (Index = 0; Root == HKEY_LOCAL_MACHINE && Index < ARRAYSIZE(ClassNames); Index++)
    {
        if (!_wcsnicmp(Path, NETWORK_KEY, wcslen(NETWORK_KEY)) && !_wcsicmp(Path + wcslen(NETWORK_KEY), ClassNames[Index]))
        {
            *Key = (HKEY)(ULONG_PTR)(0x100 + Index);
            return ERROR_SUCCESS;
        }
    }
    for (Index = 0; Root != HKEY_LOCAL_MACHINE && Index < ComponentCount; Index++)
    {
        if (!_wcsicmp(Path, Components[Index].Instance))
        {
            *Key = (HKEY)(ULONG_PTR)(0x200 + Index);
            return ERROR_SUCCESS;
        }
    }
    return ERROR_FILE_NOT_FOUND;
}

LONG WINAPI RegEnumKeyExW(HKEY Key, DWORD Number, LPWSTR Name, LPDWORD Size, LPDWORD Reserved, LPWSTR Class, LPDWORD ClassSize,
                          PFILETIME Time)
{
    ULONG Index;

    for (Index = 0; Index < ComponentCount; Index++)
    {
        if (Components[Index].Class == ClassNames[(ULONG_PTR)Key - 0x100] && Number-- == 0)
        {
            wcscpy(Name, Components[Index].Instance);
            return ERROR_SUCCESS;
        }
    }
    return ERROR_NO_MORE_ITEMS;
}

LONG WINAPI RegQueryValueExW(HKEY Key, LPCWSTR Name, LPDWORD Reserved, LPDWORD Type, LPBYTE Data, LPDWORD Size)
{
    PCWSTR Text = NULL;

    if (Key == ADAPTER)
        Text = !_wcsicmp(Name, L"NetCfgInstanceId") ? ADAPTER_INSTANCE : !_wcsicmp(Name, L"ComponentId") ? L"lnt_card" : NULL;
    else if (!_wcsicmp(Name, L"ComponentId"))
        Text = Components[(ULONG_PTR)Key - 0x200].Id;
    if (Type != NULL)
        *Type = Text != NULL ? REG_SZ : REG_NONE;
    /* A damaged component has no identifier */
    if (Text == NULL || *Text == 0)
        return ERROR_FILE_NOT_FOUND;
    wcscpy((PWSTR)Data, Text);
    return ERROR_SUCCESS;
}

LONG WINAPI RegSetValueExW(HKEY Key, LPCWSTR Name, DWORD Reserved, DWORD Type, const BYTE *Data, DWORD Size) { return ERROR_SUCCESS; }

HDEVINFO WINAPI SetupDiGetClassDevsW(const GUID *Class, PCWSTR Enumerator, HWND Parent, DWORD Flags) { return DEVICES; }
BOOL WINAPI SetupDiEnumDeviceInfo(HDEVINFO Devices, DWORD Index, PSP_DEVINFO_DATA Data) { return Index == 0; }
BOOL WINAPI SetupDiDestroyDeviceInfoList(HDEVINFO Devices) { return TRUE; }
BOOL WINAPI SetupDiGetDeviceRegistryPropertyW(HDEVINFO Devices, PSP_DEVINFO_DATA Data, DWORD Property, PDWORD Type, PBYTE Buffer,
                                              DWORD Size, PDWORD Required)
{
    if (Property != SPDRP_DRIVER)
        return FALSE;
    wcscpy((PWSTR)Buffer, L"0000");
    return TRUE;
}

static VOID
AddComponent(PCWSTR Class, PCWSTR Id)
{
    static const PCWSTR Instances[] =
    {
        L"{00000000-0000-0000-0000-00000000000A}", L"{00000000-0000-0000-0000-00000000000B}",
        L"{00000000-0000-0000-0000-00000000000C}", L"{00000000-0000-0000-0000-00000000000D}",
        L"{00000000-0000-0000-0000-00000000000E}", L"{00000000-0000-0000-0000-00000000000F}",
    };

    HOST_CHECK(ComponentCount < ARRAYSIZE(Instances));
    if (ComponentCount >= ARRAYSIZE(Instances))
        return;
    Components[ComponentCount].Class = Class;
    Components[ComponentCount].Instance = Instances[ComponentCount];
    wcscpy(Components[ComponentCount++].Id, Id);
}

/* The INF file of a component, and not the caller, knows the class */
BOOL
InstallNetworkComponent(PCWSTR ComponentId)
{
    HOST_CHECK(Locked);
    Installs++;
    if (InstallClass != NULL)
        AddComponent(InstallClass, ComponentId);
    LastError = InstallError;
    return InstallClass != NULL;
}

static INetCfg *Configuration;
static INetCfgLock *Lock;

static VOID
Open(BOOL TakeLock)
{
    INetCfg_Constructor(NULL, &IID_INetCfg, (PVOID *)&Configuration);
    HOST_CHECK(INetCfg_QueryInterface(Configuration, &IID_INetCfgLock, (PVOID *)&Lock) == S_OK);
    if (TakeLock)
        HOST_CHECK(INetCfgLock_AcquireWriteLock(Lock, 0, L"test", NULL) == S_OK);
    HOST_CHECK(INetCfg_Initialize(Configuration, NULL) == S_OK);
}

static VOID
Close(VOID)
{
    INetCfg_Uninitialize(Configuration);
    INetCfgLock_Release(Lock);
    HOST_CHECK(INetCfg_Release(Configuration) == 0);
    HOST_CHECK_MSG(Blocks == 0, "%d blocks are left", Blocks);
}

static INetCfgClassSetup *
GetSetup(const GUID *Class)
{
    INetCfgClassSetup *Setup = NULL;

    HOST_CHECK(INetCfg_QueryNetCfgClass(Configuration, Class, &IID_INetCfgClassSetup, (PVOID *)&Setup) == S_OK);
    return Setup;
}

/* FIXME: inetcfgcomp_iface.c does not free it */
static VOID
CloseEnumerator(IEnumNetCfgComponent *Enumerator)
{
    HOST_CHECK(IEnumNetCfgComponent_Release(Enumerator) == 0);
    Blocks--;
}

static VOID
CheckId(INetCfgComponent *Component, PCWSTR Expected)
{
    LPWSTR Id = NULL;

    HOST_CHECK(INetCfgComponent_GetId(Component, &Id) == S_OK);
    HOST_CHECK(Id != NULL && !_wcsicmp(Id, Expected));
    CoTaskMemFree(Id);
}

static VOID
Query(VOID)
{
    static const struct { const GUID *Class; const IID *Interface; HRESULT Result; } Tests[] =
    {
        { &GUID_DEVCLASS_NET, &IID_INetCfgClass, S_OK },
        { &GUID_DEVCLASS_NETTRANS, &IID_INetCfgClass, S_OK },
        { &GUID_DEVCLASS_NETCLIENT, &IID_INetCfgClassSetup, S_OK },
        { &GUID_DEVCLASS_NETSERVICE, &IID_IUnknown, S_OK },
        { &GUID_DEVCLASS_NETTRANS, &IID_INetCfg, E_NOINTERFACE },
        { &GUID_DEVCLASS_DISKDRIVE, &IID_INetCfgClass, E_INVALIDARG },
        { NULL, &IID_INetCfgClass, E_POINTER },
    };
    IUnknown *Object;
    ULONG Index;
    HRESULT hr;

    Open(TRUE);
    for (Index = 0; Index < ARRAYSIZE(Tests); Index++)
    {
        Object = NULL;
        hr = INetCfg_QueryNetCfgClass(Configuration, Tests[Index].Class, Tests[Index].Interface, (PVOID *)&Object);
        HOST_CHECK_MSG(hr == Tests[Index].Result, "%u: %x", Index, hr);
        HOST_CHECK((Object != NULL) == (hr == S_OK));
        if (Object != NULL)
            HOST_CHECK(IUnknown_Release(Object) == 0);
    }
    HOST_CHECK(INetCfg_QueryNetCfgClass(Configuration, &GUID_DEVCLASS_NETTRANS, &IID_INetCfgClass, NULL) == E_POINTER);
    Close();
}

static VOID
QueryBefore(VOID)
{
    IUnknown *Object = NULL;

    INetCfg_Constructor(NULL, &IID_INetCfg, (PVOID *)&Configuration);
    HOST_CHECK(INetCfg_QueryNetCfgClass(Configuration, &GUID_DEVCLASS_NETTRANS, &IID_INetCfgClass, (PVOID *)&Object) ==
               NETCFG_E_NOT_INITIALIZED);
    HOST_CHECK(Object == NULL);
    HOST_CHECK(INetCfg_QueryNetCfgClass(Configuration, &GUID_DEVCLASS_DISKDRIVE, &IID_INetCfgClass, (PVOID *)&Object) ==
               E_INVALIDARG);
    HOST_CHECK(INetCfg_Release(Configuration) == 0);
}

static VOID
Identity(VOID)
{
    INetCfgClassSetup *Setup;
    INetCfgClass *Class;
    IUnknown *First, *Second;

    Open(TRUE);
    Setup = GetSetup(&GUID_DEVCLASS_NETTRANS);
    HOST_CHECK(INetCfgClassSetup_QueryInterface(Setup, &IID_INetCfgClass, (PVOID *)&Class) == S_OK);
    HOST_CHECK(INetCfgClassSetup_QueryInterface(Setup, &IID_IUnknown, (PVOID *)&First) == S_OK);
    HOST_CHECK(INetCfgClass_QueryInterface(Class, &IID_IUnknown, (PVOID *)&Second) == S_OK);
    HOST_CHECK(First == Second);
    Second = UNTOUCHED;
    HOST_CHECK(INetCfgClass_QueryInterface(Class, &IID_INetCfg, (PVOID *)&Second) == E_NOINTERFACE && Second == NULL);
    HOST_CHECK(INetCfgClass_QueryInterface(Class, &IID_IUnknown, NULL) == E_POINTER);
    HOST_CHECK(INetCfgClassSetup_QueryInterface(Setup, &IID_IUnknown, NULL) == E_POINTER);

    /* The class keeps the configuration */
    INetCfg_Uninitialize(Configuration);
    INetCfgLock_Release(Lock);
    HOST_CHECK(INetCfg_Release(Configuration) != 0);
    IUnknown_Release(First);
    IUnknown_Release(First);
    INetCfgClass_Release(Class);
    HOST_CHECK(INetCfgClassSetup_Release(Setup) == 0);
    HOST_CHECK_MSG(Blocks == 0, "%d blocks are left", Blocks);
}

static VOID
Find(VOID)
{
    static const struct { const GUID *Class; PCWSTR Id; HRESULT Result; } Tests[] =
    {
        { &GUID_DEVCLASS_NETTRANS, L"lnt_first", S_OK },
        { &GUID_DEVCLASS_NETTRANS, L"LNT_SECOND", S_OK },
        { &GUID_DEVCLASS_NETTRANS, L"lnt_client", S_FALSE },
        { &GUID_DEVCLASS_NETTRANS, L"", S_FALSE },
        { &GUID_DEVCLASS_NETCLIENT, L"lnt_client", S_OK },
        { &GUID_DEVCLASS_NETSERVICE, L"lnt_client", S_FALSE },
        { &GUID_DEVCLASS_NET, L"lnt_card", S_OK },
        { &GUID_DEVCLASS_NET, L"lnt_first", S_FALSE },
    };
    IEnumNetCfgComponent *Enumerator;
    INetCfgComponent *Component;
    INetCfgClass *Class;
    ULONG Index, Count;
    HRESULT hr;

    AddComponent(TRANSPORT, L"");
    Open(FALSE);
    for (Index = 0; Index < ARRAYSIZE(Tests); Index++)
    {
        HOST_CHECK(INetCfg_QueryNetCfgClass(Configuration, Tests[Index].Class, &IID_INetCfgClass, (PVOID *)&Class) == S_OK);
        Component = NULL;
        hr = INetCfgClass_FindComponent(Class, Tests[Index].Id, &Component);
        HOST_CHECK_MSG(hr == Tests[Index].Result, "%u: %x", Index, hr);
        HOST_CHECK((Component != NULL) == (hr == S_OK));
        if (Component != NULL)
        {
            CheckId(Component, Tests[Index].Id);
            INetCfgComponent_Release(Component);
        }
        HOST_CHECK(INetCfgClass_FindComponent(Class, NULL, &Component) == E_POINTER);
        HOST_CHECK(INetCfgClass_FindComponent(Class, L"lnt_none", NULL) == S_FALSE);
        HOST_CHECK(INetCfgClass_EnumComponents(Class, NULL) == E_POINTER);
        INetCfgClass_Release(Class);
    }

    HOST_CHECK(INetCfg_QueryNetCfgClass(Configuration, &GUID_DEVCLASS_NETTRANS, &IID_INetCfgClass, (PVOID *)&Class) == S_OK);
    HOST_CHECK(INetCfgClass_EnumComponents(Class, &Enumerator) == S_OK);
    for (Count = 0; IEnumNetCfgComponent_Next(Enumerator, 1, &Component, NULL) == S_OK; Count++)
        INetCfgComponent_Release(Component);
    HOST_CHECK(Count == 3);
    CloseEnumerator(Enumerator);
    INetCfg_Uninitialize(Configuration);
    HOST_CHECK(INetCfgClass_FindComponent(Class, L"lnt_first", &Component) == NETCFG_E_NOT_INITIALIZED);
    HOST_CHECK(INetCfgClass_EnumComponents(Class, &Enumerator) == NETCFG_E_NOT_INITIALIZED);
    INetCfgClass_Release(Class);
    Close();
}

/* What is wrong with a request is said before anything happens */
static VOID
Arguments(VOID)
{
    static WCHAR Long[201];
    INetCfgComponent *Own, *Foreign, *Component;
    INetCfgClassSetup *Setup, *Adapters;
    INetCfg *Other;
    OBO_TOKEN User = { OBO_USER }, Unknown = { (OBO_TOKEN_TYPE)9 }, Nobody = { OBO_COMPONENT }, Owner = { OBO_COMPONENT };
    OBO_TOKEN Stranger = { OBO_COMPONENT }, Software = { OBO_SOFTWARE, NULL, L"Maker", L"Product", L"Name" };
    OBO_TOKEN NoProduct = { OBO_SOFTWARE, NULL, L"Maker", NULL, L"Name" }, NoName = { OBO_SOFTWARE, NULL, L"Maker", L"Product", L"" };
    struct { OBO_TOKEN *Token; HRESULT Result; } Tokens[] =
    {
        { NULL, E_POINTER }, { &Unknown, E_INVALIDARG }, { &Nobody, E_POINTER },
        { &Stranger, HRESULT_FROM_WIN32(ERROR_INVALID_HANDLE) }, { &NoProduct, E_POINTER }, { &NoName, E_INVALIDARG },
        { &User, S_OK }, { &Owner, S_OK }, { &Software, S_OK },
    };
    ULONG Index;
    HRESULT hr;

    for (Index = 0; Index < ARRAYSIZE(Long) - 1; Index++)
        Long[Index] = L'a';
    Open(TRUE);
    HOST_CHECK(INetCfg_FindComponent(Configuration, L"lnt_client", &Own) == S_OK);
    INetCfg_Constructor(NULL, &IID_INetCfg, (PVOID *)&Other);
    HOST_CHECK(INetCfg_Initialize(Other, NULL) == S_OK && INetCfg_FindComponent(Other, L"lnt_client", &Foreign) == S_OK);
    Owner.pncc = Own;
    Stranger.pncc = Foreign;
    Setup = GetSetup(&GUID_DEVCLASS_NETTRANS);
    Adapters = GetSetup(&GUID_DEVCLASS_NET);

    HOST_CHECK(INetCfgClassSetup_Install(Setup, NULL, &User, 0, 0, NULL, NULL, NULL) == E_POINTER);
    HOST_CHECK(INetCfgClassSetup_Install(Setup, L"", &User, 0, 0, NULL, NULL, NULL) == E_INVALIDARG);
    HOST_CHECK(INetCfgClassSetup_Install(Setup, L"", NULL, 0, 0, NULL, NULL, NULL) == E_POINTER);
    HOST_CHECK(INetCfgClassSetup_Install(Setup, L"", &Nobody, 0, 0, NULL, NULL, NULL) == E_INVALIDARG);
    HOST_CHECK(INetCfgClassSetup_Install(Setup, Long, &User, 0, 0, NULL, NULL, NULL) == E_INVALIDARG);
    HOST_CHECK(INetCfgClassSetup_Install(Setup, L"lnt_new", &User, 0, 0, L"C:\\a.txt", NULL, NULL) == E_INVALIDARG);
    HOST_CHECK(INetCfgClassSetup_Install(Setup, L"lnt_new", &User, 0, 0, NULL, L"part", NULL) == E_INVALIDARG);
    HOST_CHECK(INetCfgClassSetup_DeInstall(Setup, NULL, &User, NULL) == E_POINTER);
    for (Index = 0; Index < ARRAYSIZE(Tokens); Index++)
    {
        if (Tokens[Index].Result == S_OK)
            continue;
        hr = INetCfgClassSetup_Install(Setup, L"lnt_new", Tokens[Index].Token, 0, 0, NULL, NULL, NULL);
        HOST_CHECK_MSG(hr == Tokens[Index].Result, "install %u: %x", Index, hr);
        hr = INetCfgClassSetup_DeInstall(Setup, Own, Tokens[Index].Token, NULL);
        HOST_CHECK_MSG(hr == Tokens[Index].Result, "removal %u: %x", Index, hr);
        hr = INetCfgClassSetup_SelectAndInstall(Setup, NULL, Tokens[Index].Token, NULL);
        HOST_CHECK_MSG(hr == Tokens[Index].Result, "selection %u: %x", Index, hr);
    }
    HOST_CHECK(Installs == 0);

    /* The one who asks for it, and adapters without one */
    for (Index = 0; Index < ARRAYSIZE(Tokens); Index++)
    {
        if (Tokens[Index].Result != S_OK)
            continue;
        Component = UNTOUCHED;
        HOST_CHECK(INetCfgClassSetup_Install(Setup, L"lnt_first", Tokens[Index].Token, 0, 0, NULL, NULL, &Component) == S_OK);
        HOST_CHECK(Component != NULL && Component != UNTOUCHED);
        if (Component != NULL && Component != UNTOUCHED)
            INetCfgComponent_Release(Component);
    }
    HOST_CHECK(INetCfgClassSetup_Install(Adapters, L"lnt_card", NULL, 0, 0, NULL, NULL, NULL) != E_POINTER);
    HOST_CHECK_MSG(Installs == 0, "%u components installed that were there", Installs);

    INetCfgClassSetup_Release(Setup);
    INetCfgClassSetup_Release(Adapters);
    INetCfgComponent_Release(Own);
    INetCfgComponent_Release(Foreign);
    INetCfg_Uninitialize(Other);
    INetCfg_Release(Other);
    Close();
}

static VOID
Install(VOID)
{
    IEnumNetCfgComponent *Enumerator;
    OBO_TOKEN User = { OBO_USER };
    INetCfgComponent *Component = NULL, *Found = NULL;
    INetCfgClassSetup *Setup;
    INetCfgClass *Class;
    ULONG Count;

    Open(TRUE);
    Setup = GetSetup(&GUID_DEVCLASS_NETTRANS);
    INetCfgClassSetup_QueryInterface(Setup, &IID_INetCfgClass, (PVOID *)&Class);
    InstallClass = TRANSPORT;
    HOST_CHECK(INetCfgClassSetup_Install(Setup, L"LNT_NEW", &User, 0, 0, NULL, NULL, &Component) == S_OK);
    HOST_CHECK(Installs == 1 && Component != NULL);
    if (Component != NULL)
    {
        CheckId(Component, L"lnt_new");
        INetCfgComponent_Release(Component);
    }

    /* The configuration knows it from now on, and does not install it again */
    HOST_CHECK(INetCfgClass_FindComponent(Class, L"lnt_new", &Found) == S_OK);
    if (Found != NULL)
        INetCfgComponent_Release(Found);
    HOST_CHECK(INetCfgClass_EnumComponents(Class, &Enumerator) == S_OK);
    for (Count = 0; IEnumNetCfgComponent_Next(Enumerator, 1, &Component, NULL) == S_OK; Count++)
        INetCfgComponent_Release(Component);
    HOST_CHECK_MSG(Count == 3, "%u components", Count);
    CloseEnumerator(Enumerator);
    HOST_CHECK(INetCfgClassSetup_Install(Setup, L"lnt_new", &User, 0, 0, NULL, NULL, NULL) == S_OK && Installs == 1);

    /* The component may be one of another class */
    Component = NULL;
    HOST_CHECK(INetCfgClassSetup_Install(Setup, L"lnt_client", &User, 0, 0, NULL, NULL, &Component) == S_OK && Installs == 1);
    HOST_CHECK(Component != NULL);
    if (Component != NULL)
    {
        CheckId(Component, L"lnt_client");
        INetCfgComponent_Release(Component);
    }
    InstallClass = SERVICE;
    HOST_CHECK(INetCfgClassSetup_Install(Setup, L"lnt_service", &User, 0, 0, NULL, NULL, NULL) == S_OK && Installs == 2);
    HOST_CHECK(INetCfgClass_FindComponent(Class, L"lnt_service", NULL) == S_FALSE);
    HOST_CHECK(INetCfg_FindComponent(Configuration, L"lnt_service", &Found) == S_OK);
    if (Found != NULL)
        INetCfgComponent_Release(Found);

    INetCfgClass_Release(Class);
    INetCfgClassSetup_Release(Setup);
    Close();
}

static VOID
InstallFails(VOID)
{
    static const struct { DWORD Error; HRESULT Result; } Tests[] =
    {
        { ERROR_NO_MORE_FILES, SPAPI_E_NO_DRIVER_SELECTED }, { ERROR_ACCESS_DENIED, E_ACCESSDENIED },
        { ERROR_NO_ASSOCIATED_CLASS, SPAPI_E_NO_ASSOCIATED_CLASS }, { ERROR_SUCCESS, E_FAIL },
    };
    OBO_TOKEN User = { OBO_USER };
    INetCfgComponent *Component;
    INetCfgClassSetup *Setup;
    ULONG Index;
    HRESULT hr;

    Open(TRUE);
    Setup = GetSetup(&GUID_DEVCLASS_NETTRANS);
    for (Index = 0; Index < ARRAYSIZE(Tests); Index++)
    {
        InstallError = Tests[Index].Error;
        Component = UNTOUCHED;
        hr = INetCfgClassSetup_Install(Setup, L"lnt_new", &User, 0, 0, NULL, NULL, &Component);
        HOST_CHECK_MSG(hr == Tests[Index].Result, "%u: %x for a component that was not installed", Index, hr);
        HOST_CHECK(Component == NULL);
    }
    INetCfgClassSetup_Release(Setup);
    Close();
}

/* Without the lock, or when the configuration is closed, nothing changes */
static VOID
NotReady(VOID)
{
    OBO_TOKEN User = { OBO_USER };
    INetCfgComponent *Component, *Own;
    INetCfgClassSetup *Setup;
    HRESULT Expected = NETCFG_E_NO_WRITE_LOCK;
    ULONG Round;

    InstallClass = TRANSPORT;
    Open(FALSE);
    Setup = GetSetup(&GUID_DEVCLASS_NETTRANS);
    HOST_CHECK(INetCfg_FindComponent(Configuration, L"lnt_first", &Own) == S_OK);
    for (Round = 0; Round < 2; Round++)
    {
        Component = UNTOUCHED;
        HOST_CHECK(INetCfgClassSetup_Install(Setup, L"lnt_new", &User, 0, 0, NULL, NULL, &Component) == Expected);
        HOST_CHECK(Component == NULL);
        HOST_CHECK(INetCfgClassSetup_DeInstall(Setup, Own, &User, NULL) == Expected);
        HOST_CHECK(INetCfgClassSetup_SelectAndInstall(Setup, NULL, &User, NULL) == Expected);
        INetCfg_Uninitialize(Configuration);
        Expected = NETCFG_E_NOT_INITIALIZED;
    }
    HOST_CHECK(Installs == 0);
    INetCfgComponent_Release(Own);
    INetCfgClassSetup_Release(Setup);
    Close();
}

/* What does not exist yet is no success */
static VOID
Missing(VOID)
{
    OBO_TOKEN User = { OBO_USER };
    INetCfgClassSetup *Setup, *Adapters;
    INetCfgComponent *Component = UNTOUCHED, *Own;
    LPWSTR Names = UNTOUCHED;

    Open(TRUE);
    Setup = GetSetup(&GUID_DEVCLASS_NETTRANS);
    Adapters = GetSetup(&GUID_DEVCLASS_NET);
    HOST_CHECK(INetCfg_FindComponent(Configuration, L"lnt_first", &Own) == S_OK);
    HOST_CHECK(INetCfgClassSetup_SelectAndInstall(Setup, NULL, &User, &Component) == E_NOTIMPL && Component == NULL);
    HOST_CHECK(INetCfgClassSetup_DeInstall(Setup, Own, &User, &Names) == E_NOTIMPL && Names == NULL);
    HOST_CHECK(INetCfgClassSetup_Install(Adapters, L"lnt_new", NULL, 0, 0, NULL, NULL, NULL) == E_NOTIMPL && Installs == 0);
    INetCfgComponent_Release(Own);
    INetCfgClassSetup_Release(Setup);
    INetCfgClassSetup_Release(Adapters);
    Close();
}

static const struct
{
    const char *Name;
    VOID (*Run)(VOID);
} Cases[] =
{
    { "query", Query }, { "query before", QueryBefore }, { "identity", Identity }, { "find", Find }, { "arguments", Arguments },
    { "install", Install }, { "install fails", InstallFails }, { "not ready", NotReady }, { "missing", Missing },
};

int
main(void)
{
    int Status;
    pid_t Child;
    ULONG Index;

    for (Index = 0; Index < ARRAYSIZE(Cases); Index++)
    {
        fflush(NULL);
        Child = fork();
        if (Child == 0)
        {
            HostCheckFailures = 0;
            AddComponent(TRANSPORT, L"lnt_first");
            AddComponent(CLIENT, L"lnt_client");
            AddComponent(TRANSPORT, L"lnt_second");
            Cases[Index].Run();
            fflush(NULL);
            _exit(HostCheckFailures != 0);
        }
        HOST_CHECK(Child > 0 && waitpid(Child, &Status, 0) == Child);
        HOST_CHECK_MSG(WIFEXITED(Status) && WEXITSTATUS(Status) == 0, "%s: status %x", Cases[Index].Name, Status);
    }
    return HOST_CHECK_DONE();
}
