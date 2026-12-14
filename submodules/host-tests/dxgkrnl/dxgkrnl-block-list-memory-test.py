# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that a block list that could not be read is not reported as read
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
#define _Inout_
#define PAGED_CODE() ((void)0)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS 0
#define STATUS_INSUFFICIENT_RESOURCES ((NTSTATUS)0xC000009A)
#define FIELD_OFFSET(t, f) offsetof(t, f)
#define OBJ_CASE_INSENSITIVE 0x40
#define OBJ_KERNEL_HANDLE 0x200
#define KEY_READ 0x20019
#define REG_MULTI_SZ 7
#define UNICODE_NULL 0
#define PagedPool 1
#define TAG_DXGK_ADAPTER 0
#define KeyFullInformation 2
#define KeyValueBasicInformation 0
#define DXGKP_BLOCKLIST_MAX_MATCHES 20
#define InitializeObjectAttributes(a, n, f, r, s) ((a)->ObjectName = (n))
typedef int NTSTATUS;
typedef unsigned char BOOLEAN;
typedef unsigned short USHORT, WCHAR, *PWCHAR;
typedef const WCHAR *PCWSTR;
typedef unsigned int ULONG;
typedef void *PVOID, *HANDLE;
typedef struct { USHORT Length, MaximumLength; PWCHAR Buffer; } UNICODE_STRING, *PUNICODE_STRING;
typedef struct { PUNICODE_STRING ObjectName; } OBJECT_ATTRIBUTES;
typedef struct { ULONG SubKeys, MaxNameLen, MaxClassLen, Values, MaxValueNameLen, MaxValueDataLen; } KEY_FULL_INFORMATION;
typedef struct { ULONG TitleIndex, Type, NameLength; WCHAR Name[1]; } KEY_VALUE_BASIC_INFORMATION, *PKEY_VALUE_BASIC_INFORMATION;
typedef struct { int Unused; } DXGKP_BLOCKLIST_TARGET;
typedef struct { ULONG Count; UNICODE_STRING Strings[DXGKP_BLOCKLIST_MAX_MATCHES]; } DXGKP_BLOCKLIST_MATCHES;

static int OpenKeys, FailAllocation;
static void RtlInitUnicodeString(PUNICODE_STRING s, PCWSTR t) { s->Buffer = (PWCHAR)t; s->Length = s->MaximumLength = 0; }
static NTSTATUS ZwOpenKey(HANDLE *Key, ULONG Access, OBJECT_ATTRIBUTES *Attributes) { OpenKeys++; *Key = (HANDLE)1; return STATUS_SUCCESS; }
static NTSTATUS ZwClose(HANDLE Key) { OpenKeys--; return STATUS_SUCCESS; }
static NTSTATUS ZwQueryKey(HANDLE Key, int Class, PVOID Buffer, ULONG Length, ULONG *Returned)
{
    KEY_FULL_INFORMATION *Info = Buffer;
    memset(Info, 0, sizeof(*Info));
    Info->Values = 1;
    Info->MaxValueNameLen = 8;
    return STATUS_SUCCESS;
}
static NTSTATUS ZwEnumerateValueKey(HANDLE Key, ULONG Index, int Class, PVOID Buffer, ULONG Length, ULONG *Returned)
{
    PKEY_VALUE_BASIC_INFORMATION Info = Buffer;
    Info->Type = REG_MULTI_SZ;
    Info->NameLength = 4 * sizeof(WCHAR);
    Info->Name[0] = 'R'; Info->Name[1] = 'u'; Info->Name[2] = 'l'; Info->Name[3] = 'e';
    return STATUS_SUCCESS;
}
static NTSTATUS DxgkpBlockListMatchCondition(PCWSTR Name, const DXGKP_BLOCKLIST_TARGET *Target, BOOLEAN *Match) { *Match = 1; return STATUS_SUCCESS; }
static NTSTATUS DxgkpBlockListReadValue(HANDLE Key, PUNICODE_STRING Name, PUNICODE_STRING Value) { Value->Length = 2; return STATUS_SUCCESS; }
static PVOID ExAllocatePoolZero(int Type, size_t Size, ULONG Tag) { return FailAllocation ? NULL : calloc(1, Size); }
static void ExFreePoolWithTag(PVOID Block, ULONG Tag) { free(Block); }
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
    static const WCHAR Path[] = { 'K', 0 };
    DXGKP_BLOCKLIST_TARGET Target = { 0 };
    DXGKP_BLOCKLIST_MATCHES Matches = { 0 };
    NTSTATUS Status;

    Status = DxgkpBlockListFindStrings(Path, &Target, &Matches);
    Check(Status == STATUS_SUCCESS && Matches.Count == 1 && OpenKeys == 0, "a matching block list rule was not read");

    memset(&Matches, 0, sizeof(Matches));
    FailAllocation = 1;
    Status = DxgkpBlockListFindStrings(Path, &Target, &Matches);
    Check(Status == STATUS_INSUFFICIENT_RESOURCES && Matches.Count == 0 && OpenKeys == 0,
          "a block list that could not be read for lack of memory was reported as read and empty");
    printf("checks: %d failures: %d\n", Checks, Failures);
    return Failures != 0;
}
'''

parser = argparse.ArgumentParser()
parser.add_argument('--root', type=Path, required=True)
parser.add_argument('--cc', required=True)
options = parser.parse_args()
source = (options.root / 'drivers/directx/dxgkrnl/blocklist.c').read_text(errors='replace').replace('\r\n', '\n')
match = re.search(r'(?m)^static NTSTATUS\nDxgkpBlockListFindStrings\(', source)
code = PREFIX + source[match.start():source.index('\n}', match.end()) + 2] + '\n' + MAIN
with tempfile.TemporaryDirectory() as temp:
    path, binary = Path(temp) / 'test.c', Path(temp) / 'test'
    path.write_text(code)
    subprocess.run([options.cc, '-std=gnu11', '-w', '-Werror=implicit-function-declaration',
                    '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
