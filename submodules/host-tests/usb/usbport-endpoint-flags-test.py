# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Updates of a USB port endpoint's flags from two threads lose no bit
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
#include <time.h>
#define IN
#define NTAPI
#define VOID void
#define TRUE 1
#define FALSE 0
#define DPRINT(...) ((void)0)
#define DPRINT_CORE(...) ((void)0)
#define DPRINT_URB(...) ((void)0)
#define CONTAINING_RECORD(p, t, f) ((t *)((char *)(p) - offsetof(t, f)))
#define RtlCopyMemory memcpy
typedef void *PVOID, *PIRP;
typedef uint8_t BOOLEAN, KIRQL, UCHAR;
typedef uint32_t ULONG;
typedef int32_t LONG, *PLONG;
typedef pthread_mutex_t KSPIN_LOCK;
#define InterlockedOr(p, v) __atomic_fetch_or((p), (LONG)(v), __ATOMIC_SEQ_CST)
#define InterlockedAnd(p, v) __atomic_fetch_and((p), (LONG)(v), __ATOMIC_SEQ_CST)
#define InterlockedDecrement(p) __atomic_sub_fetch((p), 1, __ATOMIC_SEQ_CST)
#define KeAcquireSpinLock(l, o) (pthread_mutex_lock(l), *(o) = 0)
#define KeReleaseSpinLock(l, o) pthread_mutex_unlock(l)
#define KeFlushIoBuffers(m, r, d) ((void)0)
#define URB_FUNCTION_CONTROL_TRANSFER 0x0008
#define USBD_TRANSFER_DIRECTION_IN 1
#define USBD_DEFAULT_PIPE_TRANSFER 8
#define USBPORT_DMA_DIRECTION_FROM_DEVICE 1
#define USBPORT_DMA_DIRECTION_TO_DEVICE 2
#define USBPORT_TRANSFER_TYPE_CONTROL 0
#define USBPORT_TRANSFER_TYPE_BULK 2
#define USBPORT_TRANSFER_TYPE_INTERRUPT 3
#define TRANSFER_FLAG_ISO 0x00000100
typedef struct _LIST_ENTRY { struct _LIST_ENTRY *Flink, *Blink; } LIST_ENTRY, *PLIST_ENTRY;
typedef struct _DEVICE_OBJECT { PVOID DeviceExtension; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef struct { UCHAR Bytes[8]; } USB_DEFAULT_PIPE_SETUP_PACKET;
typedef struct { LONG DeviceHandleLock; } USBPORT_DEVICE_HANDLE, *PUSBPORT_DEVICE_HANDLE;
typedef struct _URB {
    struct { ULONG Function; PUSBPORT_DEVICE_HANDLE UsbdDeviceHandle; } UrbHeader;
    struct { ULONG TransferFlags, TransferBufferLength; PVOID TransferBuffer, TransferBufferMDL;
             struct { PVOID Reserved8[8]; } hca; UCHAR SetupPacket[8]; } UrbControlTransfer;
} URB, *PURB;
typedef struct {
    ULONG Flags;
    LIST_ENTRY EndpointLink;
    struct { ULONG TransferType, Direction; } EndpointProperties;
} USBPORT_ENDPOINT, *PUSBPORT_ENDPOINT;
typedef struct { ULONG TransferBufferLength, TransferFlags; USB_DEFAULT_PIPE_SETUP_PACKET SetupPacket; } USBPORT_TRANSFER_PARAMETERS, *PUSBPORT_TRANSFER_PARAMETERS;
typedef struct {
    USBPORT_TRANSFER_PARAMETERS TransferParameters;
    PUSBPORT_ENDPOINT Endpoint;
    ULONG Direction, Flags;
    PIRP Irp; PVOID TransferBufferMDL;
} USBPORT_TRANSFER, *PUSBPORT_TRANSFER;
typedef struct { KSPIN_LOCK EndpointListSpinLock; LIST_ENTRY EndpointList; } USBPORT_DEVICE_EXTENSION, *PUSBPORT_DEVICE_EXTENSION;
static VOID USBPORT_QueuePendingTransferIrp(PVOID Irp) { (void)Irp; }
static VOID USBPORT_QueuePendingUrbToEndpoint(PUSBPORT_ENDPOINT Endpoint, PURB Urb) { (void)Endpoint; (void)Urb; }
static VOID USBPORT_FlushPendingTransfers(PUSBPORT_ENDPOINT Endpoint) { (void)Endpoint; }
"""

MAIN = r"""
static USBPORT_DEVICE_EXTENSION FdoExtension;
static DEVICE_OBJECT Fdo = { &FdoExtension };
static USBPORT_ENDPOINT Endpoint;
static int Ready, Stop;

/* The controller resumes: USBPORT_ResumeController nukes every endpoint, USBPORT_RestoreDevice clears it again */
static void *Resume(void *Context)
{
    long Lost = 0;
    (void)Context;
    __atomic_add_fetch(&Ready, 1, __ATOMIC_SEQ_CST);
    while (__atomic_load_n(&Ready, __ATOMIC_SEQ_CST) < 2);
    while (!__atomic_load_n(&Stop, __ATOMIC_SEQ_CST))
    {
        USBPORT_NukeAllEndpoints(&Fdo);
        if (!(__atomic_load_n(&Endpoint.Flags, __ATOMIC_SEQ_CST) & ENDPOINT_FLAG_NUKE))
            Lost++;
        __atomic_fetch_and((LONG *)&Endpoint.Flags, ~(LONG)ENDPOINT_FLAG_NUKE, __ATOMIC_SEQ_CST);
    }
    return (void *)Lost;
}

/* A client keeps submitting transfers; USBPORT_ResetPipe marks the queue empty again in between */
static void *Submit(void *Context)
{
    long Lost = 0;
    USBPORT_DEVICE_HANDLE DeviceHandle = { 0 };
    USBPORT_TRANSFER Transfer;
    URB Urb;
    (void)Context;
    __atomic_add_fetch(&Ready, 1, __ATOMIC_SEQ_CST);
    while (__atomic_load_n(&Ready, __ATOMIC_SEQ_CST) < 2);
    while (!__atomic_load_n(&Stop, __ATOMIC_SEQ_CST))
    {
        memset(&Transfer, 0, sizeof(Transfer));
        memset(&Urb, 0, sizeof(Urb));
        Transfer.Endpoint = &Endpoint;
        Urb.UrbControlTransfer.hca.Reserved8[0] = &Transfer;
        Urb.UrbHeader.UsbdDeviceHandle = &DeviceHandle;
        DeviceHandle.DeviceHandleLock = 1;
        __atomic_fetch_or((LONG *)&Endpoint.Flags, ENDPOINT_FLAG_QUEUENE_EMPTY, __ATOMIC_SEQ_CST);
        USBPORT_QueueTransferUrb(&Urb);
        if (__atomic_load_n(&Endpoint.Flags, __ATOMIC_SEQ_CST) & ENDPOINT_FLAG_QUEUENE_EMPTY)
            Lost++;
    }
    return (void *)Lost;
}

int main(void)
{
    pthread_t A, B;
    void *LostA, *LostB;
    pthread_mutex_init(&FdoExtension.EndpointListSpinLock, NULL);
    FdoExtension.EndpointList.Flink = FdoExtension.EndpointList.Blink = &Endpoint.EndpointLink;
    Endpoint.EndpointLink.Flink = Endpoint.EndpointLink.Blink = &FdoExtension.EndpointList;
    Endpoint.EndpointProperties.TransferType = USBPORT_TRANSFER_TYPE_INTERRUPT;
    pthread_create(&A, NULL, Resume, NULL);
    pthread_create(&B, NULL, Submit, NULL);
    while (__atomic_load_n(&Ready, __ATOMIC_SEQ_CST) < 2);
    nanosleep(&(struct timespec){ 2, 0 }, NULL);
    __atomic_store_n(&Stop, 1, __ATOMIC_SEQ_CST);
    pthread_join(A, &LostA);
    pthread_join(B, &LostB);
    printf("%ld %ld\n", (long)LostA, (long)LostB);
    return 0;
}
"""


def function(text, name):
    lines = text.split('\n')
    start = next(i for i, l in enumerate(lines) if l.startswith(name + '('))
    while start > 0 and re.fullmatch(r'(VOID|NTSTATUS|NTAPI|ULONG)', lines[start - 1].strip()):
        start -= 1
    end = next(i for i in range(start, len(lines)) if lines[i] == '}')
    return '\n'.join(lines[start:end + 1])


def plain_writers(root):
    found = {}
    pattern = re.compile(r'\b\w*[Ee]ndpoint->Flags\s*(\|=|&=|\^=|=(?!=))')
    for path in sorted((root / 'drivers/usb/usbport').glob('*.c')):
        text = path.read_text(encoding='latin-1')
        found[path.name] = [text.count('\n', 0, m.start()) + 1 for m in pattern.finditer(text)]
    return found


parser = argparse.ArgumentParser()
parser.add_argument('--root', required=True, type=Path)
parser.add_argument('--cc', required=True)
options = parser.parse_args()

checks = failures = 0

writers = plain_writers(options.root)
plain = sum(len(v) for v in writers.values())
checks += 1
if plain:
    failures += 1
    print('fail every write of an endpoint\'s Flags is interlocked: %d plain read-modify-write writers' % plain)
    for name, lines in writers.items():
        if lines:
            print('     %s: %s' % (name, ', '.join(map(str, lines))))
else:
    print('ok   every write of an endpoint\'s Flags is interlocked')

usbport = options.root / 'drivers/usb/usbport'
header = (usbport / 'usbport.h').read_text(encoding='latin-1')
defines = '\n'.join(re.findall(r'(?m)^#define ENDPOINT_FLAG_\w+ +0x[0-9A-Fa-f]+', header))
source = '\n'.join([
    PREFIX,
    defines,
    function((usbport / 'endpoint.c').read_text(encoding='latin-1'), 'USBPORT_NukeAllEndpoints'),
    function((usbport / 'queue.c').read_text(encoding='latin-1'), 'USBPORT_QueueTransferUrb'),
    MAIN])

with tempfile.TemporaryDirectory() as work:
    work = Path(work)
    (work / 'flags.c').write_text(source)
    subprocess.run([options.cc, '-O2', '-pthread', '-w', str(work / 'flags.c'), '-o', str(work / 'flags')], check=True)
    lost = [int(x) for x in subprocess.run([str(work / 'flags')], check=True, capture_output=True, text=True).stdout.split()]

checks += 1
if sum(lost):
    failures += 1
    print('fail an endpoint nuked on resume while a transfer is queued keeps both bits: '
          '%d nuke and %d queue updates lost' % (lost[0], lost[1]))
else:
    print('ok   an endpoint nuked on resume while a transfer is queued keeps both bits')

print('checks: %d failures: %d' % (checks, failures))
raise SystemExit(1 if failures else 0)
