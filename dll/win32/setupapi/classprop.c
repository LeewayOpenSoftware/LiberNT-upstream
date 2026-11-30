/*
 * PROJECT:     LiberNT system libraries
 * LICENSE:     See COPYING in the top-level directory
 * PURPOSE:     Registry properties of device setup classes
 * COPYRIGHT:   Copyright 2026 Ahmed ARIF <arif.ing@outlook.com>
 */

#include "setupapi_private.h"

C_ASSERT(CM_CRP_UPPERFILTERS == SPCRP_UPPERFILTERS + 1);
C_ASSERT(CM_CRP_SECURITY == SPCRP_SECURITY + 1);

static
DWORD
ClassPropertyError(
    _In_ CONFIGRET Result)
{
    switch (Result)
    {
        case CR_SUCCESS:
            return ERROR_SUCCESS;
        case CR_BUFFER_SMALL:
            return ERROR_INSUFFICIENT_BUFFER;
        case CR_NO_SUCH_VALUE:
            return ERROR_INVALID_DATA;
        case CR_INVALID_PROPERTY:
            return ERROR_INVALID_REG_PROPERTY;
        case CR_INVALID_POINTER:
            return ERROR_INVALID_USER_BUFFER;
        case CR_INVALID_MACHINENAME:
            return ERROR_INVALID_COMPUTERNAME;
        case CR_ACCESS_DENIED:
            return ERROR_ACCESS_DENIED;
        case CR_OUT_OF_MEMORY:
            return ERROR_NOT_ENOUGH_MEMORY;
        case CR_NO_SUCH_REGISTRY_KEY:
            return ERROR_KEY_DOES_NOT_EXIST;
        default:
            return ERROR_GEN_FAILURE;
    }
}

static
BOOL
ClassPropertyFinish(
    _In_ CONFIGRET Result,
    _In_opt_ HMACHINE Machine)
{
    if (Machine)
        CM_Disconnect_Machine(Machine);
    SetLastError(ClassPropertyError(Result));
    return Result == CR_SUCCESS;
}

BOOL
WINAPI
SetupDiGetClassRegistryPropertyW(
    _In_ CONST GUID *ClassGuid,
    _In_ DWORD Property,
    _Out_opt_ PDWORD PropertyRegDataType,
    _Out_writes_bytes_to_(PropertyBufferSize, *RequiredSize) PBYTE PropertyBuffer,
    _In_ DWORD PropertyBufferSize,
    _Out_opt_ PDWORD RequiredSize,
    _In_opt_ PCWSTR MachineName,
    _Reserved_ PVOID Reserved)
{
    HMACHINE Machine = NULL;
    CONFIGRET Result;
    ULONG Length;

    if (Reserved)
    {
        SetLastError(ERROR_INVALID_PARAMETER);
        return FALSE;
    }
    if (MachineName)
    {
        Result = CM_Connect_MachineW(MachineName, &Machine);
        if (Result != CR_SUCCESS)
            return ClassPropertyFinish(Result, NULL);
    }
    if (Property >= SPCRP_MAXIMUM_PROPERTY)
        return ClassPropertyFinish(CR_INVALID_PROPERTY, Machine);

    Length = PropertyBufferSize;
    Result = CM_Get_Class_Registry_PropertyW((LPGUID)ClassGuid, Property + 1, PropertyRegDataType, PropertyBuffer,
                                             &Length, 0, Machine);
    if (RequiredSize && (Result == CR_SUCCESS || Result == CR_BUFFER_SMALL))
        *RequiredSize = Length;
    return ClassPropertyFinish(Result, Machine);
}

BOOL
WINAPI
SetupDiGetClassRegistryPropertyA(
    _In_ CONST GUID *ClassGuid,
    _In_ DWORD Property,
    _Out_opt_ PDWORD PropertyRegDataType,
    _Out_writes_bytes_to_(PropertyBufferSize, *RequiredSize) PBYTE PropertyBuffer,
    _In_ DWORD PropertyBufferSize,
    _Out_opt_ PDWORD RequiredSize,
    _In_opt_ PCSTR MachineName,
    _Reserved_ PVOID Reserved)
{
    HMACHINE Machine = NULL;
    CONFIGRET Result;
    ULONG Length;

    if (Reserved)
    {
        SetLastError(ERROR_INVALID_PARAMETER);
        return FALSE;
    }
    if (MachineName)
    {
        Result = CM_Connect_MachineA(MachineName, &Machine);
        if (Result != CR_SUCCESS)
            return ClassPropertyFinish(Result, NULL);
    }
    if (Property >= SPCRP_MAXIMUM_PROPERTY)
        return ClassPropertyFinish(CR_INVALID_PROPERTY, Machine);

    Length = PropertyBufferSize;
    Result = CM_Get_Class_Registry_PropertyA((LPGUID)ClassGuid, Property + 1, PropertyRegDataType, PropertyBuffer,
                                             &Length, 0, Machine);
    if (RequiredSize && (Result == CR_SUCCESS || Result == CR_BUFFER_SMALL))
        *RequiredSize = Length;
    return ClassPropertyFinish(Result, Machine);
}

BOOL
WINAPI
SetupDiSetClassRegistryPropertyW(
    _In_ CONST GUID *ClassGuid,
    _In_ DWORD Property,
    _In_reads_bytes_opt_(PropertyBufferSize) CONST BYTE *PropertyBuffer,
    _In_ DWORD PropertyBufferSize,
    _In_opt_ PCWSTR MachineName,
    _Reserved_ PVOID Reserved)
{
    HMACHINE Machine = NULL;
    CONFIGRET Result;

    if (Reserved)
    {
        SetLastError(ERROR_INVALID_PARAMETER);
        return FALSE;
    }
    if (MachineName)
    {
        Result = CM_Connect_MachineW(MachineName, &Machine);
        if (Result != CR_SUCCESS)
            return ClassPropertyFinish(Result, NULL);
    }
    if (Property >= SPCRP_MAXIMUM_PROPERTY)
        return ClassPropertyFinish(CR_INVALID_PROPERTY, Machine);

    Result = CM_Set_Class_Registry_PropertyW((LPGUID)ClassGuid, Property + 1, PropertyBuffer, PropertyBufferSize, 0,
                                             Machine);
    return ClassPropertyFinish(Result, Machine);
}

BOOL
WINAPI
SetupDiSetClassRegistryPropertyA(
    _In_ CONST GUID *ClassGuid,
    _In_ DWORD Property,
    _In_reads_bytes_opt_(PropertyBufferSize) CONST BYTE *PropertyBuffer,
    _In_ DWORD PropertyBufferSize,
    _In_opt_ PCSTR MachineName,
    _Reserved_ PVOID Reserved)
{
    HMACHINE Machine = NULL;
    CONFIGRET Result;

    if (Reserved)
    {
        SetLastError(ERROR_INVALID_PARAMETER);
        return FALSE;
    }
    if (MachineName)
    {
        Result = CM_Connect_MachineA(MachineName, &Machine);
        if (Result != CR_SUCCESS)
            return ClassPropertyFinish(Result, NULL);
    }
    if (Property >= SPCRP_MAXIMUM_PROPERTY)
        return ClassPropertyFinish(CR_INVALID_PROPERTY, Machine);

    Result = CM_Set_Class_Registry_PropertyA((LPGUID)ClassGuid, Property + 1, PropertyBuffer, PropertyBufferSize, 0,
                                             Machine);
    return ClassPropertyFinish(Result, Machine);
}
