# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that the keyboard and mouse class drivers refuse registry settings of another type
# COPYRIGHT:   Copyright 2026 LiberNT
#
# The stand-in RtlQueryRegistryValues follows the rules that the Microsoft Learn page
# "RtlQueryRegistryValues function (wdm.h)" gives for RTL_QUERY_REGISTRY_DIRECT and
# RTL_QUERY_REGISTRY_TYPECHECK. With TYPECHECK, the type in the high byte of DefaultType must match the
# stored type or the call fails with STATUS_OBJECT_TYPE_MISMATCH. Without it, a string value is stored in
# the UNICODE_STRING that EntryContext points at, and a non-string value of at most sizeof(ULONG) bytes
# is stored at EntryContext.
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

PREFIX = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define IN
#define OUT
#define WARN_(...) ((void)0)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS 0
#define STATUS_NO_MEMORY ((NTSTATUS)0xC0000017)
#define STATUS_BUFFER_TOO_SMALL ((NTSTATUS)0xC0000023)
#define STATUS_OBJECT_TYPE_MISMATCH ((NTSTATUS)0xC0000024)
#define STATUS_OBJECT_NAME_NOT_FOUND ((NTSTATUS)0xC0000034)
#define RTL_QUERY_REGISTRY_DIRECT 0x00000020
#define RTL_QUERY_REGISTRY_TYPECHECK 0x00000100
#define RTL_QUERY_REGISTRY_TYPECHECK_SHIFT 24
#define RTL_REGISTRY_ABSOLUTE 0
#define RTL_REGISTRY_OPTIONAL 0x80000000
#define REG_NONE 0
#define REG_SZ 1
#define REG_DWORD 4
#define UNICODE_NULL 0
#define PagedPool 1
#define CLASS_TAG 0
#define RtlZeroMemory(p, n) memset((p), 0, (n))
typedef int NTSTATUS, LONG;
typedef unsigned int ULONG;
typedef unsigned char BOOLEAN;
typedef unsigned short USHORT, WCHAR;
typedef const WCHAR *PCWSTR;
typedef void *PVOID, *PDEVICE_OBJECT;
typedef struct { USHORT Length, MaximumLength; WCHAR *Buffer; } UNICODE_STRING, *PUNICODE_STRING;
typedef struct { PVOID QueryRoutine; ULONG Flags; PCWSTR Name; PVOID EntryContext; ULONG DefaultType; PVOID DefaultData; ULONG DefaultLength; } RTL_QUERY_REGISTRY_TABLE;

static size_t Chars(PCWSTR s) { size_t n = 0; while (s[n]) n++; return n; }
static PVOID ExAllocatePoolWithTag(int Type, size_t Size, ULONG Tag) { return malloc(Size); }
static void ExFreePoolWithTag(PVOID Block, ULONG Tag) { free(Block); }
static void RtlCopyUnicodeString(PUNICODE_STRING Destination, const UNICODE_STRING *Source)
{
    memcpy(Destination->Buffer, Source->Buffer, Source->Length);
    Destination->Length = Source->Length;
}
static NTSTATUS RtlAppendUnicodeToString(PUNICODE_STRING Destination, PCWSTR Source)
{
    size_t Bytes = Chars(Source) * sizeof(WCHAR);
    memcpy((char *)Destination->Buffer + Destination->Length, Source, Bytes);
    Destination->Length += (USHORT)Bytes;
    return STATUS_SUCCESS;
}
static BOOLEAN RtlCreateUnicodeString(PUNICODE_STRING String, PCWSTR Source)
{
    size_t Bytes = (Chars(Source) + 1) * sizeof(WCHAR);
    String->Buffer = malloc(Bytes);
    memcpy(String->Buffer, Source, Bytes);
    String->Length = (USHORT)(Bytes - sizeof(WCHAR));
    String->MaximumLength = (USHORT)Bytes;
    return 1;
}
static void RtlFreeUnicodeString(PUNICODE_STRING String)
{
    free(String->Buffer);
    memset(String, 0, sizeof(*String));
}

static PCWSTR StoredName;
static ULONG StoredType, StoredLength;
static unsigned char StoredData[16];

static int SameName(PCWSTR a, PCWSTR b)
{
    while (*a && *a == *b)
        a++, b++;
    return *a == *b;
}
static NTSTATUS Store(RTL_QUERY_REGISTRY_TABLE *Entry, ULONG Type, const void *Data, ULONG Length)
{
    if (Type == REG_SZ)
    {
        PUNICODE_STRING String = Entry->EntryContext;
        if (!Length)
            Length = (ULONG)((Chars(Data) + 1) * sizeof(WCHAR));
        if (!String->Buffer)
        {
            String->Buffer = malloc(Length);
            String->MaximumLength = (USHORT)Length;
        }
        else if (Length > String->MaximumLength)
        {
            return STATUS_BUFFER_TOO_SMALL;
        }
        memcpy(String->Buffer, Data, Length);
        String->Length = (USHORT)(Length - sizeof(WCHAR));
        return STATUS_SUCCESS;
    }
    memcpy(Entry->EntryContext, Data, Length);
    return STATUS_SUCCESS;
}
static NTSTATUS RtlQueryRegistryValues(ULONG RelativeTo, PCWSTR Path, RTL_QUERY_REGISTRY_TABLE *Table, PVOID Context, PVOID Environment)
{
    NTSTATUS Status;

    for (; Table->QueryRoutine || Table->Name; Table++)
    {
        if (!(Table->Flags & RTL_QUERY_REGISTRY_DIRECT))
            continue;
        if (!SameName(Table->Name, StoredName))
            Status = Store(Table, Table->DefaultType & 0xff, Table->DefaultData, Table->DefaultLength);
        else if ((Table->Flags & RTL_QUERY_REGISTRY_TYPECHECK) && (Table->DefaultType >> RTL_QUERY_REGISTRY_TYPECHECK_SHIFT) != StoredType)
            return STATUS_OBJECT_TYPE_MISMATCH;
        else
            Status = Store(Table, StoredType, StoredData, StoredLength);
        if (!NT_SUCCESS(Status))
            return Status;
    }
    return STATUS_SUCCESS;
}
'''

MAIN = r'''
static int Checks, Failures;
static void Check(int Ok, const char *What)
{
    Checks++;
    if (!Ok)
    {
        Failures++;
        printf("FAIL %s\n", What);
    }
}

static int Named(const UNICODE_STRING *String, PCWSTR Expected)
{
    return String->Buffer && String->Length == Chars(Expected) * sizeof(WCHAR) &&
           !memcmp(String->Buffer, Expected, String->Length);
}

static void Read(PCWSTR Name, ULONG Type, const void *Data, ULONG Length, const char *Overran, const char *Lost)
{
    static WCHAR Path[] = { 'S', 0 };
    UNICODE_STRING RegistryPath = { 2, 4, Path };
    /* The driver extension is zeroed before it is read, so the bytes around it are zero */
    struct { unsigned char Before[32]; CLASS_DRIVER_EXTENSION Extension; unsigned char After[32]; } Slot;
    unsigned char Guard[32];
    NTSTATUS Status;

    memset(&Slot, 0, sizeof(Slot));
    memset(Guard, 0, sizeof(Guard));
    StoredName = Name;
    StoredType = Type;
    StoredLength = Length;
    memcpy(StoredData, Data, Length);
    Status = ReadRegistryEntries(&RegistryPath, &Slot.Extension);
    Check(!memcmp(Slot.Before, Guard, sizeof(Guard)) && !memcmp(Slot.After, Guard, sizeof(Guard)) &&
          Slot.Extension.MainClassDeviceObject == NULL, Overran);
    Check(Status == STATUS_SUCCESS && Slot.Extension.ConnectMultiplePorts == 0 && Slot.Extension.DataQueueSize == 0x64 &&
          Named(&Slot.Extension.DeviceBaseName, BASE_NAME), Lost);
}

int main(void)
{
    static const WCHAR One[] = L"1";
    static const ULONG Number = 0x00410041;

    Read(QUEUE_SIZE, REG_SZ, One, sizeof(One),
         "a string data queue size was written outside the driver extension",
         "a string data queue size left the class driver without its defaults");
    Read(DEVICE_BASE_NAME, REG_DWORD, &Number, sizeof(Number),
         "a number device base name was written outside the driver extension",
         "a number device base name left the class driver without its defaults");
    printf("checks: %d failures: %d\n", Checks, Failures);
    return Failures != 0;
}
'''

DRIVERS = {
    'kbdclass': ('L"KeyboardDataQueueSize"', 'L"KeyboardDeviceBaseName"', 'L"KeyboardClass"'),
    'mouclass': ('L"MouseDataQueueSize"', 'L"PointerDeviceBaseName"', 'L"PointerClass"'),
}


def function(source, name):
    match = re.search(r'(?ms)^' + re.escape(name) + r'\([^;{]*?\)\n(?:/\*.*?\*/\n)?\{', source)
    start = match.start()
    while re.fullmatch(r'[A-Za-z_][\w ]*', source[source.rfind('\n', 0, start - 1) + 1:start].strip()):
        start = source.rfind('\n', 0, start - 1) + 1
    return source[start:source.index('\n}', match.end()) + 2] + '\n'


parser = argparse.ArgumentParser()
parser.add_argument('--root', type=Path, required=True)
parser.add_argument('--cc', required=True)
parser.add_argument('--driver', choices=DRIVERS, required=True)
options = parser.parse_args()
driver = options.root / 'drivers/input' / options.driver
read = lambda name: (driver / name).read_text(errors='replace').replace('\r\n', '\n')
extension = re.search(r'(?ms)^typedef struct _CLASS_DRIVER_EXTENSION\n\{.*?\} CLASS_DRIVER_EXTENSION, \*PCLASS_DRIVER_EXTENSION;\n',
                      read(options.driver + '.h')).group(0)
names = '#define QUEUE_SIZE %s\n#define DEVICE_BASE_NAME %s\n#define BASE_NAME %s\n' % DRIVERS[options.driver]
code = PREFIX + names + extension + function(read(options.driver + '.c'), 'ReadRegistryEntries') + MAIN
with tempfile.TemporaryDirectory() as temp:
    path, binary = Path(temp) / 'test.c', Path(temp) / 'test'
    path.write_text(code)
    subprocess.run([options.cc, '-std=gnu11', '-w', '-fshort-wchar', '-Werror=implicit-function-declaration',
                    '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
