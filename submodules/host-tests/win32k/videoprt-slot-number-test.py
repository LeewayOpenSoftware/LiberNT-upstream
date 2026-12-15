# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check the slot number the video port takes from a PDO that may not answer DevicePropertyAddress
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
import pathlib
import subprocess
import tempfile

PREFIX = r'''
#include <stdio.h>
#include <string.h>
typedef unsigned int ULONG, *PULONG;
typedef int NTSTATUS;
typedef void *PVOID;
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS 0
#define STATUS_OBJECT_NAME_NOT_FOUND ((NTSTATUS)0xC0000034)
enum { DevicePropertyLegacyBusType = 13, DevicePropertyAddress = 16 };
enum { PCIBus = 5, Internal = 0 };
typedef struct { union { struct { ULONG DeviceNumber:5; ULONG FunctionNumber:3; ULONG Reserved:24; } bits; ULONG AsULONG; } u; } PCI_SLOT_NUMBER;
typedef struct { ULONG AdapterInterfaceType; ULONG SystemIoSlotNumber; } VIDEO_PORT_DEVICE_EXTENSION, *PVIDEO_PORT_DEVICE_EXTENSION;

static int OnPci;

/* A PCI PDO answers both properties; a PDO on another bus has no address to give */
static NTSTATUS IoGetDeviceProperty(PVOID Pdo, int Property, ULONG Length, PVOID Buffer, PULONG ResultLength)
{
    if (Property == DevicePropertyLegacyBusType)
    {
        *(PULONG)Buffer = OnPci ? PCIBus : Internal;
        return STATUS_SUCCESS;
    }
    if (!OnPci)
        return STATUS_OBJECT_NAME_NOT_FOUND;
    *(PULONG)Buffer = (3 << 16) | 1;
    return STATUS_SUCCESS;
}
'''

MAIN = r'''
static int PdoObject;

/* Leaves a non-zero pattern where the next call keeps its locals */
static void __attribute__((noinline)) Dirty(void)
{
    volatile unsigned char Junk[4096];
    memset((void *)Junk, 0x41, sizeof(Junk));
}

static ULONG __attribute__((noinline)) Run(void)
{
    VIDEO_PORT_DEVICE_EXTENSION Extension = { 0 };
    PVIDEO_PORT_DEVICE_EXTENSION DeviceExtension = &Extension;
    PVOID PhysicalDeviceObject = &PdoObject;
    ULONG PciSlotNumber;
    PCI_SLOT_NUMBER SlotNumber;
    ULONG Size;
    NTSTATUS Status;

SLICE
    (void)Status;
    return Extension.SystemIoSlotNumber;
}

int main(void)
{
    PCI_SLOT_NUMBER Expected;
    int Checks = 0, Failures = 0;
    ULONG Slot;

    Expected.u.AsULONG = 0;
    Expected.u.bits.DeviceNumber = 3;
    Expected.u.bits.FunctionNumber = 1;

#define CHECK(Ok, What) do { Checks++; if (!(Ok)) { Failures++; printf("FAIL %s\n", What); } } while (0)
    OnPci = 1;
    Dirty();
    Slot = Run();
    CHECK(Slot == Expected.u.AsULONG, "the slot number of a PCI adapter was not taken from its address");
    OnPci = 0;
    Dirty();
    Slot = Run();
    CHECK(Slot == 0, "an adapter whose PDO has no address got a slot number from an unset local");
    printf("checks: %d failures: %d\n", Checks, Failures);
    return Failures != 0;
}
'''


def slice_(source):
    start = source.index('    if (PhysicalDeviceObject != NULL)\n    {\n        /* Get bus type from the upper level bus driver. */')
    end = source.index('\n    }\n', source.index('SystemIoSlotNumber', start)) + 7
    return source[start:end]


parser = argparse.ArgumentParser()
parser.add_argument('--root', required=True)
parser.add_argument('--cc', required=True)
options = parser.parse_args()
source = (pathlib.Path(options.root) / 'subsystems/win/win32k/drivers/videoprt/videoprt.c').read_text(errors='replace').replace('\r\n', '\n')
code = PREFIX + MAIN.replace('SLICE', slice_(source))
with tempfile.TemporaryDirectory() as temp:
    path, binary = pathlib.Path(temp) / 'test.c', pathlib.Path(temp) / 'test'
    path.write_text(code)
    subprocess.run([options.cc, '-std=gnu11', '-O0', '-w', '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
