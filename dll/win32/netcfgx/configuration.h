/*
 * PROJECT:     LiberNT network configuration
 * LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
 * PURPOSE:     The configuration object and the components that belong to it
 * COPYRIGHT:   Copyright 2026 LiberNT
 */

#pragma once

typedef struct _CONFIGURATION CONFIGURATION;

typedef enum _COMPONENT_TEXT
{
    TextInstance,
    TextId,
    TextDisplayName,
    TextHelp,
    TextBindName,
    TextService,
    TextNotifyObject,
    TextUpperRange,
    TextLowerRange,
    TextBindings,
    TextDeviceId,
    TextDriverKey,
    TextCount
} COMPONENT_TEXT;

/* A component lives as long as its configuration, and a reference to it is one to the configuration */
typedef struct _COMPONENT
{
    INetCfgComponent Component;
    INetCfgComponentBindings Bindings;
    INetCfgComponentPrivate Private;
    CONFIGURATION *Configuration;
    struct _COMPONENT *Next;
    BOOL Present;
    BOOL Reached;
    GUID ClassGuid;
    GUID InstanceGuid;
    PWSTR Texts[TextCount];
    DWORD Characteristics;
    DEVINST Device;
    INetCfgComponentControl *Control;
    INetCfgComponentPropertyUi *PropertyUi;

    /* The notify object of TCP/IP reports a change with ((INetCfgComponentImpl *)Component)->pItem->bChanged */
    struct _COMPONENT *pItem;
    BOOL bChanged;
} COMPONENT, INetCfgComponentImpl;

struct _CONFIGURATION
{
    INetCfg Configuration;
    INetCfgLock Lock;
    INetCfgPnpReconfigCallback Reconfiguration;
    LONG References;
    BOOL Initialized;
    PWSTR LockHolder;
    COMPONENT *Components;
};

/* componentlist.c */
BOOL IsComponentClass(_In_ const GUID *ClassGuid);
BOOL IsAdapterClass(_In_ const GUID *ClassGuid);
COMPONENT *NextComponent(_In_opt_ COMPONENT *Component, _In_opt_ const GUID *ClassGuid);
COMPONENT *FindComponent(_In_ const CONFIGURATION *Configuration, _In_opt_ const GUID *ClassGuid, _In_ PCWSTR ComponentId);
COMPONENT *FromInterface(_In_ const CONFIGURATION *Configuration, _In_ const INetCfgComponent *Interface);
HRESULT ReadComponents(_Inout_ CONFIGURATION *Configuration);
VOID FreeComponents(_Inout_ CONFIGURATION *Configuration);

/* component.c */
HRESULT CopyText(_In_opt_ PCWSTR Text, _Out_ LPWSTR *Copy);
VOID InitializeComponent(_Out_ COMPONENT *Component, _In_ CONFIGURATION *Configuration, _In_ const GUID *ClassGuid);
HRESULT CheckComponent(_In_ const COMPONENT *Component);
VOID ReleaseNotifyObject(_Inout_ COMPONENT *Component);

/* componentbindings.c */
extern INetCfgComponentBindingsVtbl BindingsFunctions;

/* componentenum.c */
HRESULT CreateComponentEnumerator(_In_ CONFIGURATION *Configuration, _In_opt_ const GUID *ClassGuid,
                                  _Out_ IEnumNetCfgComponent **Enumerator);
