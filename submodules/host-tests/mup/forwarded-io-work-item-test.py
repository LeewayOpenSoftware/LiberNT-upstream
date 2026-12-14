# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     A forwarded I/O completed at DISPATCH_LEVEL is finished by a work item that holds the MUP device
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
from pathlib import Path
import re
import subprocess
import tempfile


def function(source: str, name: str) -> str:
    match = re.search(r"\nVOID\nNTAPI\n" + name + r"\(|\nNTSTATUS\nNTAPI\n" + name + r"\(", source)
    return source[match.start() + 1:source.index("\n}\n", match.start()) + 3]


parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--cc", required=True)
args = parser.parse_args()
mup = (args.root / "drivers/filesystems/mup/mup.c").read_text()

fixture = r"""
#include <stdint.h>
#include <stdio.h>

#define NTAPI
typedef void VOID, *PVOID;
typedef unsigned char KIRQL;
typedef int32_t NTSTATUS;
typedef struct { int References; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef struct { int Dummy; } IRP, *PIRP;
typedef VOID (*PWORKER_THREAD_ROUTINE)(PVOID);
typedef VOID (*PIO_WORKITEM_ROUTINE)(PDEVICE_OBJECT, PVOID);
typedef struct { PWORKER_THREAD_ROUTINE Routine; PVOID Parameter; } WORK_QUEUE_ITEM;
typedef struct { PDEVICE_OBJECT Device; } IO_WORKITEM, *PIO_WORKITEM;
typedef struct { PVOID Ccb, MasterIoContext; WORK_QUEUE_ITEM WorkQueueItem; PIO_WORKITEM WorkItem; PDEVICE_OBJECT DeviceObject; PIRP Irp; } FORWARDED_IO_CONTEXT, *PFORWARDED_IO_CONTEXT;
typedef enum { CriticalWorkQueue } WORK_QUEUE_TYPE;
#define STATUS_MORE_PROCESSING_REQUIRED ((NTSTATUS)0xC0000016)
#define DISPATCH_LEVEL 2

static int Checks, Failures;
static const char *Case;
#define CHECK(x) do { Checks++; if (!(x)) { \
    Failures++; fprintf(stderr, "%s: line %d: %s\n", Case, __LINE__, #x); \
} } while (0)

static DEVICE_OBJECT MupDevice;
static KIRQL Irql = DISPATCH_LEVEL;
static int Completions, ReferencedDuringCompletion = -1;
static PDEVICE_OBJECT CompletedDevice;
static PIRP CompletedIrp;
#define KeGetCurrentIrql() (Irql)

static NTSTATUS CommonForwardedIoCompletionRoutine(PDEVICE_OBJECT DeviceObject, PIRP Irp, PFORWARDED_IO_CONTEXT FwdCtxt)
{
    (void)FwdCtxt;
    Completions++;
    CompletedDevice = DeviceObject;
    CompletedIrp = Irp;
    ReferencedDuringCompletion = MupDevice.References;
    return STATUS_MORE_PROCESSING_REQUIRED;
}

static WORK_QUEUE_ITEM *ExQueued;
static PIO_WORKITEM IoQueued;
static PIO_WORKITEM_ROUTINE IoRoutine;
static PVOID IoContext;
#define ExInitializeWorkItem(i, r, p) ((i)->Routine = (PWORKER_THREAD_ROUTINE)(r), (i)->Parameter = (p))
static VOID ExQueueWorkItem(WORK_QUEUE_ITEM *Item, WORK_QUEUE_TYPE Type) { (void)Type; ExQueued = Item; }
static VOID IoQueueWorkItem(PIO_WORKITEM Item, PIO_WORKITEM_ROUTINE Routine, WORK_QUEUE_TYPE Type, PVOID Context)
{
    (void)Type;
    Item->Device->References++;
    IoQueued = Item;
    IoRoutine = Routine;
    IoContext = Context;
}

static VOID RunWorker(VOID)
{
    if (ExQueued)
        ExQueued->Routine(ExQueued->Parameter);
    if (IoQueued)
    {
        PDEVICE_OBJECT Device = IoQueued->Device;
        IoRoutine(Device, IoContext);
        Device->References--;
    }
}
"""
fixture += function(mup, "DeferredForwardedIoCompletionRoutine") + function(mup, "ForwardedIoCompletionRoutine")
fixture += r"""
int main(void)
{
    DEVICE_OBJECT Lower;
    IRP Irp;
    IO_WORKITEM WorkItem = { &MupDevice };
    FORWARDED_IO_CONTEXT Context = { 0 };

    Case = "forwarded I/O completed at DISPATCH_LEVEL";
    Context.WorkItem = &WorkItem;
    CHECK(ForwardedIoCompletionRoutine(&Lower, &Irp, &Context) == STATUS_MORE_PROCESSING_REQUIRED);
    CHECK(Completions == 0);
    RunWorker();
    CHECK(Completions == 1 && CompletedDevice == &Lower && CompletedIrp == &Irp);
    CHECK(ReferencedDuringCompletion == 1 && MupDevice.References == 0);

    printf("mup forwarded io work item: %d checks, %d failures\n", Checks, Failures);
    return Failures ? 1 : 0;
}
"""

with tempfile.TemporaryDirectory() as directory:
    source = Path(directory) / "test.c"
    program = Path(directory) / "test"
    source.write_text(fixture)
    subprocess.run([args.cc, "-std=c11", "-Wall", "-Wno-unused-function", "-Wno-unused-variable", "-o", str(program), str(source)],
                   check=True)
    raise SystemExit(subprocess.run([str(program)]).returncode)
