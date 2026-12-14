# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that a handle count rolled back after a failed open undoes only what was counted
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
#define _In_opt_
#define _Out_
#define _Inout_
#define IN
#define VOID void
#define NTAPI
#define TRUE 1
#define FALSE 0
#define ASSERT(x) ((void)0)
#define PAGED_CODE() ((void)0)
#define CONTAINING_RECORD(p, t, f) ((t *)((char *)(p) - offsetof(t, f)))
#define FIELD_OFFSET(t, f) offsetof(t, f)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS 0
#define STATUS_ACCESS_DENIED ((NTSTATUS)0xC0000022)
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xC000000D)
#define STATUS_INSUFFICIENT_RESOURCES ((NTSTATUS)0xC000009A)
#define RtlZeroMemory(p, n) memset((p), 0, (n))
#define RtlCopyMemory(d, s, n) memcpy((d), (s), (n))
#define OB_FLAG_CREATE_INFO 0x01
#define OB_FLAG_EXCLUSIVE 0x08
#define OB_FLAG_SINGLE_PROCESS 0x40
#define OBJ_EXCLUSIVE 0x20
#define OBJ_FORCE_ACCESS_CHECK 0x400
#define ACCESS_SYSTEM_SECURITY 0x01000000
#define OBP_HANDLE_DATABASE_STEP 4
#define PagedPool 1
#define TAG_OB_HANDLE 0
#define KernelMode 0
#define UserMode 1
typedef int NTSTATUS, BOOLEAN, LONG, *PLONG;
typedef unsigned int ULONG, *PULONG, ACCESS_MASK, *PACCESS_MASK;
typedef long LONG_PTR;
typedef unsigned long ULONG_PTR;
typedef unsigned char UCHAR, KIRQL;
typedef char KPROCESSOR_MODE;
typedef void *PVOID;
typedef enum { ObCreateHandle, ObOpenHandle, ObDuplicateHandle, ObInheritHandle } OB_OPEN_REASON;
typedef struct _EPROCESS { int Id; } EPROCESS, *PEPROCESS;
typedef struct { PVOID Object; } EX_FAST_REF, *PEX_FAST_REF;
typedef struct { ACCESS_MASK RemainingDesiredAccess, PreviouslyGrantedAccess; } ACCESS_STATE, *PACCESS_STATE;
typedef struct _OBJECT_HANDLE_COUNT_ENTRY { PEPROCESS Process; ULONG HandleCount; } OBJECT_HANDLE_COUNT_ENTRY, *POBJECT_HANDLE_COUNT_ENTRY;
typedef struct { ULONG CountEntries; OBJECT_HANDLE_COUNT_ENTRY HandleCountEntries[1]; } OBJECT_HANDLE_COUNT_DATABASE, *POBJECT_HANDLE_COUNT_DATABASE;
typedef struct { union { POBJECT_HANDLE_COUNT_DATABASE HandleCountDatabase; OBJECT_HANDLE_COUNT_ENTRY SingleEntry; }; } OBJECT_HEADER_HANDLE_INFO, *POBJECT_HEADER_HANDLE_INFO;
typedef struct { PEPROCESS ExclusiveProcess; } OBJECT_HEADER_PROCESS_INFO, *POBJECT_HEADER_PROCESS_INFO;
typedef struct { LONG_PTR PointerCount, HandleCount; UCHAR Flags; PVOID SecurityDescriptor; long long Body; } OBJECT_HEADER, *POBJECT_HEADER;
typedef NTSTATUS (*OB_OPEN_METHOD)(OB_OPEN_REASON, KPROCESSOR_MODE, PEPROCESS, PVOID, PACCESS_MASK, ULONG);
typedef struct { BOOLEAN MaintainHandleCount; ACCESS_MASK ValidAccessMask; OB_OPEN_METHOD OpenProcedure; PVOID SecurityProcedure; } OBJECT_TYPE_INITIALIZER;
typedef struct { ULONG TotalNumberOfHandles, HighWaterNumberOfHandles; OBJECT_TYPE_INITIALIZER TypeInfo; } OBJECT_TYPE, *POBJECT_TYPE;

static OBJECT_HEADER_HANDLE_INFO TestHandleInfo;
static OBJECT_HEADER_PROCESS_INFO TestProcessInfo;
static OBJECT_TYPE Type;
static EPROCESS Mine = { 1 }, Other = { 2 };
static int FailAllocation, Frees;
static PVOID SeDefaultObjectMethod;
#define OBJECT_TO_OBJECT_HEADER(o) CONTAINING_RECORD(o, OBJECT_HEADER, Body)
#define OBJECT_HEADER_TO_HANDLE_INFO(h) (&TestHandleInfo)
#define OBJECT_HEADER_TO_PROCESS_INFO(h) (&TestProcessInfo)
static POBJECT_TYPE ObpGetObjectTypeFromHeader(POBJECT_HEADER Header) { return &Type; }
static PEPROCESS PsGetCurrentProcess(void) { return &Mine; }
static void ObpAcquireObjectLock(POBJECT_HEADER Header) { }
static void ObpReleaseObjectLock(POBJECT_HEADER Header) { }
static LONG_PTR InterlockedIncrementSizeT(LONG_PTR *Value) { return ++*Value; }
static LONG_PTR InterlockedDecrementSizeT(LONG_PTR *Value) { return --*Value; }
static LONG InterlockedDecrement(PLONG Value) { return --*Value; }
static void ObpIncrementTypeCount(ULONG *Total, ULONG *HighWater) { if (++*Total > *HighWater) *HighWater = *Total; }
static PVOID ExAllocatePoolWithTag(int Type, size_t Size, ULONG Tag) { return FailAllocation ? NULL : calloc(1, Size); }
static void ExFreePoolWithTag(PVOID Block, ULONG Tag) { Frees++; free(Block); }
static NTSTATUS ObpValidateAccessMask(POBJECT_TYPE T, PACCESS_STATE A, BOOLEAN C, BOOLEAN O, KPROCESSOR_MODE M) { return STATUS_SUCCESS; }
static BOOLEAN ObCheckObjectAccess(PVOID O, PACCESS_STATE A, BOOLEAN L, KPROCESSOR_MODE M, NTSTATUS *S) { return TRUE; }
static PVOID ExGetObjectFastReference(EX_FAST_REF Ref) { return Ref.Object; }
static NTSTATUS ObpChargeQuotaForObject(POBJECT_HEADER H, POBJECT_TYPE T, BOOLEAN *N) { *N = TRUE; return STATUS_SUCCESS; }
static void ObpCalloutStart(KIRQL *Irql) { }
static void ObpCalloutEnd(KIRQL Irql, const char *Name, POBJECT_TYPE T, PVOID O) { }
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

static OBJECT_HEADER Header;

static NTSTATUS OtherClosesThenRefuse(OB_OPEN_REASON Reason, KPROCESSOR_MODE Mode, PEPROCESS Process, PVOID Object, PACCESS_MASK Granted, ULONG Count)
{
    InterlockedDecrementSizeT(&Header.HandleCount);
    ObpDecrementHandleDataBase(&Header, &Other);
    Type.TotalNumberOfHandles--;
    return STATUS_ACCESS_DENIED;
}

int main(void)
{
    POBJECT_HANDLE_COUNT_DATABASE Database;
    NTSTATUS Status;

    Type.TypeInfo.MaintainHandleCount = TRUE;
    Header.Flags = OB_FLAG_SINGLE_PROCESS;
    Header.HandleCount = 1;
    TestHandleInfo.SingleEntry.Process = &Other;
    TestHandleInfo.SingleEntry.HandleCount = 1;
    Type.TotalNumberOfHandles = 1;
    FailAllocation = 1;
    Status = ObpIncrementHandleCount(&Header.Body, NULL, KernelMode, 0, &Mine, ObOpenHandle, FALSE);
    FailAllocation = 0;
    Check(Status == STATUS_INSUFFICIENT_RESOURCES && (Header.Flags & OB_FLAG_SINGLE_PROCESS) &&
          TestHandleInfo.SingleEntry.Process == &Other && TestHandleInfo.SingleEntry.HandleCount == 1,
          "a failed second-process database took a handle away from the process that holds the object");
    Check(Header.HandleCount == 1, "the object's handle count was not given back");
    Check(Type.TotalNumberOfHandles == 1, "the type's handle total was not given back");

    Database = calloc(1, FIELD_OFFSET(OBJECT_HANDLE_COUNT_DATABASE, HandleCountEntries) + 4 * sizeof(OBJECT_HANDLE_COUNT_ENTRY));
    Database->CountEntries = 4;
    Database->HandleCountEntries[0].Process = &Other;
    Database->HandleCountEntries[0].HandleCount = 1;
    TestHandleInfo.HandleCountDatabase = Database;
    Header.Flags = 0;
    Header.HandleCount = 1;
    Type.TotalNumberOfHandles = 1;
    Type.TypeInfo.OpenProcedure = OtherClosesThenRefuse;
    Frees = 0;
    Status = ObpIncrementHandleCount(&Header.Body, NULL, KernelMode, 0, &Mine, ObOpenHandle, FALSE);
    Check(Status == STATUS_ACCESS_DENIED && Header.HandleCount == 0 && Frees == 1 && (Header.Flags & OB_FLAG_SINGLE_PROCESS),
          "rolling back the last handle kept the per-process database");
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
source = (options.root / 'ntos/ob/obhandles.c').read_text(errors='replace').replace('\r\n', '\n')
code = PREFIX + ''.join(function(source, name) for name in (
    'ObpIncrementHandleDataBase', 'ObpDecrementHandleDataBase', 'ObpFreeHandleDataBase',
    'ObpRollbackHandleCount', 'ObpIncrementHandleCount')) + MAIN
with tempfile.TemporaryDirectory() as temp:
    path, binary = Path(temp) / 'test.c', Path(temp) / 'test'
    path.write_text(code)
    subprocess.run([options.cc, '-std=gnu11', '-w', '-Werror=implicit-function-declaration',
                    '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
