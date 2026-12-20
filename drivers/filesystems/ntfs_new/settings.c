/*
 * PROJECT:     LiberNT NTFS File System Driver
 * LICENSE:     MIT (https://spdx.org/licenses/MIT)
 * PURPOSE:     Read the file system settings the driver honours
 * COPYRIGHT:   Copyright 2026 LiberNT
 */

#include "ntfspch.h"

#ifdef ALLOC_PRAGMA
#pragma alloc_text(INIT, NtfsReadFileSystemSettings)
#endif

static
ULONG
NtfsQueryDwordSetting(_In_ HANDLE Key, _In_ PCWSTR Name)
{
    ULONG Buffer[(FIELD_OFFSET(KEY_VALUE_PARTIAL_INFORMATION, Data) + 2 * sizeof(ULONG) - 1) / sizeof(ULONG)];
    PKEY_VALUE_PARTIAL_INFORMATION Info = (PKEY_VALUE_PARTIAL_INFORMATION)Buffer;
    UNICODE_STRING ValueName;
    ULONG ResultLength;
    NTSTATUS Status;

    C_ASSERT(sizeof(Buffer) >= FIELD_OFFSET(KEY_VALUE_PARTIAL_INFORMATION, Data) + sizeof(ULONG));

    ASSERT(KeGetCurrentIrql() == PASSIVE_LEVEL);
    ASSERT(Key != NULL);
    ASSERT(Name != NULL);

    RtlInitUnicodeString(&ValueName, Name);
    Status = ZwQueryValueKey(Key, &ValueName, KeyValuePartialInformation, Info, sizeof(Buffer), &ResultLength);
    if (!NT_SUCCESS(Status) ||
        ResultLength != FIELD_OFFSET(KEY_VALUE_PARTIAL_INFORMATION, Data) + sizeof(ULONG) ||
        Info->DataLength != sizeof(ULONG))
    {
        return 0;
    }

    /* Windows 11 also honours a four-byte REG_BINARY short-name setting. */
    if (Info->Type != REG_DWORD && Info->Type != REG_BINARY)
        return 0;

    return *(ULONG UNALIGNED *)Info->Data;
}

VOID
NtfsReadFileSystemSettings(VOID)
{
    UNICODE_STRING KeyName =
        RTL_CONSTANT_STRING(L"\\Registry\\Machine\\SYSTEM\\CurrentControlSet\\Control\\FileSystem");
    OBJECT_ATTRIBUTES Attributes;
    ULONG Disable8dot3NameCreation = 0;
    HANDLE Key;

    PAGED_CODE();
    ASSERT(KeGetCurrentIrql() == PASSIVE_LEVEL);

    InitializeObjectAttributes(&Attributes, &KeyName, OBJ_CASE_INSENSITIVE | OBJ_KERNEL_HANDLE, NULL, NULL);
    if (NT_SUCCESS(ZwOpenKey(&Key, KEY_QUERY_VALUE, &Attributes)))
    {
        Disable8dot3NameCreation = NtfsQueryDwordSetting(Key, L"NtfsDisable8dot3NameCreation");
        ZwClose(Key);
    }

    /* FIXME: Values 2 (per volume) and 3 (all but the system volume) disable short names on every volume. */
    NtfsSetGenerate8dot3Names(Disable8dot3NameCreation == 0);
}
