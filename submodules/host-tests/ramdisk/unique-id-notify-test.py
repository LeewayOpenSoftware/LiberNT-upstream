# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     A unique ID change notification that arrives cancelled is completed without being marked pending
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
from pathlib import Path
import subprocess
import tempfile


parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--cc", required=True)
args = parser.parse_args()
ramdisk = (args.root / "drivers/storage/class/ramdisk/ramdisk.c").read_text()

start = ramdisk.index("                    /* Only one pending notify at a time; cancel any previous */")
end = ramdisk.index("goto CompleteRequest; /* Will skip completion because PENDING */", start)
pend = ramdisk[start:end] + "goto CompleteRequest;\n"
tail_start = ramdisk.index("\nCompleteRequest:\n")
tail = ramdisk[tail_start:ramdisk.index("\n}\n", tail_start) + 3]

fixture = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef void VOID, *PVOID;
typedef unsigned char BOOLEAN, KIRQL;
typedef uint32_t ULONG;
typedef uintptr_t ULONG_PTR;
typedef int32_t NTSTATUS;
typedef struct _IRP IRP, *PIRP;
typedef struct { int Dummy; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef VOID (*PDRIVER_CANCEL)(PDEVICE_OBJECT, PIRP);
struct _IRP { BOOLEAN Cancel; PDRIVER_CANCEL CancelRoutine; struct { NTSTATUS Status; ULONG_PTR Information; } IoStatus; int MarkedPending; int Completions; };
typedef struct { int Held; } IO_REMOVE_LOCK;
typedef struct { PIRP PendingUniqueIdNotifyIrp; IO_REMOVE_LOCK RemoveLock; } RAMDISK_DRIVE_EXTENSION, *PRAMDISK_DRIVE_EXTENSION;
#define TRUE 1
#define FALSE 0
#define STATUS_SUCCESS ((NTSTATUS)0)
#define STATUS_PENDING ((NTSTATUS)0x103)
#define STATUS_CANCELLED ((NTSTATUS)0xC0000120)
#define IO_NO_INCREMENT 0

static int Checks, Failures;
static const char *Case;
#define CHECK(x) do { Checks++; if (!(x)) { \
    Failures++; fprintf(stderr, "%s: line %d: %s\n", Case, __LINE__, #x); \
} } while (0)

static int CancelLockHeld;
static VOID IoAcquireCancelSpinLock(KIRQL *Irql) { *Irql = 0; CancelLockHeld++; }
static VOID IoReleaseCancelSpinLock(KIRQL Irql) { (void)Irql; CancelLockHeld--; }
static PDRIVER_CANCEL IoSetCancelRoutine(PIRP Irp, PDRIVER_CANCEL Routine) { PDRIVER_CANCEL Old = Irp->CancelRoutine; Irp->CancelRoutine = Routine; return Old; }
static VOID IoMarkIrpPending(PIRP Irp) { Irp->MarkedPending = 1; }
static VOID IoReleaseRemoveLock(IO_REMOVE_LOCK *Lock, PVOID Tag) { (void)Tag; Lock->Held--; }
static PIRP CompletedWithRoutine;
static VOID IoCompleteRequest(PIRP Irp, int Boost)
{
    (void)Boost;
    if (Irp->CancelRoutine)
        CompletedWithRoutine = Irp;
    Irp->Completions++;
}
static VOID RamdiskCancelUniqueIdNotify(PDEVICE_OBJECT DeviceObject, PIRP Irp) { (void)DeviceObject; (void)Irp; }

static NTSTATUS Notify(PRAMDISK_DRIVE_EXTENSION DriveExtension, PIRP Irp)
{
    PRAMDISK_DRIVE_EXTENSION DeviceExtension = DriveExtension;
    NTSTATUS Status = STATUS_SUCCESS;
    ULONG_PTR Information = 0;
    KIRQL oldIrql;

    do
    {
"""
fixture += pend + "    } while (0);\n" + tail
fixture += r"""
int main(void)
{
    RAMDISK_DRIVE_EXTENSION Drive;
    IRP Irp;
    NTSTATUS Status;

    Case = "notification that was cancelled before it was queued";
    memset(&Drive, 0, sizeof(Drive));
    memset(&Irp, 0, sizeof(Irp));
    Drive.RemoveLock.Held = 1;
    Irp.Cancel = TRUE;
    Status = Notify(&Drive, &Irp);
    CHECK(Status == STATUS_CANCELLED);
    CHECK(Irp.MarkedPending == (Status == STATUS_PENDING));
    CHECK(Irp.Completions == 1 && Irp.IoStatus.Status == STATUS_CANCELLED);
    CHECK(CompletedWithRoutine == NULL);
    CHECK(Drive.PendingUniqueIdNotifyIrp == NULL && Drive.RemoveLock.Held == 0 && CancelLockHeld == 0);

    Case = "notification that is queued";
    memset(&Drive, 0, sizeof(Drive));
    memset(&Irp, 0, sizeof(Irp));
    CompletedWithRoutine = NULL;
    Drive.RemoveLock.Held = 1;
    Status = Notify(&Drive, &Irp);
    CHECK(Status == STATUS_PENDING && Irp.MarkedPending);
    CHECK(Irp.Completions == 0 && Irp.CancelRoutine == RamdiskCancelUniqueIdNotify);
    CHECK(Drive.PendingUniqueIdNotifyIrp == &Irp && Drive.RemoveLock.Held == 1 && CancelLockHeld == 0);

    printf("ramdisk unique id notify: %d checks, %d failures\n", Checks, Failures);
    return Failures ? 1 : 0;
}
"""

with tempfile.TemporaryDirectory() as directory:
    source = Path(directory) / "test.c"
    program = Path(directory) / "test"
    source.write_text(fixture)
    subprocess.run([args.cc, "-std=c11", "-Wall", "-Wno-unused-function", "-Wno-unused-label", "-o", str(program), str(source)],
                   check=True)
    raise SystemExit(subprocess.run([str(program)]).returncode)
