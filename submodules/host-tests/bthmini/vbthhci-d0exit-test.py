# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     The virtual HCI leaves D0 while a write still pumps packets to its ready queues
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
#include <unistd.h>
#define _In_
#define NTAPI
#define VOID void
#define TRUE 1
#define FALSE 0
#define ANYSIZE_ARRAY 1
#define UNREFERENCED_PARAMETER(p) ((void)(p))
#define CONTAINING_RECORD(p, t, f) ((t *)((char *)(p) - offsetof(t, f)))
#define STATUS_SUCCESS ((NTSTATUS)0)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
typedef void *PVOID, *WDFDEVICE, *WDFTIMER, *WDFQUEUE, *WDFREQUEST, *WDFMEMORY;
typedef uint8_t BOOLEAN, UCHAR, KIRQL;
typedef uint32_t ULONG;
typedef int32_t NTSTATUS;
typedef uint64_t ULONGLONG;
typedef int WDF_POWER_DEVICE_STATE;
typedef pthread_mutex_t KSPIN_LOCK;
typedef struct _LIST_ENTRY { struct _LIST_ENTRY *Flink, *Blink; } LIST_ENTRY, *PLIST_ENTRY;
static void InitializeListHead(PLIST_ENTRY h) { h->Flink = h->Blink = h; }
static int IsListEmpty(PLIST_ENTRY h) { return h->Flink == h; }
static void Pause(void) { volatile int Spin; for (Spin = 0; Spin < 40; Spin++); }
static void InsertTailList(PLIST_ENTRY h, PLIST_ENTRY e)
{
    PLIST_ENTRY Last = h->Blink;
    e->Flink = h; e->Blink = Last; Pause(); Last->Flink = e; h->Blink = e;
}
static PLIST_ENTRY RemoveHeadList(PLIST_ENTRY h)
{
    PLIST_ENTRY e = h->Flink, n = e->Flink;
    Pause(); h->Flink = n; n->Blink = h;
    return e;
}
static void RemoveEntryList(PLIST_ENTRY e)
{
    PLIST_ENTRY b = e->Blink, f = e->Flink;
    b->Flink = f; f->Blink = b;
}
#define KeAcquireSpinLock(l, o) (pthread_mutex_lock(l), *(o) = 0)
#define KeReleaseSpinLock(l, o) pthread_mutex_unlock(l)
#define WdfTimerStop(t, w) ((void)(t))
#define WdfTimerStart(t, d) ((void)(t))
#define WDF_REL_TIMEOUT_IN_MS(m) (m)
#define WdfIoQueueRetrieveNextRequest(q, r) ((NTSTATUS)0xC0000001)
#define VBTH_TAG 0
#define VBTH_TAG_NONE 0
#define VBTH_MAX_QUEUED 128
typedef enum { VBthKindEvent, VBthKindAcl, VBthKinds } VBTH_KIND;
typedef struct _VBTH_PACKET { LIST_ENTRY Link; ULONGLONG Due; VBTH_KIND Kind; ULONG Tag; ULONG Length; UCHAR Data[ANYSIZE_ARRAY]; } VBTH_PACKET, *PVBTH_PACKET;
typedef struct _VBTH_DEVICE {
    WDFTIMER Timer;
    KSPIN_LOCK Lock;
    LIST_ENTRY Pending;
    LIST_ENTRY Ready[VBthKinds];
    ULONG ReadyCount[VBthKinds];
    WDFQUEUE Queue[VBthKinds];
    BOOLEAN Delivering[VBthKinds];
    BOOLEAN Running;
} VBTH_DEVICE, *PVBTH_DEVICE;
static VBTH_DEVICE TheDevice;
static PVBTH_DEVICE VBthGetDevice(WDFDEVICE Device) { (void)Device; return &TheDevice; }
static ULONGLONG VBthNowMs(void) { return 1000; }
static VOID VBthCancelTagged(PVBTH_DEVICE D, ULONG T) { (void)D; (void)T; }

/* Packets come from a pool that is never given back, so a write into a freed one can be seen */
#define POOL 32
typedef struct { VBTH_PACKET Packet; int Freed; } SLOT;
static SLOT Slots[POOL];
static VOID ExFreePoolWithTag(PVOID P, ULONG Tag)
{
    SLOT *Slot = (SLOT *)P;
    (void)Tag;
    Slot->Freed++;
    Slot->Packet.Link.Flink = Slot->Packet.Link.Blink = (PLIST_ENTRY)(uintptr_t)0xF4EE;
}
#define WdfRequestRetrieveOutputMemory(r, m) ((NTSTATUS)0xC0000001)
#define WdfRequestComplete(r, s) ((void)(r))
#define WdfRequestCompleteWithInformation(r, s, i) ((void)(r))
#define WdfMemoryGetBuffer(m, s) ((PVOID)0)
#define FIELD_OFFSET(t, f) offsetof(t, f)
#define RtlCopyMemory memcpy
enum { HciPacketCommand = 1, HciPacketAclData = 2, HciPacketEvent = 4 };
typedef struct { ULONG DataLen; UCHAR Type; UCHAR Data[1]; } BTHX_HCI_READ_WRITE_CONTEXT, *PBTHX_HCI_READ_WRITE_CONTEXT;
"""

MAIN = r"""
#define ROUNDS 100000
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

/* The radio leaves D0 */
static void *Exit(void *Unused)
{
    long Round;
    (void)Unused;
    for (Round = 0; Round < ROUNDS; Round++)
    {
        Wait(&Start);
        VBthEvtD0Exit(NULL, 0);
        Wait(&Done);
    }
    return NULL;
}

/* A write that passed the Running check pumps its scheduled packets */
static void *Write(void *Unused)
{
    long Round;
    (void)Unused;
    for (Round = 0; Round < ROUNDS; Round++)
    {
        Wait(&Start);
        VBthPump(&TheDevice);
        Wait(&Done);
    }
    return NULL;
}

/* A broken queue can make a round spin for ever: report it and stop */
static volatile long Progress, Corrupt, Lost, DoubleFree;
static void *Watchdog(void *Unused)
{
    long Last = -1;
    (void)Unused;
    for (;;)
    {
        struct timespec Second = { 2, 0 };
        nanosleep(&Second, NULL);
        if (Progress == Last)
        {
            printf("%ld %ld %ld 1\n", Corrupt, Lost, DoubleFree);
            fflush(stdout);
            _exit(0);
        }
        Last = Progress;
    }
    return NULL;
}

int main(void)
{
    pthread_t A, B, W;
    long Round;
    pthread_mutex_init(&TheDevice.Lock, NULL);
    pthread_create(&A, NULL, Exit, NULL);
    pthread_create(&B, NULL, Write, NULL);
    pthread_create(&W, NULL, Watchdog, NULL);
    for (Round = 0; Round < ROUNDS; Round++, Progress++)
    {
        int i, Kind, OnList = 0, Freed = 0;
        memset(Slots, 0, sizeof(Slots));
        InitializeListHead(&TheDevice.Pending);
        for (Kind = 0; Kind < VBthKinds; Kind++)
        {
            InitializeListHead(&TheDevice.Ready[Kind]);
            TheDevice.ReadyCount[Kind] = 0;
        }
        for (i = 0; i < 8; i++)
        {
            Slots[i].Packet.Kind = (VBTH_KIND)(i & 1);
            if (i < 4)
            {
                InsertTailList(&TheDevice.Ready[i & 1], &Slots[i].Packet.Link);
                TheDevice.ReadyCount[i & 1]++;
            }
            else
                InsertTailList(&TheDevice.Pending, &Slots[i].Packet.Link);
        }
        TheDevice.Running = TRUE;
        Wait(&Start);
        Wait(&Done);
        for (Kind = 0; Kind < VBthKinds; Kind++)
        {
            PLIST_ENTRY Entry;
            int Count = 0;
            for (Entry = TheDevice.Ready[Kind].Flink; Entry != &TheDevice.Ready[Kind] && Count <= POOL; Entry = Entry->Flink, Count++)
            {
                if ((uintptr_t)Entry == 0xF4EE || Entry->Flink->Blink != Entry)
                {
                    Corrupt++;
                    break;
                }
            }
            if (TheDevice.Ready[Kind].Blink->Flink != &TheDevice.Ready[Kind])
                Corrupt++;
            OnList += Count;
        }
        for (i = 0; i < 8; i++)
        {
            if (Slots[i].Freed > 1)
                DoubleFree++;
            if (Slots[i].Freed && (uintptr_t)Slots[i].Packet.Link.Flink != 0xF4EE)
                Corrupt++;
            Freed += Slots[i].Freed != 0;
        }
        if (Freed + OnList != 8 || !IsListEmpty(&TheDevice.Pending))
            Lost++;
    }
    pthread_join(A, NULL);
    pthread_join(B, NULL);
    printf("%ld %ld %ld 0\n", Corrupt, Lost, DoubleFree);
    return 0;
}
"""


def function(text, returns, name):
    match = re.search(r'(?ms)^%s\n%s\(.*?^\}\n' % (returns, name), text)
    if not match:
        raise RuntimeError('%s not found' % name)
    return match.group(0)


parser = argparse.ArgumentParser()
parser.add_argument('--root', required=True, type=Path)
parser.add_argument('--cc', required=True)
options = parser.parse_args()

vbthhci = (options.root / 'drivers/bluetooth/vbthhci/vbthhci.c').read_text(encoding='latin-1')
source = '\n'.join([
    PREFIX,
    function(vbthhci, 'static\nVOID', 'VBthDeliver'),
    function(vbthhci, 'static\nVOID', 'VBthPump'),
    function(vbthhci, 'static\nNTSTATUS\nNTAPI', 'VBthEvtD0Exit'),
    MAIN])

with tempfile.TemporaryDirectory() as work:
    work = Path(work)
    (work / 'd0exit.c').write_text(source)
    subprocess.run([options.cc, '-O2', '-pthread', '-w', str(work / 'd0exit.c'), '-o', str(work / 'd0exit')], check=True)
    corrupt, lost, double, hung = [int(x) for x in subprocess.run([str(work / 'd0exit')], check=True, capture_output=True, text=True).stdout.split()]

checks = 4
failures = 0
for bad, text in ((hung, 'every round finishes: a round hung on a broken queue'),
                  (corrupt, 'the ready queues stay linked and no freed packet is written: %d corrupted rounds' % corrupt),
                  (lost, 'every packet is freed or still queued: %d rounds lost one' % lost),
                  (double, 'no packet is freed twice: %d double frees' % double)):
    if bad:
        failures += 1
        print('fail ' + text)
    else:
        print('ok   ' + text.split(':')[0])
print('checks: %d failures: %d' % (checks, failures))
raise SystemExit(1 if failures else 0)
