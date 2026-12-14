# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that kernel streaming gives back exactly the blocks it allocates on its failure and repeat paths
# COPYRIGHT:   Copyright 2026 LiberNT
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

PREFIX = r'''
#include <setjmp.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define IN
#define OUT
#define NTAPI
#define KSDDKAPI
#define VOID void
#define TRUE 1
#define FALSE 0
#define ASSERT(x) ((void)0)
#define CONTAINING_RECORD(p, t, f) ((t *)((char *)(p) - offsetof(t, f)))
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS 0
#define STATUS_INSUFFICIENT_RESOURCES ((NTSTATUS)0xC000009A)
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xC000000D)
#define STATUS_INVALID_DEVICE_STATE ((NTSTATUS)0xC0000184)
#define STATUS_ACCESS_VIOLATION ((NTSTATUS)0xC0000005)
#define NonPagedPool 0
#define RtlMoveMemory(d, s, n) CopyMemory((d), (s), (n))
typedef int NTSTATUS, BOOLEAN;
typedef unsigned int ULONG;
typedef unsigned char UCHAR, *PUCHAR, KIRQL;
typedef unsigned short WCHAR, *LPWSTR;
typedef size_t SIZE_T;
typedef void *PVOID, *PHANDLE;
typedef struct _LIST_ENTRY { struct _LIST_ENTRY *Flink, *Blink; } LIST_ENTRY, *PLIST_ENTRY;
typedef struct { unsigned char b[16]; } GUID;
typedef struct { unsigned short Length, MaximumLength; WCHAR *Buffer; } UNICODE_STRING;
typedef int KSPIN_LOCK;

#define MAX_BLOCKS 16
static void *Blocks[MAX_BLOCKS];
static int Live, BadFree;
static PVOID AllocateItem(int Pool, size_t Size)
{
    int i;
    for (i = 0; i < MAX_BLOCKS; i++)
    {
        if (!Blocks[i])
        {
            Blocks[i] = calloc(1, Size ? Size : 1);
            Live++;
            return Blocks[i];
        }
    }
    return NULL;
}
static void FreeItem(PVOID Item)
{
    int i;
    for (i = 0; i < MAX_BLOCKS; i++)
    {
        if (Blocks[i] == Item)
        {
            free(Item);
            Blocks[i] = NULL;
            Live--;
            return;
        }
    }
    BadFree++;
}
static void InitializeListHead(PLIST_ENTRY Head) { Head->Flink = Head->Blink = Head; }
static BOOLEAN IsListEmpty(PLIST_ENTRY Head) { return Head->Flink == Head; }
static void InsertTailList(PLIST_ENTRY Head, PLIST_ENTRY Entry)
{
    Entry->Flink = Head;
    Entry->Blink = Head->Blink;
    Head->Blink->Flink = Entry;
    Head->Blink = Entry;
}
'''

EXTRA_DATA = r'''
#define _SEH2_TRY if (!setjmp(Fault)) {
#define _SEH2_EXCEPT(x) } else {
#define _SEH2_END }
#define _SEH2_GetExceptionCode() STATUS_ACCESS_VIOLATION
#define EXCEPTION_EXECUTE_HANDLER 1
typedef struct { ULONG Size, TypeSpecificFlags; unsigned char Rest[56]; } KSSTREAM_HEADER, *PKSSTREAM_HEADER;
typedef struct { struct { struct { ULONG InputBufferLength; PVOID Type3InputBuffer; } DeviceIoControl; } Parameters; } IO_STACK_LOCATION, *PIO_STACK_LOCATION;
typedef struct { PIO_STACK_LOCATION Stack; } IRP, *PIRP;
static jmp_buf Fault;
static const void *Unreadable;
static PIO_STACK_LOCATION IoGetCurrentIrpStackLocation(PIRP Irp) { return Irp->Stack; }
static void CopyMemory(void *Destination, const void *Source, size_t Length)
{
    if (Source == Unreadable)
        longjmp(Fault, 1);
    memcpy(Destination, Source, Length);
}
'''

EXTRA_DATA_MAIN = r'''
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
    KSSTREAM_HEADER Headers[3] = { { 1 }, { 2 }, { 3 } };
    IO_STACK_LOCATION Stack = { { { sizeof(Headers), Headers } } };
    IRP Irp = { &Stack };
    PVOID Extra = NULL;
    NTSTATUS Status;
    int Before;

    Unreadable = &Headers[2];
    Status = KsAllocateExtraData(&Irp, 16, &Extra);
    Check(Status == STATUS_ACCESS_VIOLATION && BadFree == 0,
          "a fault in the copy gave the pool a pointer inside the block instead of its start");
    Check(Live == 0, "a fault in the copy left the block allocated");

    Unreadable = NULL;
    Before = Live;
    Status = KsAllocateExtraData(&Irp, 16, &Extra);
    Check(Status == STATUS_SUCCESS && Extra && ((KSSTREAM_HEADER *)Extra)->Size == 1 &&
          ((KSSTREAM_HEADER *)((PUCHAR)Extra + sizeof(KSSTREAM_HEADER) + 16))->Size == 2 && Live == Before + 1,
          "the headers were not copied with room for the extra data after each");
    printf("checks: %d failures: %d\n", Checks, Failures);
    return Failures != 0;
}
'''

DEVICE_REFERENCE = r'''
typedef struct { LIST_ENTRY Entry, DeviceInterfaceList, IrpPendingList; GUID DeviceGuid; LPWSTR DeviceName, Instance, BusId; } BUS_DEVICE_ENTRY, *PBUS_DEVICE_ENTRY;
typedef struct { struct { LIST_ENTRY Entry; } Common; KSPIN_LOCK Lock; } BUS_ENUM_DEVICE_EXTENSION, *PBUS_ENUM_DEVICE_EXTENSION;
static size_t wcslen_(const WCHAR *s) { size_t n = 0; while (s[n]) n++; return n; }
static WCHAR *wcscpy_(WCHAR *d, const WCHAR *s) { size_t n = wcslen_(s); memcpy(d, s, (n + 1) * sizeof(WCHAR)); return d; }
static WCHAR *wcscat_(WCHAR *d, const WCHAR *s) { wcscpy_(d + wcslen_(d), s); return d; }
static int wcsicmp_(const WCHAR *a, const WCHAR *b)
{
    for (;; a++, b++)
    {
        WCHAR x = *a >= 'a' && *a <= 'z' ? *a - 32 : *a, y = *b >= 'a' && *b <= 'z' ? *b - 32 : *b;
        if (x != y || !x)
            return x - y;
    }
}
#define wcslen wcslen_
#define wcscpy wcscpy_
#define wcscat wcscat_
#define _wcsicmp wcsicmp_
static void RtlInitUnicodeString(UNICODE_STRING *String, LPWSTR Text) { String->Buffer = Text; }
static NTSTATUS RtlGUIDFromString(UNICODE_STRING *String, GUID *Guid) { return STATUS_SUCCESS; }
static void KeAcquireSpinLock(KSPIN_LOCK *Lock, KIRQL *Old) { }
static void KeReleaseSpinLock(KSPIN_LOCK *Lock, KIRQL Old) { }
static void KspRemoveDeviceAssociations(PBUS_DEVICE_ENTRY Entry) { }
static LIST_ENTRY Interface;
static NTSTATUS KspCreateDeviceAssociation(void) { return 0; }
static NTSTATUS KspEnumerateBusRegistryKeys(PHANDLE Key, LPWSTR Name, PVOID Callback, PBUS_ENUM_DEVICE_EXTENSION Bus, PBUS_DEVICE_ENTRY Entry)
{
    if (IsListEmpty(&Entry->DeviceInterfaceList))
        InsertTailList(&Entry->DeviceInterfaceList, &Interface);
    return STATUS_SUCCESS;
}
'''

DEVICE_REFERENCE_MAIN = r'''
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
    static WCHAR DeviceId[] = { '{', '1', '}', 0 }, InterfaceId[] = { 'W', 'a', 'v', 'e', 0 };
    BUS_ENUM_DEVICE_EXTENSION Bus;
    PBUS_DEVICE_ENTRY Entry;
    NTSTATUS Status;

    InitializeListHead(&Bus.Common.Entry);
    Status = KspCreateDeviceReference(NULL, &Bus, NULL, InterfaceId, DeviceId);
    Entry = CONTAINING_RECORD(Bus.Common.Entry.Flink, BUS_DEVICE_ENTRY, Entry);
    Check(Status == STATUS_SUCCESS && !IsListEmpty(&Bus.Common.Entry) && Live == 3 && Entry->DeviceName[3] == '&',
          "the first reference did not create a device entry with its name");
    Status = KspCreateDeviceReference(NULL, &Bus, NULL, InterfaceId, DeviceId);
    Check(Status == STATUS_SUCCESS && Bus.Common.Entry.Flink->Flink == &Bus.Common.Entry,
          "a reference to an existing device did not reuse its entry");
    Check(Live == 3, "a reference to an existing device left its newly built name allocated");
    printf("checks: %d failures: %d\n", Checks, Failures);
    return Failures != 0;
}
'''


def function(source, name):
    match = re.search(r'(?m)^' + re.escape(name) + r'\([^;{]*?\)\n\{', source)
    start = match.start()
    while re.fullmatch(r'[A-Za-z_]\w*', source[source.rfind('\n', 0, start - 1) + 1:start].strip()):
        start = source.rfind('\n', 0, start - 1) + 1
    return source[start:source.index('\n}', match.end()) + 2] + '\n'


CASES = {
    'extra_data': lambda read: EXTRA_DATA + function(read('irp.c'), 'KsAllocateExtraData') + EXTRA_DATA_MAIN,
    'device_reference': lambda read: DEVICE_REFERENCE + function(read('swenum.c'), 'KspCreateDeviceReference') + DEVICE_REFERENCE_MAIN,
}

parser = argparse.ArgumentParser()
parser.add_argument('--root', type=Path, required=True)
parser.add_argument('--cc', required=True)
parser.add_argument('--case', choices=CASES, required=True)
options = parser.parse_args()
source = options.root / 'drivers/ksfilter/ks'
with tempfile.TemporaryDirectory() as temp:
    path, binary = Path(temp) / 'test.c', Path(temp) / 'test'
    path.write_text(PREFIX + CASES[options.case](lambda name: (source / name).read_text(errors='replace').replace('\r\n', '\n')))
    subprocess.run([options.cc, '-std=gnu11', '-w', '-fshort-wchar', '-Werror=implicit-function-declaration',
                    '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
