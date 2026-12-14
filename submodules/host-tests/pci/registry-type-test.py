# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     The PCI driver reads its debugging device and interrupt policy values only as REG_DWORD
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


def routine(source: str, header: str) -> str:
    start = source.index(header) + 1
    return source[start:source.index("\n}\n", start) + 3]


def guard(text: str, declaration: str, replacement: str, names: dict) -> str:
    assert text.count(declaration) == 1
    head, body = text.split(declaration)
    for name, field in names.items():
        body = re.sub(r"(?<![.>])\b" + name + r"\b", field, body)
    return head + replacement + body


parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--cc", required=True)
args = parser.parse_args()
pci = (args.root / "drivers/bus/pci/pci.c").read_text()

locate = routine(pci, "\nstatic\nCODE_SEG(\"INIT\")\nVOID\nPciLocateKdDevices(VOID)\n")
locate = guard(locate, "    ULONG BusNumber, SlotNumber;\n", "",
               {"BusNumber": "Kd.First", "SlotNumber": "Kd.Second"})

policy = routine(pci, "\nstatic\nCODE_SEG(\"INIT\")\nVOID\nPciReadInterruptPolicy(\n")
policy = guard(policy, "    ULONG EnableMsi = 1;\n    ULONG EnableMsix = 1;\n", "    Policy.First = 1;\n    Policy.Second = 1;\n",
               {"EnableMsi": "Policy.First", "EnableMsix": "Policy.Second"})

fixture = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define _In_opt_
#define CODE_SEG(s)
typedef void VOID, *PVOID;
typedef unsigned char BOOLEAN, UCHAR;
typedef uint16_t USHORT, WCHAR, *PWSTR;
typedef uint32_t ULONG;
typedef int32_t LONG, NTSTATUS;
typedef struct { USHORT Length, MaximumLength; PWSTR Buffer; } UNICODE_STRING, *PUNICODE_STRING;
typedef struct { union { struct { ULONG DeviceNumber:5; ULONG FunctionNumber:3; ULONG Reserved:24; } bits; ULONG AsULONG; } u; } PCI_SLOT_NUMBER;
typedef struct { UCHAR DeviceNumber, FunctionNumber, BusNumber; BOOLEAN InUse; } PCI_TYPE1_CFG_CYCLE_BITS;
#define TRUE 1
#define FALSE 0
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS ((NTSTATUS)0)
#define STATUS_BUFFER_OVERFLOW ((NTSTATUS)0x80000005)
#define RTL_NUMBER_OF(a) (sizeof(a) / sizeof((a)[0]))
#define RtlZeroMemory(p, n) memset((p), 0, (n))
#define DPRINT1(...) ((void)0)
""" + STANDIN + r"""
static int Checks, Failures;
static const char *Case;
#define CHECK(x) do { Checks++; if (!(x)) { \
    Failures++; fprintf(stderr, "%s: line %d: %s\n", Case, __LINE__, #x); \
} } while (0)

typedef struct { UCHAR Before[32]; ULONG First; UCHAR Middle[32]; ULONG Second; UCHAR After[32]; } GUARDED;
static GUARDED Kd, Policy;
static BOOLEAN HasDebuggingDevice, PciMsiEnabledByPolicy, PciMsixEnabledByPolicy;
static PCI_TYPE1_CFG_CYCLE_BITS PciDebuggingDevice[2];

static int GuardsIntact(const GUARDED *Guarded)
{
    unsigned i;
    for (i = 0; i < 32; i++)
        if (Guarded->Before[i] != 0 || Guarded->Middle[i] != 0 || Guarded->After[i] != 0)
            return 0;
    return 1;
}

static void Reset(void)
{
    memset(&Kd, 0, sizeof(Kd));
    memset(&Policy, 0, sizeof(Policy));
    memset(StandInValues, 0, sizeof(StandInValues));
    memset(PciDebuggingDevice, 0, sizeof(PciDebuggingDevice));
    HasDebuggingDevice = FALSE;
    PciMsiEnabledByPolicy = PciMsixEnabledByPolicy = FALSE;
}

static void RtlStringCbPrintfW(PWSTR Buffer, size_t Size, const WCHAR *Format, ULONG Index)
{
    (void)Size; (void)Format; (void)Index;
    Buffer[0] = 0;
}

static void RtlCopyUnicodeString(PUNICODE_STRING Destination, const UNICODE_STRING *Source)
{
    memcpy(Destination->Buffer, Source->Buffer, Source->Length);
    Destination->Length = Source->Length;
}

static NTSTATUS RtlAppendUnicodeToString(PUNICODE_STRING Destination, const WCHAR *Source)
{
    size_t Length = 0;
    while (Source[Length])
        Length++;
    if (Destination->Length + (Length + 1) * sizeof(WCHAR) > Destination->MaximumLength)
        return STATUS_BUFFER_OVERFLOW;
    memcpy((UCHAR *)Destination->Buffer + Destination->Length, Source, (Length + 1) * sizeof(WCHAR));
    Destination->Length += (USHORT)(Length * sizeof(WCHAR));
    return STATUS_SUCCESS;
}
""" + locate + policy + r"""
int main(void)
{
    static WCHAR PathBuffer[] = u"\\Registry\\Machine\\System\\CurrentControlSet\\Services\\pci";
    UNICODE_STRING Path = { sizeof(PathBuffer) - sizeof(WCHAR), sizeof(PathBuffer), PathBuffer };
    static const WCHAR Text[] = u"1";
    static const ULONG Bus = 2, Slot = 3, Zero = 0;

    Case = "debugging device Bus stored as REG_SZ";
    Reset();
    StandInValues[0] = (STAND_IN_VALUE){ u"Bus", REG_SZ, Text, sizeof(Text) };
    StandInValues[1] = (STAND_IN_VALUE){ u"Slot", REG_DWORD, &Slot, sizeof(Slot) };
    PciLocateKdDevices();
    CHECK(GuardsIntact(&Kd));
    CHECK(!HasDebuggingDevice && !PciDebuggingDevice[0].InUse);

    Case = "debugging device stored as REG_DWORD";
    Reset();
    StandInValues[0] = (STAND_IN_VALUE){ u"Bus", REG_DWORD, &Bus, sizeof(Bus) };
    StandInValues[1] = (STAND_IN_VALUE){ u"Slot", REG_DWORD, &Slot, sizeof(Slot) };
    PciLocateKdDevices();
    CHECK(HasDebuggingDevice && PciDebuggingDevice[0].InUse && PciDebuggingDevice[0].BusNumber == 2 &&
          PciDebuggingDevice[0].DeviceNumber == 3);

    Case = "EnableMSI stored as REG_SZ";
    Reset();
    StandInValues[0] = (STAND_IN_VALUE){ u"EnableMSI", REG_SZ, Text, sizeof(Text) };
    PciReadInterruptPolicy(&Path);
    CHECK(GuardsIntact(&Policy));
    CHECK(Policy.First == 1 && PciMsiEnabledByPolicy && PciMsixEnabledByPolicy);

    Case = "EnableMSI stored as REG_DWORD";
    Reset();
    StandInValues[0] = (STAND_IN_VALUE){ u"EnableMSI", REG_DWORD, &Zero, sizeof(Zero) };
    PciReadInterruptPolicy(&Path);
    CHECK(!PciMsiEnabledByPolicy && PciMsixEnabledByPolicy);

    printf("pci registry type: %d checks, %d failures\n", Checks, Failures);
    return Failures ? 1 : 0;
}
"""

with tempfile.TemporaryDirectory() as directory:
    source = Path(directory) / "test.c"
    program = Path(directory) / "test"
    source.write_text(re.sub(r'\bL"', 'u"', fixture))
    subprocess.run([args.cc, "-std=c11", "-Wall", "-Wno-unused-function", "-o", str(program), str(source)], check=True)
    raise SystemExit(subprocess.run([str(program)]).returncode)
