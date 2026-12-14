# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     _STM is evaluated at PASSIVE_LEVEL and a detached AHCI channel has no polling timer or DPC left
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
from pathlib import Path
import re
import subprocess
import tempfile


def function(source: str, name: str) -> str:
    match = re.search(r"\n" + name + r"\(\n", source)
    start = source.rindex("\n\n", 0, match.start()) + 2
    return source[start:source.index("\n}\n", match.start()) + 3]


parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--cc", required=True)
args = parser.parse_args()
pciidex = args.root / "drivers/storage/ide/pciidex"
fdo = (pciidex / "fdo.c").read_text()
ahci = (pciidex / "chipset/ahci_generic.c").read_text()
ahci_io = (pciidex / "chipset/ahci_io.c").read_text()
polling = function(ahci_io, "AtaAhciQueuePollingTimer") + function(ahci_io, "AtaAhciPollingTimerDpc")
if "\nAtaAhciStopPollingTimer(\n" in ahci_io:
    polling += function(ahci_io, "AtaAhciStopPollingTimer")

fixture = r"""
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define CODE_SEG(x)
#define DECLSPEC_NOINLINE_FROM_PAGED
#define NTAPI
#define _In_
#define _In_opt_
#define _In_reads_(x)
typedef void VOID, *PVOID;
typedef unsigned char BOOLEAN, UCHAR, KIRQL;
typedef uint32_t ULONG, *PULONG;
typedef int32_t NTSTATUS;
typedef union { long long QuadPart; } LARGE_INTEGER;
typedef struct { int Owned; } KSPIN_LOCK;
typedef struct { volatile int Armed; } KTIMER;
typedef struct { int Queued; } KDPC, *PKDPC;
typedef struct { pthread_mutex_t Lock; } KINTERRUPT, *PKINTERRUPT;
typedef struct { int Dummy; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef struct { KSPIN_LOCK Lock; PKINTERRUPT InterruptObject; PVOID IoBase; } ATA_CONTROLLER, *PATA_CONTROLLER;
typedef struct { BOOLEAN IsNewDevice, IsFixedDisk; ULONG SupportedModes, DmaMode, PioMode; PVOID IdentifyDeviceData; } CHANNEL_DEVICE_CONFIG, *PCHANNEL_DEVICE_CONFIG;
typedef VOID (*PCHANNEL_SET_MODE)(PATA_CONTROLLER, ULONG, PCHANNEL_DEVICE_CONFIG *);
#define CHANNEL_COMMON PATA_CONTROLLER Controller; ULONG ChanInfo; struct { ULONG TransferModeSupported; } Current; ULONG Channel; PCHANNEL_SET_MODE SetTransferMode
typedef struct { CHANNEL_COMMON; } CHANNEL_DATA_COMMON, *PCHANNEL_DATA_COMMON;
typedef struct { struct { PDEVICE_OBJECT Self; } Common; } PDO_DEVICE_EXTENSION;
typedef struct { CHANNEL_COMMON; PDO_DEVICE_EXTENSION *PdoExt; ULONG CurrentTimingMode; } CHANNEL_DATA_PATA, *PCHANNEL_DATA_PATA;
typedef struct { PATA_CONTROLLER Controller; ULONG Channel; PVOID IoBase; volatile ULONG ActiveSlotsBitmap; KTIMER PollingTimer; KDPC PollingTimerDpc;
                 BOOLEAN IsPollingStopped; int InterruptsEnabled, DmaRunning; } CHANNEL_DATA_AHCI, *PCHANNEL_DATA_AHCI;
#define TRUE 1
#define FALSE 0
#define STATUS_SUCCESS ((NTSTATUS)0)
#define ATA_MAX_DEVICE 2
#define CHANNEL_FLAG_NO_ATAPI_DMA 0x1
#define CHANNEL_FLAG_PIO_VIA_DMA 0x2
#define CHANNEL_FLAG_HAS_ACPI_GTM 0x4
#define PIO_ALL 0x1F
#define PIO_MODE(n) (n)
#define PASSIVE_LEVEL 0
#define DISPATCH_LEVEL 2
#define DEVICE_LEVEL 5
#define PAGED_CODE() ((void)0)
#define NT_VERIFY(x) ((void)(x))
#define ASSERT(x) ((void)0)
#define UNREFERENCED_PARAMETER(p) ((void)(p))
#define AHCI_PORT_READ(b, r) 0UL
#define AHCI_HBA_READ(b, r) 0UL
#define AHCI_HBA_WRITE(b, r, v) ((void)(v))

static int Checks, Failures;
static const char *Case;
#define CHECK(x) do { Checks++; if (!(x)) { \
    Failures++; fprintf(stderr, "%s: line %d: %s\n", Case, __LINE__, #x); \
} } while (0)

static ULONG InitSafeBootMode;
static _Thread_local KIRQL Irql;
static int StmCalls, StmIrql = -1, ModeIrql = -1;
static BOOLEAN _BitScanReverse(PULONG Index, ULONG Mask) { if (!Mask) return FALSE; *Index = 31 - __builtin_clz(Mask); return TRUE; }
static VOID KeAcquireSpinLock(KSPIN_LOCK *Lock, KIRQL *Old) { Lock->Owned = 1; *Old = Irql; Irql = DISPATCH_LEVEL; }
static VOID KeReleaseSpinLock(KSPIN_LOCK *Lock, KIRQL Old) { Lock->Owned = 0; Irql = Old; }
static NTSTATUS AtaAcpiSetTimingMode(PDEVICE_OBJECT Device, PULONG Timing, PVOID Id0, PVOID Id1)
{
    (void)Device; (void)Timing; (void)Id0; (void)Id1;
    StmCalls++;
    StmIrql = Irql;
    return STATUS_SUCCESS;
}
static VOID SetMode(PATA_CONTROLLER Controller, ULONG Channel, PCHANNEL_DEVICE_CONFIG *List)
{
    (void)Channel; (void)List;
    ModeIrql = Controller->Lock.Owned ? Irql : -1;
}

static int DpcsFlushed;
static volatile int DpcRunning, DpcHeld;
static pthread_mutex_t WindowLock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t WindowChanged = PTHREAD_COND_INITIALIZER;
static int HoldNextRelease;

static void Release(void)
{
    pthread_mutex_lock(&WindowLock);
    DpcHeld = 0;
    pthread_cond_broadcast(&WindowChanged);
    pthread_mutex_unlock(&WindowLock);
}

static KIRQL KeGetCurrentIrql(VOID) { return Irql; }
static KIRQL KeAcquireInterruptSpinLock(PKINTERRUPT Interrupt) { KIRQL Old = Irql; pthread_mutex_lock(&Interrupt->Lock); Irql = DEVICE_LEVEL; return Old; }
static VOID KeReleaseInterruptSpinLock(PKINTERRUPT Interrupt, KIRQL Old)
{
    Irql = Old;
    pthread_mutex_unlock(&Interrupt->Lock);
    if (DpcRunning && HoldNextRelease)
    {
        HoldNextRelease = 0;
        pthread_mutex_lock(&WindowLock);
        DpcHeld = 1;
        pthread_cond_broadcast(&WindowChanged);
        while (DpcHeld)
            pthread_cond_wait(&WindowChanged, &WindowLock);
        pthread_mutex_unlock(&WindowLock);
    }
}
static BOOLEAN KeInsertQueueDpc(PKDPC Dpc, PVOID A, PVOID B) { (void)A; (void)B; Dpc->Queued = 1; return TRUE; }
static BOOLEAN KeSetTimer(KTIMER *Timer, LARGE_INTEGER Due, PKDPC Dpc) { (void)Due; (void)Dpc; Timer->Armed = 1; return FALSE; }
static VOID AtaAhciPortHandleInterrupt(PCHANNEL_DATA_AHCI ChanData) { (void)ChanData; }
static VOID AtaChanEnableInterruptsSync(PVOID ChanData, BOOLEAN Enable) { ((PCHANNEL_DATA_AHCI)ChanData)->InterruptsEnabled = Enable; }
static VOID AtaAhciStopDma(PCHANNEL_DATA_AHCI ChanData) { ChanData->DmaRunning = 0; }
static BOOLEAN KeCancelTimer(KTIMER *Timer) { BOOLEAN Armed = (BOOLEAN)Timer->Armed; Timer->Armed = 0; return Armed; }
static VOID KeFlushQueuedDpcs(VOID)
{
    DpcsFlushed++;
    Release();
    while (DpcRunning)
        ;
}
"""
fixture += function(fdo, "AtaCtrlSetTransferMode") + polling + function(ahci, "AtaAhciAttachChannel")
fixture += r"""
static VOID *DpcThread(VOID *Context)
{
    PCHANNEL_DATA_AHCI ChanData = Context;
    Irql = DISPATCH_LEVEL;
    AtaAhciPollingTimerDpc(&ChanData->PollingTimerDpc, ChanData, NULL, NULL);
    DpcRunning = 0;
    return NULL;
}
"""
fixture += r"""
int main(void)
{
    ATA_CONTROLLER Controller = { { 0 } };
    PDO_DEVICE_EXTENSION Pdo = { { NULL } };
    CHANNEL_DATA_PATA Pata;
    CHANNEL_DEVICE_CONFIG Config = { TRUE, TRUE, 0x3FF, 0, 0, NULL };
    PCHANNEL_DEVICE_CONFIG List[ATA_MAX_DEVICE] = { &Config, NULL };
    CHANNEL_DATA_AHCI Ahci;
    KINTERRUPT Interrupt;
    ATA_CONTROLLER AhciController = { { 0 }, &Interrupt, NULL };
    pthread_t Thread;
    int DpcLeftRunning;

    Case = "new device on a channel with ACPI timings";
    memset(&Pata, 0, sizeof(Pata));
    Pata.Controller = &Controller;
    Pata.ChanInfo = CHANNEL_FLAG_HAS_ACPI_GTM;
    Pata.Current.TransferModeSupported = 0x3FF;
    Pata.SetTransferMode = SetMode;
    Pata.PdoExt = &Pdo;
    Irql = PASSIVE_LEVEL;
    AtaCtrlSetTransferMode(&Pata, List);
    CHECK(StmCalls == 1 && StmIrql == PASSIVE_LEVEL);
    CHECK(ModeIrql == DISPATCH_LEVEL && Irql == PASSIVE_LEVEL && !Controller.Lock.Owned);

    pthread_mutex_init(&Interrupt.Lock, NULL);

    Case = "AHCI channel detached with its polling timer armed";
    memset(&Ahci, 0, sizeof(Ahci));
    Ahci.Controller = &AhciController;
    Ahci.PollingTimer.Armed = 1;
    Ahci.InterruptsEnabled = Ahci.DmaRunning = 1;
    CHECK(AtaAhciAttachChannel(&Ahci, FALSE) == STATUS_SUCCESS);
    CHECK(!Ahci.InterruptsEnabled && !Ahci.DmaRunning);
    CHECK(!Ahci.PollingTimer.Armed && DpcsFlushed != 0);

    Case = "AHCI channel detached while its polling DPC runs with active slots";
    memset(&Ahci, 0, sizeof(Ahci));
    Ahci.Controller = &AhciController;
    Ahci.ActiveSlotsBitmap = 1;
    DpcsFlushed = 0;
    DpcRunning = 1;
    HoldNextRelease = 1;
    pthread_create(&Thread, NULL, DpcThread, &Ahci);
    pthread_mutex_lock(&WindowLock);
    while (!DpcHeld)
        pthread_cond_wait(&WindowChanged, &WindowLock);
    pthread_mutex_unlock(&WindowLock);
    CHECK(AtaAhciAttachChannel(&Ahci, FALSE) == STATUS_SUCCESS);
    DpcLeftRunning = DpcRunning;
    Release();
    pthread_join(Thread, NULL);
    CHECK(!DpcLeftRunning);
    CHECK(!Ahci.PollingTimer.Armed);

    Case = "polling DPC that runs after the detach";
    Ahci.PollingTimer.Armed = 0;
    Ahci.ActiveSlotsBitmap = 1;
    Irql = DISPATCH_LEVEL;
    AtaAhciPollingTimerDpc(&Ahci.PollingTimerDpc, &Ahci, NULL, NULL);
    Irql = PASSIVE_LEVEL;
    CHECK(!Ahci.PollingTimer.Armed);

    Case = "AHCI channel attached again";
    CHECK(AtaAhciAttachChannel(&Ahci, TRUE) == STATUS_SUCCESS);
    Irql = DISPATCH_LEVEL;
    AtaAhciPollingTimerDpc(&Ahci.PollingTimerDpc, &Ahci, NULL, NULL);
    Irql = PASSIVE_LEVEL;
    CHECK(Ahci.PollingTimer.Armed);

    printf("pciidex channel timing: %d checks, %d failures\n", Checks, Failures);
    return Failures ? 1 : 0;
}
"""

with tempfile.TemporaryDirectory() as directory:
    source = Path(directory) / "test.c"
    program = Path(directory) / "test"
    source.write_text(fixture)
    subprocess.run([args.cc, "-std=c11", "-Wall", "-Wno-unused-function", "-pthread", "-o", str(program), str(source)], check=True)
    raise SystemExit(subprocess.run([str(program)]).returncode)
