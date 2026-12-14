# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that kernel registry reads refuse a value of another type
# COPYRIGHT:   Copyright 2026 LiberNT
#
# The stand-in RtlQueryRegistryValues follows the rules that the Microsoft Learn page
# "RtlQueryRegistryValues function (wdm.h)" gives for RTL_QUERY_REGISTRY_DIRECT and
# RTL_QUERY_REGISTRY_TYPECHECK. With TYPECHECK, the type in the high byte of DefaultType must match the
# stored type or the call fails with STATUS_OBJECT_TYPE_MISMATCH. Without it, a string value is stored in
# the UNICODE_STRING that EntryContext points at, a non-string value of at most sizeof(ULONG) bytes is
# stored at EntryContext, and a longer one goes to a buffer whose size is the signed LONG at EntryContext
# (positive: length, type and data are written there). The test is built with AddressSanitizer, whose
# red zones are the guard bytes around each destination.
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

PREFIX = r'''
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>
#define _In_
#define _Out_
#define _Out_writes_(n)
#define VOID void
#define NTAPI
#define TRUE 1
#define FALSE 0
#define PAGED_CODE() ((void)0)
#define DPRINT1(...) ((void)0)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS 0
#define STATUS_BUFFER_TOO_SMALL ((NTSTATUS)0xC0000023)
#define STATUS_OBJECT_TYPE_MISMATCH ((NTSTATUS)0xC0000024)
#define RTL_QUERY_REGISTRY_DIRECT 0x00000020
#define RTL_QUERY_REGISTRY_TYPECHECK 0x00000100
#define RTL_QUERY_REGISTRY_TYPECHECK_SHIFT 24
#define RTL_REGISTRY_ABSOLUTE 0
#define RTL_REGISTRY_CONTROL 2
#define REG_NONE 0
#define REG_SZ 1
#define REG_EXPAND_SZ 2
#define REG_BINARY 3
#define REG_DWORD 4
#define REG_MULTI_SZ 7
#define MAXUCHAR 0xff
#define DUMP_TYPE_INVALID 0xffffffffU
#define DUMP_TYPE_FULL 1
#define DUMP_TYPE_BITMAP_FULL 5
#define DUMP_TYPE_BITMAP_KERNEL 6
#define RtlZeroMemory(p, n) memset((p), 0, (n))
#define RtlCopyMemory(d, s, n) memcpy((d), (s), (n))
typedef int NTSTATUS, LONG;
typedef unsigned int ULONG, *PULONG;
typedef unsigned char UCHAR, BOOLEAN, *PBOOLEAN;
typedef char CHAR, *PCHAR;
typedef unsigned short USHORT, WCHAR;
typedef const WCHAR *PCWSTR;
typedef void *PVOID;
typedef struct { USHORT Length, MaximumLength; WCHAR *Buffer; } UNICODE_STRING, *PUNICODE_STRING;
typedef struct { USHORT Length, MaximumLength; CHAR *Buffer; } ANSI_STRING;
typedef struct { PVOID QueryRoutine; ULONG Flags; PCWSTR Name; PVOID EntryContext; ULONG DefaultType; PVOID DefaultData; ULONG DefaultLength; } RTL_QUERY_REGISTRY_TABLE, *PRTL_QUERY_REGISTRY_TABLE;
typedef struct { LONG Bias; WCHAR StandardName[32]; char StandardDate[16]; LONG StandardBias; WCHAR DaylightName[32]; char DaylightDate[16]; LONG DaylightBias; } RTL_TIME_ZONE_INFORMATION;
typedef struct { LONG Bias; WCHAR StandardName[32]; char StandardDate[16]; LONG StandardBias; WCHAR DaylightName[32]; char DaylightDate[16]; LONG DaylightBias;
                 WCHAR TimeZoneKeyName[128]; BOOLEAN DynamicDaylightTimeDisabled; } RTL_DYNAMIC_TIME_ZONE_INFORMATION, *PRTL_DYNAMIC_TIME_ZONE_INFORMATION;

static RTL_TIME_ZONE_INFORMATION ExpTimeZoneInfo;
static ULONG IopAutoReboot;

static void RtlInitEmptyUnicodeString(PUNICODE_STRING String, WCHAR *Buffer, USHORT Size)
{
    String->Buffer = Buffer;
    String->Length = 0;
    String->MaximumLength = Size;
}
static NTSTATUS RtlUnicodeStringToAnsiString(ANSI_STRING *Ansi, const UNICODE_STRING *Unicode, BOOLEAN Allocate)
{
    USHORT i;
    for (i = 0; i < Unicode->Length / 2 && i + 1 < Ansi->MaximumLength; i++)
        Ansi->Buffer[i] = (CHAR)Unicode->Buffer[i];
    Ansi->Length = i;
    return STATUS_SUCCESS;
}

static const WCHAR *StoredName;
static ULONG StoredType, StoredLength;
static unsigned char StoredData[64];

static int SameName(PCWSTR a, PCWSTR b)
{
    while (*a && *a == *b)
        a++, b++;
    return *a == *b;
}
static NTSTATUS Store(PRTL_QUERY_REGISTRY_TABLE Entry, ULONG Type, const void *Data, ULONG Length)
{
    if (Type == REG_SZ || Type == REG_EXPAND_SZ || Type == REG_MULTI_SZ)
    {
        PUNICODE_STRING String = Entry->EntryContext;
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
    if (Length <= sizeof(ULONG))
    {
        memcpy(Entry->EntryContext, Data, Length);
        return STATUS_SUCCESS;
    }
    LONG Size;
    memcpy(&Size, Entry->EntryContext, sizeof(Size));
    if (Size < 0)
    {
        if ((ULONG)-Size < Length)
            return STATUS_BUFFER_TOO_SMALL;
        memcpy(Entry->EntryContext, Data, Length);
        return STATUS_SUCCESS;
    }
    if ((ULONG)Size < Length + 2 * sizeof(ULONG))
        return STATUS_BUFFER_TOO_SMALL;
    ((PULONG)Entry->EntryContext)[0] = Length;
    ((PULONG)Entry->EntryContext)[1] = Type;
    memcpy((PULONG)Entry->EntryContext + 2, Data, Length);
    return STATUS_SUCCESS;
}
static NTSTATUS RtlQueryRegistryValues(ULONG RelativeTo, PCWSTR Path, PRTL_QUERY_REGISTRY_TABLE Table, PVOID Context, PVOID Environment)
{
    NTSTATUS Status;

    for (; Table->QueryRoutine || Table->Name; Table++)
    {
        if (!(Table->Flags & RTL_QUERY_REGISTRY_DIRECT))
            continue;
        if (!SameName(Table->Name, StoredName))
        {
            if ((Table->DefaultType & 0xff) != REG_NONE)
            {
                Status = Store(Table, Table->DefaultType & 0xff, Table->DefaultData, Table->DefaultLength);
                if (!NT_SUCCESS(Status))
                    return Status;
            }
            continue;
        }
        if ((Table->Flags & RTL_QUERY_REGISTRY_TYPECHECK) && (Table->DefaultType >> RTL_QUERY_REGISTRY_TYPECHECK_SHIFT) != StoredType)
            return STATUS_OBJECT_TYPE_MISMATCH;
        Status = Store(Table, StoredType, StoredData, StoredLength);
        if (!NT_SUCCESS(Status))
            return Status;
    }
    return STATUS_SUCCESS;
}
static void StoreString(const WCHAR *Name)
{
    StoredName = Name;
    StoredType = REG_SZ;
    StoredLength = 4 * sizeof(WCHAR);
    memcpy(StoredData, L"1\0\0\0", StoredLength);
}
static void StoreBinary(const WCHAR *Name)
{
    StoredName = Name;
    StoredType = REG_BINARY;
    StoredLength = sizeof(StoredData);
    memset(StoredData, 0x41, StoredLength);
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

static void Run(int (*Read)(void), const char *What)
{
    char Overran[256], Kept[256];
    pid_t Pid = fork();
    int Status;

    if (!Pid)
        _exit(Read() ? 0 : 3);
    waitpid(Pid, &Status, 0);
    snprintf(Overran, sizeof(Overran), "%s overran the variable it was read into", What);
    snprintf(Kept, sizeof(Kept), "the variable %s was read into lost its default", What);
    Check(WIFEXITED(Status) && WEXITSTATUS(Status) != 99, Overran);
    Check(WIFEXITED(Status) && WEXITSTATUS(Status) == 0, Kept);
}
'''

CASES = {
    'auto_reboot': (r'''
static int Read(void) { StoreString(L"AutoReboot"); IopReadCrashControl(); return IopAutoReboot == 0; }
int main(void) { Run(Read, "a string AutoReboot"); printf("checks: %d failures: %d\n", Checks, Failures); return Failures != 0; }
''', 'ntos/io/iomgr/iodump.c', 'IopReadCrashControl'),
    'dump_policy': (r'''
static int Read(void)
{
    ULONG Type = 0;
    BOOLEAN User = 1;
    StoreString(L"CrashDumpEnabled");
    KdpQueryCrashControlPolicy(&Type, &User);
    return Type == DUMP_TYPE_BITMAP_KERNEL && !User;
}
int main(void) { Run(Read, "a string CrashDumpEnabled"); printf("checks: %d failures: %d\n", Checks, Failures); return Failures != 0; }
''', 'ntos/kd64/kddump.c', 'KdpQueryCrashControlPolicy'),
    'dump_partition': (r'''
static int Read(void) { StoreString(L"DedicatedDumpPartitionType"); return ReadPartitionType() == KDP_RAW_DUMP_DEFAULT_MBR_TYPE; }
int main(void) { Run(Read, "a string DedicatedDumpPartitionType"); printf("checks: %d failures: %d\n", Checks, Failures); return Failures != 0; }
''', 'ntos/kd64/kddump.c', 'partition'),
    'brand_string': (r'''
static int Read(void)
{
    CHAR Brand[EXP_BRAND_STRING_LENGTH];
    StoreBinary(L"ProcessorNameString");
    memset(Brand, 0x55, sizeof(Brand));
    ExpQueryProcessorBrandString(Brand);
    return Brand[0] == 0;
}
int main(void) { Run(Read, "a binary ProcessorNameString"); printf("checks: %d failures: %d\n", Checks, Failures); return Failures != 0; }
''', 'ntos/ex/exsysinfo.c', 'ExpQueryProcessorBrandString'),
    'time_zone': (r'''
static int ReadKey(void)
{
    RTL_DYNAMIC_TIME_ZONE_INFORMATION Dynamic;
    StoreBinary(L"TimeZoneKeyName");
    ExpQueryDynamicTimeZone(&Dynamic);
    return Dynamic.TimeZoneKeyName[0] == 0 && !Dynamic.DynamicDaylightTimeDisabled;
}
static int ReadDisabled(void)
{
    RTL_DYNAMIC_TIME_ZONE_INFORMATION Dynamic;
    StoreString(L"DynamicDaylightTimeDisabled");
    ExpQueryDynamicTimeZone(&Dynamic);
    return Dynamic.TimeZoneKeyName[0] == 0 && !Dynamic.DynamicDaylightTimeDisabled;
}
int main(void)
{
    Run(ReadKey, "a binary TimeZoneKeyName");
    Run(ReadDisabled, "a string DynamicDaylightTimeDisabled");
    printf("checks: %d failures: %d\n", Checks, Failures);
    return Failures != 0;
}
''', 'ntos/ex/exsysinfo.c', 'ExpQueryDynamicTimeZone'),
}


def function(source, name):
    match = re.search(r'(?ms)^(?:static VOID )?' + re.escape(name) + r'\([^;{]*?\)\n(?:/\*.*?\*/\n)?\{', source)
    start = match.start()
    while re.fullmatch(r'[A-Za-z_][\w ]*', source[source.rfind('\n', 0, start - 1) + 1:start].strip()):
        start = source.rfind('\n', 0, start - 1) + 1
    return source[start:source.index('\n}', match.end()) + 2] + '\n'


def partition(source):
    body = source[source.index('KdpInitializeDedicatedCrashDump('):]
    body = body[:body.index('\n}\n')]
    declarations = '\n'.join('    ' + d + ';' for d in re.findall(r'(?m)^    ((?:RTL_QUERY_REGISTRY_TABLE QueryTable\[\d+\])|(?:ULONG (?:Default)?PartitionType = \w+));$', body))
    start = body.index('    RtlZeroMemory(QueryTable, sizeof(QueryTable));\n    QueryTable[0].Flags')
    end = body.index('RtlQueryRegistryValues(', start)
    end = body.index(';\n', end) + 2
    return 'static ULONG ReadPartitionType(void)\n{\n' + declarations + '\n' + body[start:end] + '    return PartitionType;\n}\n'


parser = argparse.ArgumentParser()
parser.add_argument('--root', type=Path, required=True)
parser.add_argument('--cc', required=True)
parser.add_argument('--case', choices=CASES, required=True)
options = parser.parse_args()
main, path, name = CASES[options.case]
source = (options.root / path).read_text(errors='replace').replace('\r\n', '\n')
defines = ''.join(m + '\n' for m in re.findall(r'(?m)^#define (?:KDP_DUMP_\w+|KDP_RAW_DUMP_DEFAULT_MBR_TYPE|EXP_BRAND_STRING_LENGTH) .*$', source))
code = PREFIX + defines + (partition(source) if name == 'partition' else function(source, name)) + MAIN + main
with tempfile.TemporaryDirectory() as temp:
    test, binary = Path(temp) / 'test.c', Path(temp) / 'test'
    test.write_text(code)
    subprocess.run([options.cc, '-std=gnu11', '-w', '-fshort-wchar', '-fsanitize=address', '-fno-omit-frame-pointer',
                    '-Werror=implicit-function-declaration', '-o', str(binary), str(test)], check=True)
    environment = dict(os.environ, ASAN_OPTIONS='exitcode=99:abort_on_error=0:detect_leaks=0')
    raise SystemExit(1 if subprocess.run([str(binary)], env=environment, stderr=subprocess.DEVNULL).returncode else 0)
