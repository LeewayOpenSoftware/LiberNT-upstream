/*
 * PROJECT:     LiberNT network configuration
 * LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
 * PURPOSE:     A class of network components: finds, lists and installs its members
 * COPYRIGHT:   Copyright 2026 LiberNT
 */

#include "precomp.h"

#define NTOS_MODE_USER
#include <ndk/exfuncs.h>

/* An INF file has no room for a longer identifier */
#define MAX_COMPONENT_ID 200

/* netcfg_iface.c */
HRESULT EnumerateNetworkComponent(const GUID *ClassGuid, NetCfgComponentItem **Items);
VOID FreeComponentItem(NetCfgComponentItem *Item);

typedef struct
{
    INetCfgClass Class;
    INetCfgClassSetup Setup;
    LONG References;
    GUID ClassGuid;
    INetCfgImpl *Configuration;
    NetCfgComponentItem **Members;
} COMPONENT_CLASS;

static
COMPONENT_CLASS *
FromClass(
    _In_ INetCfgClass *Interface)
{
    return CONTAINING_RECORD(Interface, COMPONENT_CLASS, Class);
}

static
COMPONENT_CLASS *
FromSetup(
    _In_ INetCfgClassSetup *Interface)
{
    return CONTAINING_RECORD(Interface, COMPONENT_CLASS, Setup);
}

static
NetCfgComponentItem **
FindMembers(
    _In_ INetCfgImpl *Configuration,
    _In_ const GUID *ClassGuid)
{
    /* TODO: GUID_DEVCLASS_INFRARED, nothing lists its adapters */
    if (IsEqualGUID(ClassGuid, &GUID_DEVCLASS_NET))
        return &Configuration->pNet;
    if (IsEqualGUID(ClassGuid, &GUID_DEVCLASS_NETTRANS))
        return &Configuration->pProtocol;
    if (IsEqualGUID(ClassGuid, &GUID_DEVCLASS_NETSERVICE))
        return &Configuration->pService;
    if (IsEqualGUID(ClassGuid, &GUID_DEVCLASS_NETCLIENT))
        return &Configuration->pClient;
    return NULL;
}

static
NetCfgComponentItem *
FindItem(
    _In_opt_ NetCfgComponentItem *Item,
    _In_ PCWSTR ComponentId)
{
    while (Item != NULL && (Item->szId == NULL || _wcsicmp(Item->szId, ComponentId) != 0))
        Item = Item->pNext;
    return Item;
}

static
BOOL
IsAdapterClass(
    _In_ const COMPONENT_CLASS *Class)
{
    return IsEqualGUID(&Class->ClassGuid, &GUID_DEVCLASS_NET);
}

/* A component of another software class is there as well, a second installation would double it */
static
NetCfgComponentItem *
FindSoftware(
    _In_ const INetCfgImpl *Configuration,
    _In_ PCWSTR ComponentId)
{
    NetCfgComponentItem *Item = FindItem(Configuration->pProtocol, ComponentId);

    if (Item == NULL)
        Item = FindItem(Configuration->pService, ComponentId);
    return Item != NULL ? Item : FindItem(Configuration->pClient, ComponentId);
}

static
HRESULT
CreateComponent(
    _In_ const COMPONENT_CLASS *Class,
    _In_ NetCfgComponentItem *Item,
    _Out_ INetCfgComponent **Component)
{
    return INetCfgComponent_Constructor(NULL, &IID_INetCfgComponent, (PVOID *)Component, Item,
                                        (INetCfg *)Class->Configuration);
}

static
BOOL
HasWriteLock(
    _In_ const INetCfgImpl *Configuration)
{
    MUTANT_BASIC_INFORMATION Lock;

    return Configuration->hMutex != NULL &&
           NT_SUCCESS(NtQueryMutant(Configuration->hMutex, MutantBasicInformation, &Lock, sizeof(Lock), NULL)) &&
           Lock.OwnedByCaller;
}

static
HRESULT
CheckChange(
    _In_ const COMPONENT_CLASS *Class)
{
    if (!Class->Configuration->bInitialized)
        return NETCFG_E_NOT_INITIALIZED;
    return HasWriteLock(Class->Configuration) ? S_OK : NETCFG_E_NO_WRITE_LOCK;
}

/* On whose behalf a component comes or goes. Only an adapter needs nobody */
static
HRESULT
CheckOwner(
    _In_ const COMPONENT_CLASS *Class,
    _In_opt_ const OBO_TOKEN *Owner)
{
    if (Owner == NULL)
        return IsAdapterClass(Class) ? S_OK : E_POINTER;

    switch (Owner->Type)
    {
        case OBO_USER:
            return S_OK;

        case OBO_COMPONENT:
            if (Owner->pncc == NULL)
                return E_POINTER;
            if (((const INetCfgComponentImpl *)Owner->pncc)->pNCfg != (const INetCfg *)Class->Configuration)
                return HRESULT_FROM_WIN32(ERROR_INVALID_HANDLE);
            return S_OK;

        case OBO_SOFTWARE:
            if (Owner->pszwManufacturer == NULL || Owner->pszwProduct == NULL || Owner->pszwDisplayName == NULL)
                return E_POINTER;
            if (!*Owner->pszwManufacturer || !*Owner->pszwProduct || !*Owner->pszwDisplayName)
                return E_INVALIDARG;
            return S_OK;

        default:
            return E_INVALIDARG;
    }
}

/* Errors of the setup functions have a facility of their own. An identifier that no INF file has is one of them */
static
HRESULT
ResultOfInstallation(
    _In_ DWORD Error)
{
    const DWORD SetupError = APPLICATION_ERROR_MASK | ERROR_SEVERITY_ERROR;

    if (Error == ERROR_NO_MORE_FILES)
        return SPAPI_E_NO_DRIVER_SELECTED;
    if ((Error & SetupError) == SetupError)
        return MAKE_HRESULT(SEVERITY_ERROR, FACILITY_SETUPAPI, HRESULT_CODE(Error));
    return Error != ERROR_SUCCESS ? HRESULT_FROM_WIN32(Error) : E_FAIL;
}

/* Takes the component that was just installed over from the registry, if it is one of the class */
static
NetCfgComponentItem *
AddInstalledItem(
    _In_ INetCfgImpl *Configuration,
    _In_ const GUID *ClassGuid,
    _In_ PCWSTR ComponentId)
{
    NetCfgComponentItem *Items = NULL, *Item, *Next, *New;
    NetCfgComponentItem **End = FindMembers(Configuration, ClassGuid);

    EnumerateNetworkComponent(ClassGuid, &Items);
    New = FindItem(Items, ComponentId);
    for (Item = Items; Item != NULL; Item = Next)
    {
        Next = Item->pNext;
        if (Item != New)
            FreeComponentItem(Item);
    }
    if (New == NULL)
        return NULL;

    while (*End != NULL)
        End = &(*End)->pNext;
    New->pNext = NULL;
    *End = New;
    return New;
}

static
HRESULT
STDMETHODCALLTYPE
Class_QueryInterface(
    INetCfgClass *Interface,
    REFIID InterfaceId,
    PVOID *Object)
{
    COMPONENT_CLASS *Class = FromClass(Interface);

    if (Object == NULL)
        return E_POINTER;

    /* TODO: INetCfgClassSetup2 with UpdateNonEnumeratedComponent */
    if (IsEqualIID(InterfaceId, &IID_IUnknown) || IsEqualIID(InterfaceId, &IID_INetCfgClass))
    {
        *Object = &Class->Class;
    }
    else if (IsEqualIID(InterfaceId, &IID_INetCfgClassSetup))
    {
        *Object = &Class->Setup;
    }
    else
    {
        *Object = NULL;
        return E_NOINTERFACE;
    }

    INetCfgClass_AddRef(Interface);
    return S_OK;
}

static
ULONG
STDMETHODCALLTYPE
Class_AddRef(
    INetCfgClass *Interface)
{
    return InterlockedIncrement(&FromClass(Interface)->References);
}

static
ULONG
STDMETHODCALLTYPE
Class_Release(
    INetCfgClass *Interface)
{
    COMPONENT_CLASS *Class = FromClass(Interface);
    ULONG References = InterlockedDecrement(&Class->References);

    if (References == 0)
    {
        INetCfg_Release((INetCfg *)Class->Configuration);
        CoTaskMemFree(Class);
    }
    return References;
}

static
HRESULT
STDMETHODCALLTYPE
Class_FindComponent(
    INetCfgClass *Interface,
    LPCWSTR ComponentId,
    INetCfgComponent **Component)
{
    COMPONENT_CLASS *Class = FromClass(Interface);
    NetCfgComponentItem *Item;

    if (ComponentId == NULL)
        return E_POINTER;

    if (Component != NULL)
        *Component = NULL;
    if (!Class->Configuration->bInitialized)
        return NETCFG_E_NOT_INITIALIZED;

    Item = FindItem(*Class->Members, ComponentId);
    if (Item == NULL)
        return S_FALSE;
    return Component != NULL ? CreateComponent(Class, Item, Component) : S_OK;
}

static
HRESULT
STDMETHODCALLTYPE
Class_EnumComponents(
    INetCfgClass *Interface,
    IEnumNetCfgComponent **Enumerator)
{
    COMPONENT_CLASS *Class = FromClass(Interface);

    if (Enumerator == NULL)
        return E_POINTER;

    *Enumerator = NULL;
    if (!Class->Configuration->bInitialized)
        return NETCFG_E_NOT_INITIALIZED;

    return IEnumNetCfgComponent_Constructor(NULL, &IID_IEnumNetCfgComponent, (PVOID *)Enumerator, *Class->Members,
                                            (INetCfg *)Class->Configuration);
}

static
HRESULT
STDMETHODCALLTYPE
Setup_QueryInterface(
    INetCfgClassSetup *Interface,
    REFIID InterfaceId,
    PVOID *Object)
{
    return INetCfgClass_QueryInterface(&FromSetup(Interface)->Class, InterfaceId, Object);
}

static
ULONG
STDMETHODCALLTYPE
Setup_AddRef(
    INetCfgClassSetup *Interface)
{
    return INetCfgClass_AddRef(&FromSetup(Interface)->Class);
}

static
ULONG
STDMETHODCALLTYPE
Setup_Release(
    INetCfgClassSetup *Interface)
{
    return INetCfgClass_Release(&FromSetup(Interface)->Class);
}

static
HRESULT
STDMETHODCALLTYPE
Setup_SelectAndInstall(
    INetCfgClassSetup *Interface,
    HWND Parent,
    OBO_TOKEN *Owner,
    INetCfgComponent **Component)
{
    const COMPONENT_CLASS *Class = FromSetup(Interface);
    HRESULT hr = CheckOwner(Class, Owner);

    if (FAILED(hr))
        return hr;
    if (Component != NULL)
        *Component = NULL;
    hr = CheckChange(Class);
    if (FAILED(hr))
        return hr;

    /* TODO: The dialog that lets the user select a component */
    return E_NOTIMPL;
}

static
HRESULT
STDMETHODCALLTYPE
Setup_Install(
    INetCfgClassSetup *Interface,
    LPCWSTR ComponentId,
    OBO_TOKEN *Owner,
    DWORD SetupFlags,
    DWORD UpgradeFromBuild,
    LPCWSTR AnswerFile,
    LPCWSTR AnswerSections,
    INetCfgComponent **Component)
{
    static const GUID *const SoftwareClasses[] =
    {
        &GUID_DEVCLASS_NETTRANS, &GUID_DEVCLASS_NETSERVICE, &GUID_DEVCLASS_NETCLIENT
    };
    const COMPONENT_CLASS *Class = FromSetup(Interface);
    NetCfgComponentItem *Item;
    ULONG Index;
    HRESULT hr;

    if (ComponentId == NULL)
        return E_POINTER;
    if (Owner == NULL && !IsAdapterClass(Class))
        return E_POINTER;
    if (*ComponentId == UNICODE_NULL || (AnswerFile == NULL) != (AnswerSections == NULL) ||
        wcslen(ComponentId) >= MAX_COMPONENT_ID)
    {
        return E_INVALIDARG;
    }
    hr = CheckOwner(Class, Owner);
    if (FAILED(hr))
        return hr;
    if (Component != NULL)
        *Component = NULL;
    hr = CheckChange(Class);
    if (FAILED(hr))
        return hr;

    /* TODO: An adapter needs a device */
    if (IsAdapterClass(Class))
        return E_NOTIMPL;

    /* TODO: The owner is not recorded, and the setup flags and the answer file are not passed on */
    Item = FindSoftware(Class->Configuration, ComponentId);
    if (Item == NULL)
    {
        if (!InstallNetworkComponent(ComponentId))
            return ResultOfInstallation(GetLastError());
        for (Index = 0; Item == NULL && Index < ARRAYSIZE(SoftwareClasses); Index++)
            Item = AddInstalledItem(Class->Configuration, SoftwareClasses[Index], ComponentId);
        if (Item == NULL)
            return E_UNEXPECTED;
    }
    return Component != NULL ? CreateComponent(Class, Item, Component) : S_OK;
}

static
HRESULT
STDMETHODCALLTYPE
Setup_DeInstall(
    INetCfgClassSetup *Interface,
    INetCfgComponent *Component,
    OBO_TOKEN *Owner,
    LPWSTR *References)
{
    const COMPONENT_CLASS *Class = FromSetup(Interface);
    HRESULT hr;

    if (Component == NULL)
        return E_POINTER;
    hr = CheckOwner(Class, Owner);
    if (FAILED(hr))
        return hr;
    if (References != NULL)
        *References = NULL;
    hr = CheckChange(Class);
    if (FAILED(hr))
        return hr;

    /* TODO: The removal of a component */
    return E_NOTIMPL;
}

static INetCfgClassVtbl ClassFunctions =
{
    Class_QueryInterface,
    Class_AddRef,
    Class_Release,
    Class_FindComponent,
    Class_EnumComponents
};

static INetCfgClassSetupVtbl SetupFunctions =
{
    Setup_QueryInterface,
    Setup_AddRef,
    Setup_Release,
    Setup_SelectAndInstall,
    Setup_Install,
    Setup_DeInstall
};

HRESULT
WINAPI
INetCfgClass_Constructor(
    IUnknown *Outer,
    REFIID InterfaceId,
    LPVOID *Object,
    const GUID *ClassGuid,
    INetCfg *Configuration)
{
    NetCfgComponentItem **Members;
    COMPONENT_CLASS *Class;
    HRESULT hr;

    if (ClassGuid == NULL || Object == NULL)
        return E_POINTER;

    *Object = NULL;
    Members = FindMembers((INetCfgImpl *)Configuration, ClassGuid);
    if (Members == NULL)
        return E_INVALIDARG;
    if (!((INetCfgImpl *)Configuration)->bInitialized)
        return NETCFG_E_NOT_INITIALIZED;

    Class = CoTaskMemAlloc(sizeof(*Class));
    if (Class == NULL)
        return E_OUTOFMEMORY;

    Class->Class.lpVtbl = &ClassFunctions;
    Class->Setup.lpVtbl = &SetupFunctions;
    Class->References = 1;
    Class->ClassGuid = *ClassGuid;
    Class->Configuration = (INetCfgImpl *)Configuration;
    Class->Members = Members;
    INetCfg_AddRef(Configuration);

    hr = INetCfgClass_QueryInterface(&Class->Class, InterfaceId, Object);
    INetCfgClass_Release(&Class->Class);
    return hr;
}
