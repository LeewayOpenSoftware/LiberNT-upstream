# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     A child PDO removed while another port loses its device keeps both on the hub's PDO list
# COPYRIGHT:   Copyright 2026 LiberNT
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

PREFIX = r"""
#include <pthread.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define IN
#define NTAPI
#define VOID void
#define TRUE 1
#define FALSE 0
#define ASSERT(x) ((void)0)
#define DPRINT(...) ((void)0)
#define DPRINT1(...) ((void)0)
#define DPRINT_ENUM(...) ((void)0)
#define UNREFERENCED_PARAMETER(p) ((void)(p))
typedef void *PVOID;
typedef uint8_t BOOLEAN, KIRQL, UCHAR;
typedef uint16_t USHORT;
typedef uint32_t ULONG;
typedef int32_t LONG, NTSTATUS;
typedef pthread_mutex_t KSPIN_LOCK;
typedef int KEVENT;
#define STATUS_SUCCESS ((NTSTATUS)0)
#define STATUS_CANCELLED ((NTSTATUS)0xC0000120)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define EVENT_INCREMENT 1
#define IO_NO_INCREMENT 0
#define WMIREG_ACTION_DEREGISTER 2
#define BusRelations 0
enum { PowerDeviceUnspecified, PowerDeviceD0 };
enum { NoDeviceConnected, DeviceConnected };
#define KeAcquireSpinLock(l, o) (pthread_mutex_lock(l), *(o) = 0)
#define KeReleaseSpinLock(l, o) pthread_mutex_unlock(l)
#define IoAcquireCancelSpinLock(o) (*(o) = 0)
#define IoReleaseCancelSpinLock(o) ((void)(o))
#define InterlockedExchangePointer(p, v) __atomic_exchange_n((p), (v), __ATOMIC_SEQ_CST)
#define InterlockedDecrement(p) __atomic_sub_fetch((p), 1, __ATOMIC_SEQ_CST)
#define KeSetEvent(e, i, w) ((void)(e))
#define IoSetCancelRoutine(i, r) NULL
#define IoCompleteRequest(i, b) ((void)(i))
#define IoInvalidateDeviceRelations(d, t) ((void)(d))
#define IoWMIRegistrationControl(d, a) STATUS_SUCCESS
#define IoDeleteDevice(d) ((void)(d))
typedef struct _LIST_ENTRY { struct _LIST_ENTRY *Flink, *Blink; } LIST_ENTRY, *PLIST_ENTRY;
static void InsertTailList(PLIST_ENTRY Head, PLIST_ENTRY Entry)
{
    PLIST_ENTRY Last = Head->Blink;
    volatile int Spin;
    Entry->Flink = Head;
    Entry->Blink = Last;
    for (Spin = 0; Spin < 50; Spin++);
    Last->Flink = Entry;
    Head->Blink = Entry;
}
typedef struct { BOOLEAN Cancel; struct { NTSTATUS Status; } IoStatus; } IRP, *PIRP;
typedef struct _DEVICE_OBJECT { PVOID DeviceExtension; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef struct { USHORT ConnectStatusChange, ResetChange, PortEnableDisableChange, SuspendChange, OverCurrentIndicatorChange; } USB_20_PORT_CHANGE;
typedef struct { USHORT ConnectStatusChange, BHResetChange, PortLinkStateChange, PortConfigErrorChange, OverCurrentIndicatorChange; } USB_30_PORT_CHANGE;
typedef struct {
    struct { struct { USHORT PortPower, OverCurrent; } Usb20PortStatus, Usb30PortStatus; } PortStatus;
    struct { USB_20_PORT_CHANGE Usb20PortChange; USB_30_PORT_CHANGE Usb30PortChange; } PortChange;
    BOOLEAN Connected;
} USB_PORT_STATUS_AND_CHANGE, *PUSB_PORT_STATUS_AND_CHANGE;
typedef struct {
    PDEVICE_OBJECT DeviceObject;
    ULONG ConnectionStatus, LogFlags;
    BOOLEAN SynthConnectPending;
    USB_PORT_STATUS_AND_CHANGE PortStatus;
} USBHUB_PORT_DATA, *PUSBHUB_PORT_DATA;
typedef struct {
    struct { ULONG DeviceState; } CurrentPowerState;
    ULONG HubFlags;
    PUSBHUB_PORT_DATA PortData;
    LIST_ENTRY PdoList;
    KSPIN_LOCK RelationsWorkerSpinLock;
    LONG PendingRequestCount;
    KEVENT PendingRequestEvent;
    PDEVICE_OBJECT LowerPDO;
} USBHUB_FDO_EXTENSION, *PUSBHUB_FDO_EXTENSION;
typedef struct {
    struct { PDEVICE_OBJECT SelfDevice; } Common;
    PUSBHUB_FDO_EXTENSION HubExtension;
    USHORT PortNumber;
    PIRP IdleNotificationIrp, PdoWaitWakeIrp;
    ULONG PortPdoFlags, EnumFlags;
    PVOID DeviceHandle;
    LIST_ENTRY PortLink;
} USBHUB_PORT_PDO_EXTENSION, *PUSBHUB_PORT_PDO_EXTENSION;
#define PdoExt(d) ((PUSBHUB_PORT_PDO_EXTENSION)(d)->DeviceExtension)
static VOID USBH_HubSetD0(PUSBHUB_FDO_EXTENSION H) { (void)H; }
static VOID USBH_CompletePowerIrp(PUSBHUB_FDO_EXTENSION H, PIRP I, NTSTATUS S) { (void)H; (void)I; (void)S; }
static NTSTATUS USBH_SymbolicLink(PUSBHUB_PORT_PDO_EXTENSION P, PVOID I, BOOLEAN C) { (void)P; (void)I; (void)C; return STATUS_SUCCESS; }
static NTSTATUS USBD_RemoveDeviceEx(PUSBHUB_FDO_EXTENSION H, PVOID D, ULONG F) { (void)H; (void)D; (void)F; return STATUS_SUCCESS; }
static NTSTATUS USBH_SyncDisablePort(PUSBHUB_FDO_EXTENSION H, USHORT P) { (void)H; (void)P; return STATUS_SUCCESS; }
static VOID USBH_ReleaseSerialNumber(PUSBHUB_PORT_PDO_EXTENSION P) { (void)P; }
static VOID USBH_FreeCachedStrings(PUSBHUB_PORT_PDO_EXTENSION P) { (void)P; }
static VOID USBHUB_FlushAllTransfers(PUSBHUB_FDO_EXTENSION H) { (void)H; }
static VOID USBH_CheckIdleDeferred(PUSBHUB_FDO_EXTENSION H) { (void)H; }
static BOOLEAN USBH_PortChangeHasConnect(PUSB_PORT_STATUS_AND_CHANGE S) { return S->PortChange.Usb20PortChange.ConnectStatusChange; }
static BOOLEAN USBH_PortStatusIsConnected(PUSB_PORT_STATUS_AND_CHANGE S) { return S->Connected; }
static NTSTATUS USBH_SyncClearPortStatus(PUSBHUB_FDO_EXTENSION H, USHORT P, USHORT F) { (void)H; (void)P; (void)F; return STATUS_SUCCESS; }
static BOOLEAN USBH_IsVirtualXhciPort(PUSBHUB_PORT_PDO_EXTENSION P) { (void)P; return FALSE; }
static BOOLEAN USBH_IsSuperSpeedHub(PUSBHUB_FDO_EXTENSION H) { (void)H; return FALSE; }
static VOID USBH_Wait(ULONG M) { (void)M; }
static NTSTATUS USBH_SyncPowerOnPort(PUSBHUB_FDO_EXTENSION H, USHORT P, BOOLEAN W) { (void)H; (void)P; (void)W; return STATUS_SUCCESS; }
"""

MAIN = r"""
#define ROUNDS 200000
static USBHUB_FDO_EXTENSION Hub;
static USBHUB_PORT_DATA Ports[2];
static USBHUB_PORT_PDO_EXTENSION Removed, Unplugged;
static DEVICE_OBJECT RemovedPdo = { &Removed }, UnpluggedPdo = { &Unplugged };
/* A barrier for three threads, built from atomics: macOS has no pthread_barrier_t */
typedef struct { int Count, Generation; } BARRIER;
static BARRIER Start, Done;
static void Wait(BARRIER *Barrier)
{
    int Generation = __atomic_load_n(&Barrier->Generation, __ATOMIC_SEQ_CST);
    if (__atomic_add_fetch(&Barrier->Count, 1, __ATOMIC_SEQ_CST) == 3)
    {
        __atomic_store_n(&Barrier->Count, 0, __ATOMIC_SEQ_CST);
        __atomic_add_fetch(&Barrier->Generation, 1, __ATOMIC_SEQ_CST);
        return;
    }
    while (__atomic_load_n(&Barrier->Generation, __ATOMIC_SEQ_CST) == Generation);
}

/* IRP_MN_REMOVE_DEVICE of the child on port 1, whose deletion is pending */
static void *Remove(void *Context)
{
    long Round;
    (void)Context;
    for (Round = 0; Round < ROUNDS; Round++)
    {
        Wait(&Start);
        USBH_PdoRemoveDevice(&Removed, &Hub);
        Wait(&Done);
    }
    return NULL;
}

/* The hub's change indication worker: the device on port 2 is unplugged */
static void *Unplug(void *Context)
{
    USB_PORT_STATUS_AND_CHANGE Status;
    long Round;
    (void)Context;
    for (Round = 0; Round < ROUNDS; Round++)
    {
        Wait(&Start);
        memset(&Status, 0, sizeof(Status));
        Status.PortChange.Usb20PortChange.ConnectStatusChange = 1;
        USBH_ProcessPortStateChange(&Hub, 2, &Status);
        Wait(&Done);
    }
    return NULL;
}

int main(void)
{
    pthread_t A, B;
    long Round, Lost = 0, Broken = 0;
    pthread_mutex_init(&Hub.RelationsWorkerSpinLock, NULL);
    Hub.CurrentPowerState.DeviceState = PowerDeviceD0;
    Hub.PortData = Ports;
    Removed.Common.SelfDevice = &RemovedPdo;
    Unplugged.Common.SelfDevice = &UnpluggedPdo;
    pthread_create(&A, NULL, Remove, NULL);
    pthread_create(&B, NULL, Unplug, NULL);
    for (Round = 0; Round < ROUNDS; Round++)
    {
        int Count = 0, SawRemoved = 0, SawUnplugged = 0;
        PLIST_ENTRY Entry;
        Hub.PdoList.Flink = Hub.PdoList.Blink = &Hub.PdoList;
        Ports[0].DeviceObject = &RemovedPdo;
        Ports[0].ConnectionStatus = DeviceConnected;
        Ports[1].DeviceObject = &UnpluggedPdo;
        Ports[1].ConnectionStatus = DeviceConnected;
        Removed.PortNumber = 1;
        Removed.PortPdoFlags = USBHUB_PDO_FLAG_DELETE_PENDING;
        Removed.EnumFlags = USBHUB_ENUM_FLAG_DEVICE_PRESENT;
        Removed.HubExtension = &Hub;
        Unplugged.PortNumber = 2;
        Unplugged.PortPdoFlags = 0;
        Unplugged.EnumFlags = USBHUB_ENUM_FLAG_DEVICE_PRESENT;
        Wait(&Start);
        Wait(&Done);
        for (Entry = Hub.PdoList.Flink; Entry != &Hub.PdoList && Count < 4; Entry = Entry->Flink, Count++)
        {
            SawRemoved |= Entry == &Removed.PortLink;
            SawUnplugged |= Entry == &Unplugged.PortLink;
            if (Entry->Flink->Blink != Entry)
                Broken++;
        }
        if (Hub.PdoList.Blink->Flink != &Hub.PdoList)
            Broken++;
        if (!SawRemoved || !SawUnplugged || Count != 2)
            Lost++;
    }
    pthread_join(A, NULL);
    pthread_join(B, NULL);
    printf("%ld %ld\n", Lost, Broken);
    return 0;
}
"""


def function(text, name):
    lines = text.split('\n')
    start = next(i for i, l in enumerate(lines) if l.startswith(name + '('))
    while start > 0 and re.fullmatch(r'(VOID|NTSTATUS|NTAPI)', lines[start - 1].strip()):
        start -= 1
    end = next(i for i in range(start, len(lines)) if lines[i] == '}')
    return '\n'.join(lines[start:end + 1])


parser = argparse.ArgumentParser()
parser.add_argument('--root', required=True, type=Path)
parser.add_argument('--cc', required=True)
options = parser.parse_args()

usbhub = options.root / 'drivers/usb/usbhub'
header = (usbhub / 'usbhub.h').read_text(encoding='latin-1')
defines = '\n'.join(re.findall(r'(?m)^#define USBHUB_(?:PDO_FLAG|ENUM_FLAG|FDO_FLAG|FEATURE)_\w+\s+.+$', header))
source = '\n'.join([
    PREFIX, defines,
    function((usbhub / 'pnp.c').read_text(encoding='latin-1'), 'USBH_PdoRemoveDevice'),
    function((usbhub / 'usbhub.c').read_text(encoding='latin-1'), 'USBH_ProcessPortStateChange'),
    MAIN])

with tempfile.TemporaryDirectory() as work:
    work = Path(work)
    (work / 'list.c').write_text(source)
    subprocess.run([options.cc, '-O2', '-pthread', '-w', str(work / 'list.c'), '-o', str(work / 'list')], check=True)
    lost, broken = [int(x) for x in subprocess.run([str(work / 'list')], check=True, capture_output=True, text=True).stdout.split()]

checks = 2
failures = 0
if lost:
    failures += 1
    print('fail both PDOs reach the PDO list: %d of 200000 rounds lost one' % lost)
else:
    print('ok   both PDOs reach the PDO list in 200000 rounds')
if broken:
    failures += 1
    print('fail the PDO list stays linked both ways: %d broken links' % broken)
else:
    print('ok   the PDO list stays linked both ways')
print('checks: %d failures: %d' % (checks, failures))
raise SystemExit(1 if failures else 0)
