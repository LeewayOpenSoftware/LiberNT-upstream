# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     The SD storage drivers succeed IRP_MN_CANCEL_REMOVE_DEVICE when the bus interface cannot be reopened
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
from pathlib import Path
import subprocess
import tempfile


def cancel_remove(source: str) -> str:
    start = source.index("        case IRP_MN_CANCEL_REMOVE_DEVICE:")
    return source[start:source.index("        case IRP_MN_STOP_DEVICE:", start)]


def fixture(prefix: str, block: str, present: bool) -> str:
    return r"""
#include <stdint.h>
#include <stdio.h>

typedef int32_t NTSTATUS;
typedef unsigned char BOOLEAN;
typedef struct { int Dummy; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef struct { struct { NTSTATUS Status; } IoStatus; } IRP, *PIRP;
typedef struct { int Held; } IO_REMOVE_LOCK;
typedef struct { IO_REMOVE_LOCK RemoveLock; BOOLEAN Present; BOOLEAN Unblocked; } EXTENSION, *PEXTENSION;
#define TRUE 1
#define FALSE 0
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS ((NTSTATUS)0)
#define STATUS_NOT_SUPPORTED ((NTSTATUS)0xC00000BB)
#define STATUS_INSUFFICIENT_RESOURCES ((NTSTATUS)0xC000009A)
#define IO_NO_INCREMENT 0
#define IRP_MN_CANCEL_REMOVE_DEVICE 3
#define DPRINT1(...) ((void)0)

static int Checks, Failures;
static const char *Case;
#define CHECK(x) do { Checks++; if (!(x)) { \
    Failures++; fprintf(stderr, "%s %s: line %d: %s\n", "PREFIX", Case, __LINE__, #x); \
} } while (0)

static NTSTATUS OpenStatus, Completed = -1;
static NTSTATUS PREFIXForwardIrpSynchronous(PDEVICE_OBJECT DeviceObject, PIRP Irp) { (void)DeviceObject; return Irp->IoStatus.Status; }
static NTSTATUS PREFIXOpenBusInterface(PEXTENSION DeviceExtension) { (void)DeviceExtension; return OpenStatus; }
static void PREFIXUnblockBusRequests(PEXTENSION DeviceExtension) { DeviceExtension->Unblocked = TRUE; }
static void IoReleaseRemoveLock(IO_REMOVE_LOCK *Lock, PIRP Irp) { (void)Irp; Lock->Held--; }
static void IoCompleteRequest(PIRP Irp, int Boost) { (void)Boost; Completed = Irp->IoStatus.Status; }

static NTSTATUS Dispatch(PDEVICE_OBJECT DeviceObject, PIRP Irp, PEXTENSION DeviceExtension)
{
    NTSTATUS Status;

    switch (IRP_MN_CANCEL_REMOVE_DEVICE)
    {
""".replace("PREFIX", prefix) + block + r"""
    }
    return STATUS_NOT_SUPPORTED;
}

int main(void)
{
    DEVICE_OBJECT Device;
    IRP Irp;
    EXTENSION Extension = { { 1 }, FALSE, FALSE };

    Case = "bus interface cannot be reopened";
    OpenStatus = STATUS_INSUFFICIENT_RESOURCES;
    Irp.IoStatus.Status = STATUS_NOT_SUPPORTED;
    CHECK(Dispatch(&Device, &Irp, &Extension) == STATUS_SUCCESS);
    CHECK(Completed == STATUS_SUCCESS);
    CHECK(!Extension.Unblocked && !Extension.Present && Extension.RemoveLock.Held == 0);

    Case = "bus interface reopened";
    OpenStatus = STATUS_SUCCESS;
    Extension.RemoveLock.Held = 1;
    Irp.IoStatus.Status = STATUS_NOT_SUPPORTED;
    CHECK(Dispatch(&Device, &Irp, &Extension) == STATUS_SUCCESS && Completed == STATUS_SUCCESS);
    CHECK(Extension.Unblocked && Extension.Present == PRESENT && Extension.RemoveLock.Held == 0);

    printf("%d %d\n", Checks, Failures);
    return 0;
}
""".replace("PREFIX", prefix).replace("PRESENT", "TRUE" if present else "FALSE")


parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--cc", required=True)
args = parser.parse_args()
drivers = (
    ("Sffdisk", args.root / "drivers/storage/class/sffdisk/sffdisk.c", True),
    ("SffpSd", args.root / "drivers/storage/class/sffp_sd/sffp_sd.c", False),
)
checks = failures = 0
with tempfile.TemporaryDirectory() as directory:
    for prefix, path, present in drivers:
        source = Path(directory) / (prefix + ".c")
        program = Path(directory) / prefix
        source.write_text(fixture(prefix, cancel_remove(path.read_text()), present))
        subprocess.run([args.cc, "-std=c11", "-Wall", "-Wno-unused-function", "-o", str(program), str(source)], check=True)
        result = subprocess.run([str(program)], stdout=subprocess.PIPE, text=True, check=True)
        count, failed = (int(value) for value in result.stdout.split())
        checks += count
        failures += failed
print(f"sd storage cancel remove: {checks} checks, {failures} failures")
raise SystemExit(1 if failures else 0)
