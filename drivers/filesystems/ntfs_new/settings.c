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
VOID
NtfsQueryDwordSetting(_In_ HANDLE Key,
                      _In_ PCWSTR Name,
                      _Inout_ PULONG Value)
{
    ULONG Buffer[(FIELD_OFFSET(KEY_VALUE_PARTIAL_INFORMATION, Data) + 2 * sizeof(ULONG) - 1) / sizeof(ULONG)];
    PKEY_VALUE_PARTIAL_INFORMATION Info = (PKEY_VALUE_PARTIAL_INFORMATION)Buffer;
    UNICODE_STRING ValueName;
    ULONG ResultLength;
    NTSTATUS Status;

    C_ASSERT(sizeof(Buffer) >= FIELD_OFFSET(KEY_VALUE_PARTIAL_INFORMATION, Data) + sizeof(ULONG));

    RtlInitUnicodeString(&ValueName, Name);
    Status = ZwQueryValueKey(Key, &ValueName, KeyValuePartialInformation, Info, sizeof(Buffer), &ResultLength);
    if (NT_SUCCESS(Status) && Info->DataLength >= sizeof(ULONG))
        *Value = *(ULONG UNALIGNED *)Info->Data;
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

    InitializeObjectAttributes(&Attributes, &KeyName, OBJ_CASE_INSENSITIVE | OBJ_KERNEL_HANDLE, NULL, NULL);
    if (NT_SUCCESS(ZwOpenKey(&Key, KEY_QUERY_VALUE, &Attributes)))
    {
        NtfsQueryDwordSetting(Key, L"NtfsDisable8dot3NameCreation", &Disable8dot3NameCreation);
        ZwClose(Key);
    }

    /* FIXME: Values 2 (per volume) and 3 (all but the system volume) disable short names on every volume. */
    NtfsSetGenerate8dot3Names(Disable8dot3NameCreation == 0);
}
