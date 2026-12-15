# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     QuerySymbolicLinkNamesFromStorage returns no links when it fails
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
from pathlib import Path
import re
import subprocess
import tempfile


parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--cc", required=True)
args = parser.parse_args()
symlink = (args.root / "drivers/storage/mountmgr/symlink.c").read_text(encoding="latin-1")


def routine(name, returns):
    match = re.search(r"(?ms)^%s\n%s\(.*?^\}\n" % (returns, name), symlink)
    if not match:
        raise RuntimeError("%s not found in symlink.c" % name)
    return match.group(0)


fixture = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define IN
#define OUT
#define OPTIONAL
#define NTAPI
#define UNREFERENCED_PARAMETER(p) ((void)(p))
typedef void VOID, *PVOID;
typedef unsigned char UCHAR, BOOLEAN;
typedef uint16_t USHORT, WCHAR, *PWSTR;
typedef uint32_t ULONG, *PULONG;
typedef int32_t NTSTATUS;
typedef size_t SIZE_T;
typedef struct { ULONG Data1; USHORT Data2, Data3; UCHAR Data4[8]; } GUID, *PGUID, *LPGUID;
typedef struct { USHORT Length, MaximumLength; PWSTR Buffer; } UNICODE_STRING, *PUNICODE_STRING;
typedef struct { USHORT UniqueIdLength; UCHAR UniqueId[1]; } MOUNTDEV_UNIQUE_ID, *PMOUNTDEV_UNIQUE_ID;
typedef struct { PMOUNTDEV_UNIQUE_ID UniqueId; } DEVICE_INFORMATION, *PDEVICE_INFORMATION;
typedef struct { int Unused; } DEVICE_EXTENSION, *PDEVICE_EXTENSION;
typedef NTSTATUS (NTAPI *PRTL_QUERY_REGISTRY_ROUTINE)(PWSTR, ULONG, PVOID, ULONG, PVOID, PVOID);
typedef struct { PRTL_QUERY_REGISTRY_ROUTINE QueryRoutine; ULONG Flags; PWSTR Name; PVOID EntryContext;
                 ULONG DefaultType; PVOID DefaultData; ULONG DefaultLength; } RTL_QUERY_REGISTRY_TABLE;
#define TRUE 1
#define FALSE 0
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS ((NTSTATUS)0)
#define STATUS_UNSUCCESSFUL ((NTSTATUS)0xC0000001)
#define STATUS_INSUFFICIENT_RESOURCES ((NTSTATUS)0xC000009A)
#define STATUS_NOT_FOUND ((NTSTATUS)0xC0000225)
#define UNICODE_NULL ((WCHAR)0)
#define REG_BINARY 3
#define RTL_REGISTRY_ABSOLUTE 0
#define RtlZeroMemory(p, n) memset((p), 0, (n))
#define RtlCopyMemory memcpy

static WCHAR DatabasePathBuffer[] = { 'D', 'B', 0 };
static PWSTR DatabasePath = DatabasePathBuffer;

static size_t WideLength(const WCHAR *s) { size_t n = 0; while (s[n]) n++; return n; }
static void RtlInitUnicodeString(PUNICODE_STRING String, PWSTR Source)
{
    String->Buffer = Source;
    String->Length = (USHORT)(WideLength(Source) * sizeof(WCHAR));
    String->MaximumLength = String->Length + sizeof(WCHAR);
}
static SIZE_T RtlCompareMemory(const void *a, const void *b, SIZE_T n)
{
    SIZE_T i = 0;
    while (i < n && ((const UCHAR *)a)[i] == ((const UCHAR *)b)[i]) i++;
    return i;
}

/* Registry values of the mount manager database */
#define MAX_VALUES 8
static struct { WCHAR Name[32]; UCHAR Data[4]; ULONG Length; } Values[MAX_VALUES];
static int ValueCount;
static int QueryCalls, FailQueryCall;
static int AllocCalls, FailAllocCall;
static int FailVolumeName;
static void *Freed;

static void AddValue(const char *Name, const UCHAR *Data, ULONG Length)
{
    int i;
    for (i = 0; Name[i]; i++) Values[ValueCount].Name[i] = (WCHAR)Name[i];
    Values[ValueCount].Name[i] = 0;
    memcpy(Values[ValueCount].Data, Data, Length);
    Values[ValueCount].Length = Length;
    ValueCount++;
}

static NTSTATUS RtlQueryRegistryValues(ULONG RelativeTo, PWSTR Path, RTL_QUERY_REGISTRY_TABLE *Table, PVOID Context, PVOID Environment)
{
    int i;
    (void)RelativeTo; (void)Path; (void)Environment;
    ++QueryCalls;
    for (i = 0; i < ValueCount; i++)
        Table[0].QueryRoutine(Values[i].Name, REG_BINARY, Values[i].Data, Values[i].Length, Context, Table[0].EntryContext);
    return QueryCalls == FailQueryCall ? STATUS_UNSUCCESSFUL : STATUS_SUCCESS;
}

static NTSTATUS RtlWriteRegistryValue(ULONG RelativeTo, PWSTR Path, PWSTR Name, ULONG Type, PVOID Data, ULONG Length)
{
    char Narrow[32];
    int i;
    (void)RelativeTo; (void)Path; (void)Type;
    for (i = 0; Name[i] && i < 31; i++) Narrow[i] = (char)Name[i];
    Narrow[i] = 0;
    AddValue(Narrow, Data, Length);
    return STATUS_SUCCESS;
}

static PVOID AllocatePool(SIZE_T Size)
{
    return ++AllocCalls == FailAllocCall ? NULL : calloc(1, Size);
}
static VOID FreePool(PVOID P) { Freed = P; free(P); }

static BOOLEAN IsDriveLetter(PUNICODE_STRING Name)
{
    return Name->Length == 14 * sizeof(WCHAR) && Name->Buffer[13] == ':';
}

static NTSTATUS CreateNewVolumeName(PUNICODE_STRING VolumeName, PGUID Guid)
{
    static WCHAR Name[] = { 'V', 'o', 'l', 'u', 'm', 'e', 0 };
    (void)Guid;
    if (FailVolumeName)
        return STATUS_INSUFFICIENT_RESOURCES;
    VolumeName->Buffer = Name;
    VolumeName->Length = 12;
    VolumeName->MaximumLength = 14;
    return STATUS_SUCCESS;
}
"""

harness = r"""
static int Checks, Failures;
static void Check(int Condition, const char *What)
{
    Checks++;
    if (!Condition)
        Failures++;
    printf("%s %s\n", Condition ? "ok  " : "fail", What);
}

static UCHAR Id[4] = { 1, 2, 3, 4 };
static UCHAR OtherId[4] = { 9, 9, 9, 9 };
static UCHAR UniqueIdBuffer[sizeof(MOUNTDEV_UNIQUE_ID) + 4];
static DEVICE_INFORMATION Information;
static DEVICE_EXTENSION Extension;
static GUID Guid;
#define POISON ((PUNICODE_STRING)(uintptr_t)0x7e7e7e7e)

static NTSTATUS Query(const char *Suggested, BOOLEAN NoOther, BOOLEAN HasGuid, PUNICODE_STRING *Links, ULONG *Count)
{
    UNICODE_STRING SuggestedName;
    static WCHAR Buffer[32];
    int i;
    *Links = POISON;
    *Count = 0x7e7e;
    if (Suggested)
    {
        for (i = 0; Suggested[i]; i++) Buffer[i] = (WCHAR)Suggested[i];
        Buffer[i] = 0;
        RtlInitUnicodeString(&SuggestedName, Buffer);
    }
    return QuerySymbolicLinkNamesFromStorage(&Extension, &Information, Suggested ? &SuggestedName : NULL,
                                             NoOther, Links, Count, HasGuid, &Guid);
}

static void Reset(void)
{
    ValueCount = QueryCalls = FailQueryCall = AllocCalls = FailAllocCall = FailVolumeName = 0;
    Freed = NULL;
    AddValue("\\DosDevices\\E:", Id, 4);
    AddValue("\\??\\Volume{x}", Id, 4);
    AddValue("\\DosDevices\\F:", OtherId, 4);
}

int main(void)
{
    PUNICODE_STRING Links;
    ULONG Count;
    NTSTATUS Status;

    ((PMOUNTDEV_UNIQUE_ID)UniqueIdBuffer)->UniqueIdLength = 4;
    memcpy(((PMOUNTDEV_UNIQUE_ID)UniqueIdBuffer)->UniqueId, Id, 4);
    Information.UniqueId = (PMOUNTDEV_UNIQUE_ID)UniqueIdBuffer;

    Reset();
    Status = Query(NULL, FALSE, FALSE, &Links, &Count);
    Check(Status == STATUS_SUCCESS && Count == 2 && Links != NULL && Links != POISON &&
          Links[0].Length != 0 && Links[1].Length != 0,
          "the two links of the device are returned");

    Reset();
    Status = Query(NULL, FALSE, TRUE, &Links, &Count);
    Check(Status == STATUS_SUCCESS && Count == 3 && Links != NULL && Links != POISON && Links[0].Length == 12,
          "with a GUID, the new volume name comes first");

    Reset();
    ValueCount = 1;
    Values[0].Data[0] = 7;
    Status = Query(NULL, FALSE, FALSE, &Links, &Count);
    Check(Status == STATUS_NOT_FOUND && Count == 0,
          "a device with no link in the database gets STATUS_NOT_FOUND and no link");

    Reset();
    FailAllocCall = 1;
    Status = Query(NULL, FALSE, FALSE, &Links, &Count);
    Check(Status == STATUS_INSUFFICIENT_RESOURCES && Count == 0 && Links == NULL,
          "when the link table cannot be allocated, no link is returned");

    Reset();
    FailVolumeName = 1;
    Status = Query(NULL, FALSE, TRUE, &Links, &Count);
    Check(!NT_SUCCESS(Status) && Count == 0 && Links == NULL,
          "when the volume name cannot be created, the freed table is not returned");

    Reset();
    ValueCount = 0;
    FailQueryCall = 2;
    Status = Query("\\DosDevices\\Ab", TRUE, FALSE, &Links, &Count);
    Check(Status == STATUS_NOT_FOUND && Count == 0,
          "when the count after writing the suggested link fails, no link is returned");

    printf("checks: %d failures: %d\n", Checks, Failures);
    return Failures != 0;
}
"""

code = "\n".join([fixture,
                  routine("SymbolicLinkNamesFromUniqueIdCount", "NTSTATUS\nNTAPI"),
                  routine("SymbolicLinkNamesFromUniqueIdQuery", "NTSTATUS\nNTAPI"),
                  routine("QuerySymbolicLinkNamesFromStorage", "NTSTATUS"),
                  harness])
with tempfile.TemporaryDirectory() as work:
    work = Path(work)
    (work / "test.c").write_text(code)
    subprocess.run([args.cc, "-O1", "-w", str(work / "test.c"), "-o", str(work / "test")], check=True)
    result = subprocess.run([str(work / "test")])
raise SystemExit(result.returncode)
