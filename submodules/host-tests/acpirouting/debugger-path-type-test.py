# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     The ACPI driver reads the debugging device Path only as REG_SZ
# COPYRIGHT:   Copyright 2026 LiberNT
#
# The stand-in RtlQueryRegistryValues follows the Microsoft Learn page
# "RtlQueryRegistryValues function (wdm.h)" for RTL_QUERY_REGISTRY_DIRECT and
# RTL_QUERY_REGISTRY_TYPECHECK.

import argparse
from pathlib import Path
import re
import subprocess
import tempfile

STANDIN = r"""
/*
 * Stand-in for RtlQueryRegistryValues, following the Microsoft Learn page
 * "RtlQueryRegistryValues function (wdm.h)" for RTL_QUERY_REGISTRY_DIRECT
 * and RTL_QUERY_REGISTRY_TYPECHECK: with DIRECT, a string value is stored in
 * the UNICODE_STRING that EntryContext points to (allocated when its Buffer
 * is NULL), other data of up to sizeof(ULONG) bytes is stored at EntryContext,
 * and larger data uses the signed LONG at EntryContext as the buffer size.
 * With TYPECHECK, the type in the high byte of DefaultType must match the
 * stored value or the call fails without storing anything.
 */
#define RTL_QUERY_REGISTRY_REQUIRED 0x00000004
#define RTL_QUERY_REGISTRY_NOEXPAND 0x00000010
#define RTL_QUERY_REGISTRY_DIRECT 0x00000020
#define RTL_QUERY_REGISTRY_TYPECHECK 0x00000100
#define RTL_QUERY_REGISTRY_TYPECHECK_SHIFT 24
#define RTL_REGISTRY_ABSOLUTE 0
#define RTL_REGISTRY_SERVICES 1
#define RTL_REGISTRY_CONTROL 2
#define RTL_REGISTRY_HANDLE 0x40000000
#define RTL_REGISTRY_OPTIONAL 0x80000000
#define REG_NONE 0
#define REG_SZ 1
#define REG_EXPAND_SZ 2
#define REG_BINARY 3
#define REG_DWORD 4
#define REG_MULTI_SZ 7
#define STATUS_OBJECT_NAME_NOT_FOUND ((NTSTATUS)0xC0000034)
#define STATUS_OBJECT_TYPE_MISMATCH ((NTSTATUS)0xC0000024)
#define STATUS_BUFFER_TOO_SMALL ((NTSTATUS)0xC0000023)
typedef NTSTATUS (*PRTL_QUERY_REGISTRY_ROUTINE)(PWSTR, ULONG, PVOID, ULONG, PVOID, PVOID);
typedef struct { PRTL_QUERY_REGISTRY_ROUTINE QueryRoutine; ULONG Flags; PWSTR Name; PVOID EntryContext; ULONG DefaultType; PVOID DefaultData; ULONG DefaultLength; } RTL_QUERY_REGISTRY_TABLE, *PRTL_QUERY_REGISTRY_TABLE;

typedef struct { const WCHAR *Name; ULONG Type; const void *Data; ULONG Length; } STAND_IN_VALUE;
static STAND_IN_VALUE StandInValues[8];
static int StandInIsString(ULONG Type) { return Type == REG_SZ || Type == REG_EXPAND_SZ || Type == REG_MULTI_SZ; }
static int StandInNameEqual(const WCHAR *a, const WCHAR *b) { while (*a && *a == *b) { a++; b++; } return *a == *b; }

static NTSTATUS StandInStore(PVOID Context, ULONG Type, const void *Data, ULONG Length)
{
    if (StandInIsString(Type))
    {
        PUNICODE_STRING String = Context;
        if (String->Buffer == NULL)
        {
            String->Buffer = malloc(Length);
            String->MaximumLength = (USHORT)Length;
        }
        else if (String->MaximumLength < Length)
        {
            return STATUS_BUFFER_TOO_SMALL;
        }
        memcpy(String->Buffer, Data, Length);
        String->Length = (USHORT)(Length >= sizeof(WCHAR) ? Length - sizeof(WCHAR) : 0);
        return STATUS_SUCCESS;
    }
    if (Length <= sizeof(ULONG))
    {
        memcpy(Context, Data, Length);
        return STATUS_SUCCESS;
    }
    {
        LONG Size;
        memcpy(&Size, Context, sizeof(Size));
        if (Size < 0)
        {
            if ((ULONG)-Size < Length)
                return STATUS_BUFFER_TOO_SMALL;
            memcpy(Context, Data, Length);
            return STATUS_SUCCESS;
        }
        if ((ULONG)Size < Length + 2 * sizeof(ULONG))
            return STATUS_BUFFER_TOO_SMALL;
        ((ULONG *)Context)[0] = Length;
        ((ULONG *)Context)[1] = Type;
        memcpy((ULONG *)Context + 2, Data, Length);
        return STATUS_SUCCESS;
    }
}

static NTSTATUS RtlQueryRegistryValues(ULONG RelativeTo, const WCHAR *Path, PRTL_QUERY_REGISTRY_TABLE Table, PVOID Context, PVOID Environment)
{
    (void)RelativeTo; (void)Path; (void)Context; (void)Environment;
    for (; Table->QueryRoutine != NULL || Table->Name != NULL; Table++)
    {
        STAND_IN_VALUE *Value = NULL;
        unsigned i;

        if (!(Table->Flags & RTL_QUERY_REGISTRY_DIRECT))
            continue;
        for (i = 0; i < sizeof(StandInValues) / sizeof(StandInValues[0]); i++)
        {
            if (StandInValues[i].Name && StandInNameEqual(StandInValues[i].Name, Table->Name))
                Value = &StandInValues[i];
        }
        if (Value == NULL)
        {
            ULONG Type = Table->DefaultType & 0xFFFFFF;
            NTSTATUS Status;
            if (Type == REG_NONE)
            {
                if (Table->Flags & RTL_QUERY_REGISTRY_REQUIRED)
                    return STATUS_OBJECT_NAME_NOT_FOUND;
                continue;
            }
            Status = StandInStore(Table->EntryContext, Type, Table->DefaultData, Table->DefaultLength);
            if (Status < 0)
                return Status;
            continue;
        }
        if ((Table->Flags & RTL_QUERY_REGISTRY_TYPECHECK) &&
            (Table->DefaultType >> RTL_QUERY_REGISTRY_TYPECHECK_SHIFT) != Value->Type)
        {
            return STATUS_OBJECT_TYPE_MISMATCH;
        }
        {
            NTSTATUS Status = StandInStore(Table->EntryContext, Value->Type, Value->Data, Value->Length);
            if (Status < 0)
                return Status;
        }
    }
    return STATUS_SUCCESS;
}
"""

parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--cc", required=True)
args = parser.parse_args()
acpienum = (args.root / "drivers/bus/acpi/acpienum.c").read_text()
start = acpienum.index("\nstatic\nACPI_HANDLE\nBuspGetDebuggerDevice(VOID)\n") + 1
routine = acpienum[start:acpienum.index("\n}\n", start) + 3]
declaration = "    UNICODE_STRING Value;\n"
assert routine.count(declaration) == 1
head, body = routine.split(declaration)
routine = head + re.sub(r"(?<![.>])\bValue\b", "Guarded.Value", body)

fixture = r"""
#include <setjmp.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef void VOID, *PVOID, *ACPI_HANDLE;
typedef char CHAR;
typedef const char *ACPI_STRING;
typedef unsigned char UCHAR;
typedef uint16_t USHORT, WCHAR, *PWSTR;
typedef uint32_t ULONG, ACPI_STATUS;
typedef int32_t LONG, NTSTATUS;
typedef struct { USHORT Length, MaximumLength; PWSTR Buffer; } UNICODE_STRING, *PUNICODE_STRING;
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS ((NTSTATUS)0)
#define AE_OK 0
#define AE_NOT_FOUND 5
#define ACPI_FAILURE(s) ((s) != AE_OK)
#define ANSI_NULL 0
#define RTL_NUMBER_OF(a) (sizeof(a) / sizeof((a)[0]))
#define RtlZeroMemory(p, n) memset((p), 0, (n))
#define DPRINT1(...) ((void)0)
""" + STANDIN + r"""
static int Checks, Failures;
static const char *Case;
#define CHECK(x) do { Checks++; if (!(x)) { \
    Failures++; fprintf(stderr, "%s: line %d: %s\n", Case, __LINE__, #x); \
} } while (0)

static struct { UCHAR Before[32]; UNICODE_STRING Value; UCHAR After[64]; } Guarded;
static char LookedUp[128];
static int Lookups;
static int DeviceHandle;

static ACPI_STATUS AcpiGetHandle(ACPI_HANDLE Parent, ACPI_STRING Path, ACPI_HANDLE *Handle)
{
    (void)Parent;
    Lookups++;
    snprintf(LookedUp, sizeof(LookedUp), "%s", Path);
    if (strcmp(Path, "\\_SB.UAR1") != 0)
        return AE_NOT_FOUND;
    *Handle = &DeviceHandle;
    return AE_OK;
}

static int GuardsIntact(void)
{
    unsigned i;
    for (i = 0; i < sizeof(Guarded.Before); i++)
        if (Guarded.Before[i] != 0xA5)
            return 0;
    for (i = 0; i < sizeof(Guarded.After); i++)
        if (Guarded.After[i] != 0xA5)
            return 0;
    return 1;
}

static void Reset(void)
{
    memset(&Guarded, 0xA5, sizeof(Guarded));
    memset(StandInValues, 0, sizeof(StandInValues));
    LookedUp[0] = 0;
    Lookups = 0;
}

static sigjmp_buf Fault;
static void OnFault(int Signal) { siglongjmp(Fault, Signal); }
""" + routine + r"""
static ACPI_HANDLE Run(int *Faulted)
{
    static volatile ACPI_HANDLE Result;
    Result = NULL;
    *Faulted = 0;
    signal(SIGSEGV, OnFault);
    signal(SIGBUS, OnFault);
    if (sigsetjmp(Fault, 1) == 0)
        Result = BuspGetDebuggerDevice();
    else
        *Faulted = 1;
    signal(SIGSEGV, SIG_DFL);
    signal(SIGBUS, SIG_DFL);
    return Result;
}

int main(void)
{
    static const WCHAR Text[] = u"\\_SB.UAR1";
    static const UCHAR Binary[16] = { 0 };
    static const ULONG Number = 0x00200010;
    int Faulted;
    ACPI_HANDLE Handle;

    Case = "Path stored as REG_BINARY";
    Reset();
    StandInValues[0] = (STAND_IN_VALUE){ u"Path", REG_BINARY, Binary, sizeof(Binary) };
    Handle = Run(&Faulted);
    CHECK(!Faulted);
    CHECK(GuardsIntact());
    CHECK(Handle == NULL && Lookups == 0);

    Case = "Path stored as REG_DWORD";
    Reset();
    StandInValues[0] = (STAND_IN_VALUE){ u"Path", REG_DWORD, &Number, sizeof(Number) };
    Handle = Run(&Faulted);
    CHECK(!Faulted && Handle == NULL && Lookups == 0);

    Case = "Path stored as REG_SZ";
    Reset();
    StandInValues[0] = (STAND_IN_VALUE){ u"Path", REG_SZ, Text, sizeof(Text) };
    Handle = Run(&Faulted);
    CHECK(!Faulted && Handle == &DeviceHandle && strcmp(LookedUp, "\\_SB.UAR1") == 0 && GuardsIntact());

    printf("acpi debugger device path: %d checks, %d failures\n", Checks, Failures);
    return Failures ? 1 : 0;
}
"""

with tempfile.TemporaryDirectory() as directory:
    source = Path(directory) / "test.c"
    program = Path(directory) / "test"
    source.write_text(re.sub(r'\bL"', 'u"', fixture))
    subprocess.run([args.cc, "-std=c11", "-D_XOPEN_SOURCE=700", "-D_DARWIN_C_SOURCE", "-Wall", "-Wno-unused-function", "-O0",
                    "-o", str(program), str(source)], check=True)
    raise SystemExit(subprocess.run([str(program)]).returncode)
