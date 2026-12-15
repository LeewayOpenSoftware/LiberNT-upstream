# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that the USB function class extension's notification count survives children removed during a delivery
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
import pathlib
import subprocess
import tempfile

PREFIX = r'''
#include <stdio.h>
#include <string.h>
typedef unsigned char UCHAR, BOOLEAN, KIRQL, *PKIRQL;
typedef unsigned int ULONG;
typedef int NTSTATUS;
typedef void *PVOID, *WDFDEVICE, *WDFREQUEST, *WDFQUEUE;
typedef int KSPIN_LOCK;
#define VOID void
#define TRUE 1
#define FALSE 0
#define _In_
#define _Inout_
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS 0
#define STATUS_BUFFER_TOO_SMALL ((NTSTATUS)0xC0000023)
#define STATUS_NO_MORE_ENTRIES ((NTSTATUS)0x8000001A)
#define UFX_MAX_NOTIFICATIONS 32
#define RtlCopyMemory(d, s, n) memcpy((d), (s), (n))

typedef struct { ULONG Event; ULONG Value; } USBFN_NOTIFICATION;
typedef struct
{
    WDFDEVICE Pdo;
    USBFN_NOTIFICATION Notifications[UFX_MAX_NOTIFICATIONS];
    ULONG NotificationHead;
    ULONG NotificationCount;
} UFX_INTERFACE, *PUFX_INTERFACE;
typedef struct
{
    ULONG InterfaceCount;
    UFX_INTERFACE Interfaces[1];
    KSPIN_LOCK Lock;
    BOOLEAN ChildrenCreated;
    BOOLEAN Active;
} UFX_DEVICE_CONTEXT, *PUFX_DEVICE_CONTEXT;
typedef struct { WDFQUEUE NotificationQueue; } UFX_PDO_CONTEXT, *PUFX_PDO_CONTEXT;

static UFX_DEVICE_CONTEXT Context;
static UFX_PDO_CONTEXT PdoContext;
static int PdoObject, RequestObject;
static int Locked, Queued, Completed, Requeued, RemoveInWindow;
static NTSTATUS CompletedStatus;
static USBFN_NOTIFICATION Delivered;

static VOID UfxRemoveChildren(PUFX_DEVICE_CONTEXT Context);

static void KeAcquireSpinLock(KSPIN_LOCK *Lock, PKIRQL Irql) { Locked++; }
static void KeReleaseSpinLock(KSPIN_LOCK *Lock, KIRQL Irql) { Locked--; }
static PUFX_PDO_CONTEXT UfxGetPdoContext(WDFDEVICE Device) { return &PdoContext; }
static NTSTATUS WdfPdoMarkMissing(WDFDEVICE Device) { return STATUS_SUCCESS; }

/* The UFX worker removes the children while the delivery has dropped the lock to take a request */
static NTSTATUS WdfIoQueueRetrieveNextRequest(WDFQUEUE Queue, WDFREQUEST *Request)
{
    if (!Queued)
        return STATUS_NO_MORE_ENTRIES;
    Queued--;
    *Request = &RequestObject;
    if (RemoveInWindow && !Locked)
    {
        RemoveInWindow = 0;
        UfxRemoveChildren(&Context);
    }
    return STATUS_SUCCESS;
}

static NTSTATUS WdfRequestRetrieveOutputBuffer(WDFREQUEST Request, size_t Size, PVOID *Buffer, size_t *Length)
{
    *Buffer = &Delivered;
    return STATUS_SUCCESS;
}

static void WdfRequestComplete(WDFREQUEST Request, NTSTATUS Status) { Completed++; CompletedStatus = Status; }
static NTSTATUS WdfRequestRequeue(WDFREQUEST Request) { Requeued++; Queued++; return STATUS_SUCCESS; }
'''

MAIN = r'''
static void Setup(void)
{
    memset(&Context, 0, sizeof(Context));
    Context.InterfaceCount = 1;
    Context.Interfaces[0].Pdo = &PdoObject;
    Context.Interfaces[0].Notifications[0].Event = 7;
    Context.Interfaces[0].NotificationCount = 1;
    Context.ChildrenCreated = TRUE;
    Context.Active = TRUE;
    Queued = 1;
    Completed = Requeued = RemoveInWindow = 0;
    memset(&Delivered, 0, sizeof(Delivered));
}

int main(void)
{
    int Checks = 0, Failures = 0;

#define CHECK(Ok, What) do { Checks++; if (!(Ok)) { Failures++; printf("FAIL %s\n", What); } } while (0)
    Setup();
    UfxDeliverNotifications(&Context, 0);
    CHECK(Completed == 1 && CompletedStatus == STATUS_SUCCESS && Delivered.Event == 7 &&
          Context.Interfaces[0].NotificationCount == 0 && Locked == 0,
          "a queued notification was not delivered to a waiting request");

    Setup();
    RemoveInWindow = 1;
    UfxDeliverNotifications(&Context, 0);
    CHECK(Context.Interfaces[0].NotificationCount == 0 && Completed == 0 && Requeued == 1 && Queued == 1 && Locked == 0,
          "children removed while a request was taken left the notification count wrapped and delivered a dropped notification");
    printf("checks: %d failures: %d\n", Checks, Failures);
    return Failures != 0;
}
'''


def function(source, name):
    signature = source.index('\n' + name + '(')
    start = source.rfind('\n\n', 0, signature) + 2
    return source[start:source.index('\n}\n', signature) + 3]


parser = argparse.ArgumentParser()
parser.add_argument('--root', required=True)
parser.add_argument('--cc', required=True)
options = parser.parse_args()
source = (pathlib.Path(options.root) / 'sdk/lib/drivers/wdf/cx/ufx01000.c').read_text(errors='replace').replace('\r\n', '\n')
code = PREFIX + function(source, 'UfxDeliverNotifications') + function(source, 'UfxRemoveChildren') + MAIN
with tempfile.TemporaryDirectory() as temp:
    path, binary = pathlib.Path(temp) / 'test.c', pathlib.Path(temp) / 'test'
    path.write_text(code)
    subprocess.run([options.cc, '-std=gnu11', '-w', '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
