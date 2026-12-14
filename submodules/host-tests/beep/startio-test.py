# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that the beep driver's StartIo routine is never entered again while it runs
# COPYRIGHT:   Copyright 2026 LiberNT
#
# The stand-in I/O manager follows the Microsoft Learn page "IoSetStartIoAttributes function (wdm.h)":
# with DeferredStartIo TRUE, an IoStartNextPacket call made while the driver is inside StartIo does not
# call StartIo again; the next packet is started after StartIo returns. Without it, IoStartNextPacket
# calls StartIo at once for the next queued packet.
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
#define VOID void
#define NTAPI
#define TRUE 1
#define FALSE 0
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define UNREFERENCED_PARAMETER(x) ((void)(x))
#define RTL_CONSTANT_STRING(s) { sizeof(s) - sizeof((s)[0]), sizeof(s), (WCHAR *)(s) }
#define STATUS_SUCCESS 0
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xC000000D)
#define IO_NO_INCREMENT 0
#define FILE_DEVICE_BEEP 1
#define DO_BUFFERED_IO 4
#define IRP_MJ_CREATE 0
#define IRP_MJ_CLOSE 2
#define IRP_MJ_CLEANUP 18
#define IRP_MJ_DEVICE_CONTROL 14
#define IOCTL_BEEP_SET 0x10000
#define DRIVER_STARTIO
#define DRIVER_CANCEL
typedef int NTSTATUS, BOOLEAN, LONG;
typedef unsigned int ULONG;
typedef unsigned long ULONG_PTR;
typedef unsigned char KIRQL;
typedef unsigned short USHORT, WCHAR;
typedef void *PVOID;
typedef struct { USHORT Length, MaximumLength; WCHAR *Buffer; } UNICODE_STRING, *PUNICODE_STRING;
typedef union { long long QuadPart; } LARGE_INTEGER;
typedef struct { int Unused; } FAST_MUTEX, KTIMER, KDPC, *PKDPC;
typedef struct { ULONG Frequency, Duration; } BEEP_SET_PARAMETERS, *PBEEP_SET_PARAMETERS;
typedef struct { struct { struct { ULONG IoControlCode; } DeviceIoControl; } Parameters; } IO_STACK_LOCATION, *PIO_STACK_LOCATION;
typedef struct _IRP { struct { NTSTATUS Status; ULONG_PTR Information; } IoStatus; struct { PVOID SystemBuffer; } AssociatedIrp;
                      IO_STACK_LOCATION Stack; KIRQL CancelIrql; } IRP, *PIRP;
typedef struct { PVOID DeviceExtension; ULONG Flags; PIRP CurrentIrp; KDPC Dpc; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef NTSTATUS (*PDRIVER_DISPATCH)(PDEVICE_OBJECT, PIRP);
typedef struct { PDRIVER_DISPATCH MajorFunction[28]; void (*DriverUnload)(PVOID); void (*DriverStartIo)(PDEVICE_OBJECT, PIRP); } DRIVER_OBJECT, *PDRIVER_OBJECT;
typedef void (*PIO_DPC_ROUTINE)(PKDPC, PVOID, PVOID, PVOID);

static NTSTATUS BeepCreate(PDEVICE_OBJECT D, PIRP I) { return 0; }
static NTSTATUS BeepClose(PDEVICE_OBJECT D, PIRP I) { return 0; }
static NTSTATUS BeepCleanup(PDEVICE_OBJECT D, PIRP I) { return 0; }
static NTSTATUS BeepDeviceControl(PDEVICE_OBJECT D, PIRP I) { return 0; }
static void BeepUnload(PVOID D) { }
static void BeepDPC(PKDPC Dpc, PVOID C, PVOID A, PVOID B) { }

static DEVICE_OBJECT Device;
static unsigned char Extension[256];
static int Deferred, Inside, MaxInside, Pending, Completed;
static PIRP Queue[1024];
static int Head, Tail;

static NTSTATUS IoCreateDevice(PDRIVER_OBJECT Driver, ULONG Size, PUNICODE_STRING Name, ULONG Type, ULONG Chars, BOOLEAN Exclusive, PDEVICE_OBJECT *Out)
{
    Device.DeviceExtension = Extension;
    *Out = &Device;
    return STATUS_SUCCESS;
}
static void IoSetStartIoAttributes(PDEVICE_OBJECT D, BOOLEAN DeferredStartIo, BOOLEAN NonCancelable) { Deferred = DeferredStartIo; }
static void IoInitializeDpcRequest(PDEVICE_OBJECT D, PIO_DPC_ROUTINE R) { }
static void KeInitializeTimer(KTIMER *T) { }
static void ExInitializeFastMutex(FAST_MUTEX *M) { }
static void MmPageEntireDriver(PVOID A) { }
static void IoAcquireCancelSpinLock(KIRQL *I) { }
static void IoReleaseCancelSpinLock(KIRQL I) { }
static PVOID IoSetCancelRoutine(PIRP I, PVOID R) { return NULL; }
static PIO_STACK_LOCATION IoGetCurrentIrpStackLocation(PIRP I) { return &I->Stack; }
static BOOLEAN KeCancelTimer(KTIMER *T) { return FALSE; }
static BOOLEAN KeSetTimer(KTIMER *T, LARGE_INTEGER D, KDPC *Dpc) { return FALSE; }
static LONG InterlockedIncrement(LONG *V) { return ++*V; }
static LONG InterlockedDecrement(LONG *V) { return --*V; }
static BOOLEAN HalMakeBeep(ULONG F) { return TRUE; }
static void IoCompleteRequest(PIRP I, int Boost) { Completed++; }
static void BeepStartIo(PDEVICE_OBJECT D, PIRP I);

static void CallStartIo(PDEVICE_OBJECT D, PIRP Irp)
{
    D->CurrentIrp = Irp;
    if (++Inside > MaxInside)
        MaxInside = Inside;
    BeepStartIo(D, Irp);
    Inside--;
}
static void StartNext(PDEVICE_OBJECT D)
{
    do
    {
        Pending = 0;
        if (Head == Tail)
        {
            D->CurrentIrp = NULL;
            return;
        }
        CallStartIo(D, Queue[Head++]);
    }
    while (Deferred && Pending);
}
static void IoStartNextPacket(PDEVICE_OBJECT D, BOOLEAN Cancelable)
{
    if (Deferred && Inside)
    {
        Pending = 1;
        return;
    }
    StartNext(D);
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
    static IRP Irps[200];
    static BEEP_SET_PARAMETERS Parameters = { 440, 0 };
    DRIVER_OBJECT Driver = { { 0 } };
    int i;

    DriverEntry(&Driver, NULL);
    for (i = 0; i < 200; i++)
    {
        Irps[i].AssociatedIrp.SystemBuffer = &Parameters;
        Irps[i].Stack.Parameters.DeviceIoControl.IoControlCode = IOCTL_BEEP_SET;
        Queue[Tail++] = &Irps[i];
    }
    StartNext(&Device);
    Check(MaxInside == 1, "StartIo was entered again while it was running, once per queued request");
    Check(Completed == 200 && Device.CurrentIrp == NULL, "not every queued request was completed");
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
source = (options.root / 'drivers/base/beep/beep.c').read_text(errors='replace').replace('\r\n', '\n')
extension = re.search(r'(?ms)^typedef struct _BEEP_DEVICE_EXTENSION\n\{.*?\} DEVICE_EXTENSION, \*PDEVICE_EXTENSION;\n', source).group(0)
code = PREFIX + extension + function(source, 'BeepStartIo') + function(source, 'DriverEntry') + MAIN
with tempfile.TemporaryDirectory() as temp:
    path, binary = Path(temp) / 'test.c', Path(temp) / 'test'
    path.write_text(code)
    subprocess.run([options.cc, '-std=gnu11', '-w', '-fshort-wchar', '-Werror=implicit-function-declaration',
                    '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
