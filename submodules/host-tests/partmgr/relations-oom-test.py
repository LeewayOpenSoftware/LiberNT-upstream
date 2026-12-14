# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Bus relations that cannot be allocated are answered without reading the completed IRP
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
from pathlib import Path
import re
import subprocess
import tempfile


parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--cc", required=True)
args = parser.parse_args()
partmgr = (args.root / "drivers/storage/partmgr/partmgr.c").read_text()
start = re.search(r"\nstatic\nCODE_SEG\(\"PAGE\"\)\nNTSTATUS\nFdoHandleDeviceRelations\(", partmgr).start() + 1
routine = partmgr[start:partmgr.index("\n}\n", start) + 3]

fixture = r"""
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CODE_SEG(x)
#define _In_
typedef void VOID, *PVOID;
typedef unsigned char BOOLEAN;
typedef uint32_t ULONG;
typedef uintptr_t ULONG_PTR;
typedef int32_t NTSTATUS;
typedef enum { BusRelations, RemovalRelations } DEVICE_RELATION_TYPE;
typedef struct { int Dummy; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef struct { ULONG Count; PDEVICE_OBJECT Objects[1]; } DEVICE_RELATIONS, *PDEVICE_RELATIONS;
typedef struct { union { struct { DEVICE_RELATION_TYPE Type; } QueryDeviceRelations; } Parameters; } IO_STACK_LOCATION, *PIO_STACK_LOCATION;
typedef struct { struct { NTSTATUS Status; ULONG_PTR Information; } IoStatus; IO_STACK_LOCATION Stack; int Completions; } IRP, *PIRP;
typedef struct _SINGLE_LIST_ENTRY { struct _SINGLE_LIST_ENTRY *Next; } SINGLE_LIST_ENTRY, *PSINGLE_LIST_ENTRY;
typedef struct { ULONG PartitionStyle; } DRIVE_LAYOUT_INFORMATION_EX, *PDRIVE_LAYOUT_INFORMATION_EX;
typedef struct { SINGLE_LIST_ENTRY ListEntry; BOOLEAN IsEnumerated; PDEVICE_OBJECT DeviceObject; } PARTITION_EXTENSION, *PPARTITION_EXTENSION;
typedef struct { struct { ULONG PartitionStyle; } DiskData; BOOLEAN LayoutValid; ULONG Attributes; ULONG EnumeratedPartitionsTotal;
                 SINGLE_LIST_ENTRY PartitionList; PDEVICE_OBJECT DeviceObject; int LayoutLock; } FDO_EXTENSION, *PFDO_EXTENSION;
#define TRUE 1
#define FALSE 0
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS ((NTSTATUS)0)
#define STATUS_INSUFFICIENT_RESOURCES ((NTSTATUS)0xC000009A)
#define PARTITION_STYLE_RAW 2
#define DISK_ATTRIBUTE_OFFLINE 1
#define PagedPool 1
#define TAG_PARTMGR 0
#define IO_NO_INCREMENT 0
#define PAGED_CODE() ((void)0)
#define INFO(...) ((void)0)
#define TRACE(...) ((void)0)
#define ASSERT(x) ((void)0)
#define CONTAINING_RECORD(a, t, f) ((t *)((char *)(a) - offsetof(t, f)))
#define FIELD_OFFSET(t, f) offsetof(t, f)

static int Checks, Failures;
static const char *Case;
#define CHECK(x) do { Checks++; if (!(x)) { \
    Failures++; fprintf(stderr, "%s: line %d: %s\n", Case, __LINE__, #x); \
} } while (0)

static int Forwarded;
static PIO_STACK_LOCATION IoGetCurrentIrpStackLocation(PIRP Irp) { return &Irp->Stack; }
static VOID PartMgrAcquireLayoutLock(PFDO_EXTENSION Fdo) { Fdo->LayoutLock++; }
static VOID PartMgrReleaseLayoutLock(PFDO_EXTENSION Fdo) { Fdo->LayoutLock--; }
static NTSTATUS PartMgrRefreshDiskData(PFDO_EXTENSION Fdo) { (void)Fdo; return STATUS_SUCCESS; }
static VOID PartMgrGetDriveLayout(PFDO_EXTENSION Fdo, PDRIVE_LAYOUT_INFORMATION_EX *Layout) { (void)Fdo; (void)Layout; }
static VOID PartMgrCheckSignatureCollision(PFDO_EXTENSION Fdo) { (void)Fdo; }
static VOID PartMgrUpdatePartitionDevices(PFDO_EXTENSION Fdo, PDRIVE_LAYOUT_INFORMATION_EX Layout) { (void)Fdo; (void)Layout; }
static PVOID ExAllocatePoolWithTag(int Type, size_t Size, ULONG Tag) { (void)Type; (void)Size; (void)Tag; return NULL; }
static VOID ObReferenceObject(PVOID Object) { (void)Object; }
static VOID IoCompleteRequest(PIRP Irp, int Boost)
{
    (void)Boost;
    Irp->Completions++;
    Irp->IoStatus.Status = (NTSTATUS)0x12345678;
}
static NTSTATUS ForwardIrpAndForget(PDEVICE_OBJECT Device, PIRP Irp) { (void)Device; (void)Irp; Forwarded++; return STATUS_SUCCESS; }
"""
fixture += routine
fixture += r"""
int main(void)
{
    FDO_EXTENSION Fdo;
    IRP Irp;
    NTSTATUS Status;

    Case = "bus relations that cannot be allocated";
    memset(&Fdo, 0, sizeof(Fdo));
    memset(&Irp, 0, sizeof(Irp));
    Fdo.EnumeratedPartitionsTotal = 2;
    Irp.Stack.Parameters.QueryDeviceRelations.Type = BusRelations;
    Status = FdoHandleDeviceRelations(&Fdo, &Irp);
    CHECK(Status == STATUS_INSUFFICIENT_RESOURCES);
    CHECK(Irp.Completions == 1 && Forwarded == 0);
    CHECK(Fdo.LayoutLock == 0);

    printf("partmgr relations oom: %d checks, %d failures\n", Checks, Failures);
    return Failures ? 1 : 0;
}
"""

with tempfile.TemporaryDirectory() as directory:
    source = Path(directory) / "test.c"
    program = Path(directory) / "test"
    source.write_text(fixture)
    subprocess.run([args.cc, "-std=c11", "-Wall", "-Wno-unused-function", "-o", str(program), str(source)], check=True)
    raise SystemExit(subprocess.run([str(program)]).returncode)
