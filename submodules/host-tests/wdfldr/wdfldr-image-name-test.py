# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that the framework loader reads a service's image name and closes its key on every path
# COPYRIGHT:   Copyright 2026 LiberNT
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

PREFIX = r'''
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define _In_
#define _Out_
#define VOID void
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS 0
#define STATUS_BUFFER_TOO_SMALL ((NTSTATUS)0xC0000023)
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xC000000D)
#define STATUS_OBJECT_NAME_NOT_FOUND ((NTSTATUS)0xC0000034)
#define STATUS_OBJECT_TYPE_MISMATCH ((NTSTATUS)0xC0000024)
#define STATUS_INSUFFICIENT_RESOURCES ((NTSTATUS)0xC000009A)
#define STATUS_INTEGER_OVERFLOW ((NTSTATUS)0xC0000095)
#define RTL_CONSTANT_STRING(s) { sizeof(s) - sizeof((s)[0]), sizeof(s), (WCHAR *)(s) }
#define OBJ_KERNEL_HANDLE 0x200
#define OBJ_CASE_INSENSITIVE 0x40
#define KEY_READ 0x20019
#define REG_SZ 1
#define REG_EXPAND_SZ 2
#define REG_DWORD 4
#define PagedPool 1
#define WDFLDR_TAG 0
#define KeyValuePartialInformation 2
#define __DBGPRINT(x) ((void)0)
#define RtlZeroMemory(p, n) memset((p), 0, (n))
#define InitializeObjectAttributes(a, n, f, r, s) ((a)->ObjectName = (n))
typedef int NTSTATUS;
typedef unsigned int ULONG;
typedef unsigned short USHORT, WCHAR, *PWCH, *PWCHAR;
typedef unsigned char UCHAR;
typedef void *PVOID, *HANDLE;
typedef struct { USHORT Length, MaximumLength; WCHAR *Buffer; } UNICODE_STRING, *PUNICODE_STRING;
typedef const UNICODE_STRING *PCUNICODE_STRING;
typedef struct { PUNICODE_STRING ObjectName; } OBJECT_ATTRIBUTES;
typedef struct { ULONG TitleIndex, Type, DataLength; UCHAR Data[1]; } KEY_VALUE_PARTIAL_INFORMATION, *PKEY_VALUE_PARTIAL_INFORMATION;

static int OpenKeys;
static ULONG ValueType;
static const void *ValueData;
static ULONG ValueLength;

static NTSTATUS ZwOpenKey(HANDLE *Key, ULONG Access, OBJECT_ATTRIBUTES *Attributes) { OpenKeys++; *Key = (HANDLE)0x1234; return STATUS_SUCCESS; }
static NTSTATUS ZwClose(HANDLE Key) { OpenKeys--; return STATUS_SUCCESS; }
static NTSTATUS ZwQueryValueKey(HANDLE Key, PUNICODE_STRING Name, int Class, PVOID Buffer, ULONG Length, ULONG *Result)
{
    ULONG Needed = offsetof(KEY_VALUE_PARTIAL_INFORMATION, Data) + ValueLength;
    PKEY_VALUE_PARTIAL_INFORMATION Info = Buffer;

    if (!ValueData)
        return STATUS_OBJECT_NAME_NOT_FOUND;
    *Result = Needed;
    if (Length < Needed)
        return STATUS_BUFFER_TOO_SMALL;
    Info->Type = ValueType;
    Info->DataLength = ValueLength;
    memcpy(Info->Data, ValueData, ValueLength);
    return STATUS_SUCCESS;
}
static NTSTATUS RtlULongAdd(ULONG a, ULONG b, ULONG *r) { *r = a + b; return *r < a ? STATUS_INTEGER_OVERFLOW : STATUS_SUCCESS; }
static NTSTATUS RtlUShortAdd(USHORT a, USHORT b, USHORT *r) { ULONG s = (ULONG)a + b; if (s > 0xffff) return STATUS_INTEGER_OVERFLOW; *r = (USHORT)s; return STATUS_SUCCESS; }
static PVOID ExAllocatePoolWithTag(int Type, size_t Size, ULONG Tag) { return malloc(Size); }
static void ExFreePoolWithTag(PVOID P, ULONG Tag) { free(P); }
static void RtlCopyUnicodeString(PUNICODE_STRING Destination, PCUNICODE_STRING Source)
{
    USHORT n = Source->Length < Destination->MaximumLength ? Source->Length : Destination->MaximumLength;
    memcpy(Destination->Buffer, Source->Buffer, n);
    Destination->Length = n;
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

int main(void)
{
    static const WCHAR Path[] = L"\\SystemRoot\\system32\\drivers\\Wdf01000.sys";
    static const WCHAR Expected[] = L"Wdf01000.sys";
    static const ULONG Number = 0x00410042;
    UNICODE_STRING Service = RTL_CONSTANT_STRING(L"\\Registry\\Machine\\System\\CurrentControlSet\\Services\\Wdf01000");
    UNICODE_STRING Name = { 0 };
    NTSTATUS Status;

    ValueType = REG_EXPAND_SZ;
    ValueData = Path;
    ValueLength = sizeof(Path);
    Status = GetImageName(&Service, &Name);
    Check(Status == STATUS_SUCCESS && Name.Length == sizeof(Expected) - sizeof(WCHAR) &&
          !memcmp(Name.Buffer, Expected, Name.Length) && OpenKeys == 0,
          "the image name of a service was not read, or its key was left open");

    ValueData = NULL;
    Status = GetImageName(&Service, &Name);
    Check(!NT_SUCCESS(Status) && OpenKeys == 0, "the service key stayed open when it had no ImagePath");

    OpenKeys = 0;
    ValueType = REG_DWORD;
    ValueData = &Number;
    ValueLength = sizeof(Number);
    Status = GetImageName(&Service, &Name);
    Check(Status == STATUS_OBJECT_TYPE_MISMATCH && OpenKeys == 0, "an ImagePath that is not a string was taken as a name");
    printf("checks: %d failures: %d\n", Checks, Failures);
    return Failures != 0;
}
'''


def function(source, name):
    match = re.search(r'(?ms)^' + re.escape(name) + r'\([^;{]*?\)\n(?:/\*.*?\*/\n)?\{', source)
    start = match.start()
    while re.fullmatch(r'[A-Za-z_][\w ]*', source[source.rfind('\n', 0, start - 1) + 1:start].strip()):
        start = source.rfind('\n', 0, start - 1) + 1
    return source[start:source.index('\n}', match.end()) + 2] + '\n'


parser = argparse.ArgumentParser()
parser.add_argument('--root', type=Path, required=True)
parser.add_argument('--cc', required=True)
options = parser.parse_args()
loader = options.root / 'sdk/lib/drivers/wdf/wdfldr'
read = lambda name: (loader / name).read_text(errors='replace').replace('\r\n', '\n')
common = read('common.c')
code = PREFIX + function(read('registry.c'), 'FxLdrQueryData') + function(common, 'GetNameFromPath') + \
    function(common, 'GetImageName') + MAIN
with tempfile.TemporaryDirectory() as temp:
    path, binary = Path(temp) / 'test.c', Path(temp) / 'test'
    path.write_text(code)
    subprocess.run([options.cc, '-std=gnu11', '-w', '-fshort-wchar', '-Werror=implicit-function-declaration',
                    '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
