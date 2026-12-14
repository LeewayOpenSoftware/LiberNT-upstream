# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     PCI utility routines give back what they took and wait for the critical routine
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
from pathlib import Path
import re
import subprocess
import tempfile


def function(source: str, name: str) -> str:
    match = re.search(r"\n(ULONG_PTR|NTSTATUS)\nNTAPI\n" + name + r"\(", source)
    return source[match.start() + 1:source.index("\n}\n", match.start()) + 3]


parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--cc", required=True)
args = parser.parse_args()
utils = (args.root / "drivers/bus/pcix/utils.c").read_text()

fixture = r"""
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define NTAPI
#define IN
#define OUT
typedef void VOID, *PVOID;
typedef unsigned char BOOLEAN;
typedef uint32_t ULONG, *PULONG;
typedef int32_t LONG, NTSTATUS;
typedef uintptr_t ULONG_PTR;
typedef int DEVICE_REGISTRY_PROPERTY;
typedef struct { int Pending; } KEVENT;
typedef struct { NTSTATUS Status; ULONG_PTR Information; } IO_STATUS_BLOCK, *PIO_STATUS_BLOCK;
typedef struct { IO_STATUS_BLOCK IoStatus; int Freed; } IRP, *PIRP;
typedef struct { int References; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef VOID (*PCI_IPI_FUNCTION)(PVOID, PVOID);
typedef struct { LONG RunCount; ULONG Barrier; PVOID DeviceExtension; PCI_IPI_FUNCTION Function; PVOID Context; } PCI_IPI_CONTEXT, *PPCI_IPI_CONTEXT;
#define TRUE 1
#define FALSE 0
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS ((NTSTATUS)0)
#define STATUS_PENDING ((NTSTATUS)0x103)
#define STATUS_UNSUCCESSFUL ((NTSTATUS)0xC0000001)
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xC000000D)
#define STATUS_BUFFER_TOO_SMALL ((NTSTATUS)0xC0000023)
#define STATUS_INSUFFICIENT_RESOURCES ((NTSTATUS)0xC000009A)
#define PagedPool 1
#define SynchronizationEvent 1
#define Executive 0
#define KernelMode 0
#define DPRINT1(...) ((void)0)
#define ASSERTMSG(m, x) ((void)0)
#define ASSERT(x) ((void)0)
#define PAGED_CODE() ((void)0)
#define InterlockedDecrement(p) __atomic_sub_fetch((p), 1, __ATOMIC_SEQ_CST)
#define ReadULongAcquire(p) __atomic_load_n((p), __ATOMIC_ACQUIRE)
#define WriteULongRelease(p, v) __atomic_store_n((p), (v), __ATOMIC_RELEASE)
#define YieldProcessor() ((void)0)

static int Checks, Failures;
static const char *Case;
#define CHECK(x) do { Checks++; if (!(x)) { \
    Failures++; fprintf(stderr, "%s: line %d: %s\n", Case, __LINE__, #x); \
} } while (0)

static int Allocations;
static ULONG PropertySize = 40;
static NTSTATUS SecondQueryStatus = STATUS_SUCCESS;
static PVOID ExAllocatePoolWithTag(int Type, ULONG Size, ULONG Tag) { (void)Type; (void)Tag; Allocations++; return malloc(Size); }
static VOID ExFreePoolWithTag(PVOID p, ULONG Tag) { (void)Tag; Allocations--; free(p); }
static NTSTATUS IoGetDeviceProperty(PDEVICE_OBJECT Device, DEVICE_REGISTRY_PROPERTY Property, ULONG Length, PVOID Buffer, PULONG Result)
{
    (void)Device; (void)Property;
    *Result = PropertySize;
    if (Length < PropertySize)
        return STATUS_BUFFER_TOO_SMALL;
    if (!NT_SUCCESS(SecondQueryStatus))
        return SecondQueryStatus;
    memset(Buffer, 0x5A, PropertySize);
    return STATUS_SUCCESS;
}

static DEVICE_OBJECT Pdo, Acpi;
static IRP TheIrp;
static int BuildFails;
static NTSTATUS CompletionStatus = (NTSTATUS)0xC0000010;
static PDEVICE_OBJECT IoGetAttachedDeviceReference(PDEVICE_OBJECT Device) { (void)Device; Acpi.References++; return &Acpi; }
static VOID ObDereferenceObject(PVOID Object) { ((PDEVICE_OBJECT)Object)->References--; }
static VOID KeInitializeEvent(KEVENT *Event, int Type, BOOLEAN State) { (void)Type; Event->Pending = !State; }
static PIO_STATUS_BLOCK PendingIosb;
static PIRP IoBuildDeviceIoControlRequest(ULONG Code, PDEVICE_OBJECT Device, PVOID In, ULONG InLength, PVOID Out, ULONG OutLength,
                                          BOOLEAN Internal, KEVENT *Event, PIO_STATUS_BLOCK Iosb)
{
    (void)Code; (void)Device; (void)In; (void)InLength; (void)Out; (void)OutLength; (void)Internal; (void)Event;
    if (BuildFails)
        return NULL;
    memset(&TheIrp, 0, sizeof(TheIrp));
    PendingIosb = Iosb;
    return &TheIrp;
}
static NTSTATUS IoCallDriver(PDEVICE_OBJECT Device, PIRP Irp)
{
    (void)Device;
    *PendingIosb = (IO_STATUS_BLOCK){ CompletionStatus, 0 };
    Irp->Freed = 1;
    Irp->IoStatus.Status = (NTSTATUS)0xDEADBEEF;
    return STATUS_PENDING;
}
static NTSTATUS KeWaitForSingleObject(PVOID Object, int Reason, int Mode, BOOLEAN Alertable, PVOID Timeout)
{
    (void)Object; (void)Reason; (void)Mode; (void)Alertable; (void)Timeout;
    return STATUS_SUCCESS;
}

static volatile int FunctionDone;
static PCI_IPI_CONTEXT Ipi;
static VOID CriticalFunction(PVOID Extension, PVOID Context)
{
    (void)Extension; (void)Context;
    while (__atomic_load_n(&Ipi.RunCount, __ATOMIC_SEQ_CST) != -1)
        ;
    usleep(100000);
    FunctionDone = 1;
}
"""

fixture += function(utils, "PciGetDeviceProperty") + function(utils, "PciSendIoctl") + function(utils, "PciExecuteCriticalSystemRoutine")
fixture += r"""
static volatile int SpinnerReturned, SpinnerSawDone;
static void *Runner(void *Arg) { (void)Arg; PciExecuteCriticalSystemRoutine((ULONG_PTR)&Ipi); return NULL; }
static void *Spinner(void *Arg)
{
    (void)Arg;
    while (__atomic_load_n(&Ipi.RunCount, __ATOMIC_SEQ_CST) != 0)
        ;
    PciExecuteCriticalSystemRoutine((ULONG_PTR)&Ipi);
    SpinnerSawDone = FunctionDone;
    SpinnerReturned = 1;
    return NULL;
}

int main(void)
{
    PVOID Property = NULL;
    pthread_t First, Second;
    int Waited;

    Case = "property query fails the second time";
    SecondQueryStatus = (NTSTATUS)0xC0000034;
    CHECK(PciGetDeviceProperty(&Pdo, 0, &Property) == STATUS_UNSUCCESSFUL);
    CHECK(Allocations == 0);

    Case = "property query succeeds";
    Allocations = 0;
    SecondQueryStatus = STATUS_SUCCESS;
    CHECK(PciGetDeviceProperty(&Pdo, 0, &Property) == STATUS_SUCCESS);
    CHECK(Property != NULL && Allocations == 1);
    ExFreePoolWithTag(Property, 0);

    Case = "request cannot be built";
    BuildFails = 1;
    CHECK(PciSendIoctl(&Pdo, 1, NULL, 0, NULL, 0) == STATUS_INSUFFICIENT_RESOURCES);
    CHECK(Acpi.References == 0);

    Case = "pending request";
    Acpi.References = 0;
    BuildFails = 0;
    CHECK(PciSendIoctl(&Pdo, 1, NULL, 0, NULL, 0) == CompletionStatus);
    CHECK(Acpi.References == 0);

    Case = "critical routine";
    Ipi.RunCount = 1;
    Ipi.Barrier = 1;
    Ipi.Function = CriticalFunction;
    pthread_create(&First, NULL, Runner, NULL);
    pthread_create(&Second, NULL, Spinner, NULL);
    for (Waited = 0; Waited < 300 && !SpinnerReturned; Waited++)
        usleep(10000);
    CHECK(SpinnerReturned);
    CHECK(SpinnerSawDone);

    printf("pcix utils: %d checks, %d failures\n", Checks, Failures);
    fflush(stdout);
    _exit(Failures ? 1 : 0);
}
"""

with tempfile.TemporaryDirectory() as directory:
    source = Path(directory) / "test.c"
    program = Path(directory) / "test"
    source.write_text(fixture)
    subprocess.run([args.cc, "-std=c11", "-O2", "-pthread", "-Wall", "-Wno-unused-function", "-o", str(program), str(source)],
                   check=True)
    raise SystemExit(subprocess.run([str(program)]).returncode)
