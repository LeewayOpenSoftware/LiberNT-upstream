# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     A2DP shutdown frees its pending events while a late read completion still queues one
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
#include <stdlib.h>
#include <string.h>
#define _In_
#define _In_reads_bytes_opt_(n)
#define VOID void
#define TRUE 1
#define FALSE 0
#define ANYSIZE_ARRAY 1
#define FIELD_OFFSET(t, f) offsetof(t, f)
#define CONTAINING_RECORD(p, t, f) ((t *)((char *)(p) - offsetof(t, f)))
#define RtlCopyMemory memcpy
typedef void *PVOID, *PKTHREAD, *PIRP, *L2CAP_CHANNEL_HANDLE;
typedef uint8_t BOOLEAN, UCHAR, KIRQL;
typedef uint32_t ULONG;
typedef int32_t LONG, NTSTATUS;
typedef int64_t LONGLONG;
typedef union { LONGLONG QuadPart; } LARGE_INTEGER;
typedef pthread_mutex_t KSPIN_LOCK;
typedef int KEVENT;
#define STATUS_TIMEOUT ((NTSTATUS)0x00000102)
#define IO_NO_INCREMENT 0
#define NonPagedPool 0
#define BTHA2DP_TAG 0
#define Executive 0
#define KernelMode 0
#define A2DP_READS 2
#define A2DP_SENDS 2
#define A2DP_STATE_IDLE 0
#define AVDTP_MESSAGE_COMMAND 0
#define AVDTP_CLOSE 8
typedef struct _LIST_ENTRY { struct _LIST_ENTRY *Flink, *Blink; } LIST_ENTRY, *PLIST_ENTRY;
static void InitializeListHead(PLIST_ENTRY h) { h->Flink = h->Blink = h; }
static int IsListEmpty(PLIST_ENTRY h) { return h->Flink == h; }
static void Pause(void) { volatile int Spin; for (Spin = 0; Spin < 40; Spin++); }
/* The shutdown stops inside its removal of the last event until the late completion has queued its
 * event or waits for the lock the shutdown holds */
static PLIST_ENTRY Watched;
static __thread int IsShutdownThread;
static volatile int InWindow, Inserted, Blocked;
static void InsertTailList(PLIST_ENTRY h, PLIST_ENTRY e)
{
    PLIST_ENTRY Last = h->Blink;
    e->Flink = h; e->Blink = Last; Pause(); Last->Flink = e; h->Blink = e;
    if (h == Watched)
        __atomic_store_n(&Inserted, 1, __ATOMIC_SEQ_CST);
}
static PLIST_ENTRY RemoveHeadList(PLIST_ENTRY h)
{
    PLIST_ENTRY e = h->Flink, n = e->Flink;
    long Spin;
    if (IsShutdownThread && h == Watched && n == h)
    {
        __atomic_store_n(&InWindow, 1, __ATOMIC_SEQ_CST);
        for (Spin = 0; Spin < 2000000000L && !__atomic_load_n(&Inserted, __ATOMIC_SEQ_CST) &&
                       !__atomic_load_n(&Blocked, __ATOMIC_SEQ_CST); Spin++);
    }
    Pause(); h->Flink = n; n->Blink = h;
    return e;
}
static void AcquireLock(KSPIN_LOCK *Lock)
{
    if (pthread_mutex_trylock(Lock))
    {
        __atomic_store_n(&Blocked, 1, __ATOMIC_SEQ_CST);
        pthread_mutex_lock(Lock);
    }
}
#define KeAcquireSpinLock(l, o) (AcquireLock(l), *(o) = 0)
#define KeReleaseSpinLock(l, o) pthread_mutex_unlock(l)
#define KeSetEvent(e, i, w) ((void)(e))
#define KeClearEvent(e) ((void)(e))
#define KeWaitForSingleObject(o, r, m, a, t) STATUS_TIMEOUT
#define ObDereferenceObject(o) ((void)(o))
#define ExUnregisterCallback(r) ((void)(r))
#define IoCancelIrp(i) ((void)(i))
#define IoFreeIrp(i) ((void)(i))
typedef struct _A2DP_EVENT { LIST_ENTRY Link; ULONG Type; L2CAP_CHANNEL_HANDLE Handle; ULONG Length; UCHAR Data[ANYSIZE_ARRAY]; } A2DP_EVENT, *PA2DP_EVENT;
typedef struct { PIRP Irp; } A2DP_TRANSFER;
typedef struct _A2DP_CONTEXT {
    struct { struct { PVOID Context; void (*InterfaceDereference)(PVOID); } Interface; } Profile;
    BOOLEAN HaveProfile;
    KSPIN_LOCK Lock;
    LIST_ENTRY Events;
    KEVENT Wake;
    PKTHREAD Thread;
    volatile BOOLEAN Stopping;
    BOOLEAN Shutdown;
    volatile LONG IoOutstanding;
    KEVENT IoDrained;
    L2CAP_CHANNEL_HANDLE Signaling;
    A2DP_TRANSFER Reads[A2DP_READS];
    A2DP_TRANSFER Sends[A2DP_SENDS];
    UCHAR NextLabel, State, RemoteSeid;
    PVOID VolumeStateRegistration, VolumeStateCallback, VolumeSetCallback;
} A2DP_CONTEXT, *PA2DP_CONTEXT;

/* Events come from a pool that is never given back, so a write into a freed one can be seen */
#define POOL 64
typedef struct { A2DP_EVENT Event; UCHAR Spare[16]; int Freed; } SLOT;
static SLOT Slots[POOL];
static int NextSlot;
static pthread_mutex_t PoolLock = PTHREAD_MUTEX_INITIALIZER;
static PVOID ExAllocatePoolWithTag(int Type, size_t Size, ULONG Tag)
{
    SLOT *Slot = NULL;
    (void)Type; (void)Size; (void)Tag;
    pthread_mutex_lock(&PoolLock);
    if (NextSlot < POOL)
        Slot = &Slots[NextSlot++];
    pthread_mutex_unlock(&PoolLock);
    if (!Slot)
        return NULL;
    memset(Slot, 0, sizeof(*Slot));
    return &Slot->Event;
}
static VOID ExFreePoolWithTag(PVOID P, ULONG Tag)
{
    SLOT *Slot = (SLOT *)P;
    (void)Tag;
    Slot->Freed++;
    Slot->Event.Link.Flink = Slot->Event.Link.Blink = (PLIST_ENTRY)(uintptr_t)0xF4EE;
}
static void A2dpSendSignal(PA2DP_CONTEXT C, UCHAR L, UCHAR T, UCHAR S, const UCHAR *P, ULONG N) { (void)C; (void)L; (void)T; (void)S; (void)P; (void)N; }
static void A2dpDisconnect(PA2DP_CONTEXT C) { (void)C; }
static void A2dpUnregister(PA2DP_CONTEXT C) { (void)C; }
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

static A2DP_CONTEXT Context;

/* The device stops: A2dpShutdown gives up waiting for a read that has not completed */
static void *Shutdown(void *Unused)
{
    long Round;
    (void)Unused;
    IsShutdownThread = 1;
    for (Round = 0; Round < ROUNDS; Round++)
    {
        Wait(&Start);
        A2dpShutdown(&Context);
        Wait(&Done);
    }
    return NULL;
}

/* The read completes late and queues its data as an event */
static void *Complete(void *Unused)
{
    UCHAR Data[4] = { 1, 2, 3, 4 };
    long Round;
    (void)Unused;
    for (Round = 0; Round < ROUNDS; Round++)
    {
        long Spin;
        Wait(&Start);
        for (Spin = 0; Spin < 2000000000L && !__atomic_load_n(&InWindow, __ATOMIC_SEQ_CST); Spin++);
        A2dpQueueEvent(&Context, 0, NULL, Data, sizeof(Data));
        Wait(&Done);
    }
    return NULL;
}

int main(void)
{
    pthread_t A, B;
    long Round, Corrupt = 0, Lost = 0, DoubleFree = 0;
    pthread_mutex_init(&Context.Lock, NULL);
    pthread_create(&A, NULL, Shutdown, NULL);
    pthread_create(&B, NULL, Complete, NULL);
    for (Round = 0; Round < ROUNDS; Round++)
    {
        int i, Allocated, OnList = 0;
        PLIST_ENTRY Entry;
        NextSlot = 0;
        InitializeListHead(&Context.Events);
        Context.Shutdown = FALSE;
        Context.IoOutstanding = 1;
        A2dpQueueEvent(&Context, 0, NULL, NULL, 0);
        A2dpQueueEvent(&Context, 0, NULL, NULL, 0);
        Watched = &Context.Events;
        InWindow = Inserted = Blocked = 0;
        Wait(&Start);
        Wait(&Done);
        Allocated = NextSlot;
        for (Entry = Context.Events.Flink; Entry != &Context.Events && OnList <= POOL; Entry = Entry->Flink)
        {
            if ((uintptr_t)Entry == 0xF4EE || Entry->Flink->Blink != Entry)
            {
                Corrupt++;
                break;
            }
            OnList++;
        }
        if (Context.Events.Blink->Flink != &Context.Events)
            Corrupt++;
        for (i = 0; i < Allocated; i++)
        {
            if (Slots[i].Freed > 1)
                DoubleFree++;
            if (Slots[i].Freed && (uintptr_t)Slots[i].Event.Link.Flink != 0xF4EE)
                Corrupt++;
        }
        {
            int Freed = 0;
            for (i = 0; i < Allocated; i++)
                Freed += Slots[i].Freed != 0;
            if (Freed + OnList != Allocated)
                Lost++;
        }
    }
    pthread_join(A, NULL);
    pthread_join(B, NULL);
    printf("%ld %ld %ld\n", Corrupt, Lost, DoubleFree);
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

a2dp = (options.root / 'drivers/bluetooth/btha2dp/a2dp.c').read_text(encoding='latin-1')
source = '\n'.join([
    PREFIX,
    function(a2dp, 'static\nVOID', 'A2dpQueueEvent'),
    function(a2dp, 'VOID', 'A2dpShutdown'),
    MAIN])

with tempfile.TemporaryDirectory() as work:
    work = Path(work)
    (work / 'events.c').write_text(source)
    subprocess.run([options.cc, '-O2', '-pthread', '-w', str(work / 'events.c'), '-o', str(work / 'events')], check=True)
    corrupt, lost, double = [int(x) for x in subprocess.run([str(work / 'events')], check=True, capture_output=True, text=True).stdout.split()]

checks = 3
failures = 0
for bad, text in ((corrupt, 'the event list stays linked and no freed event is written: %d corrupted rounds' % corrupt),
                  (lost, 'every queued event is freed or still on the list: %d rounds lost one' % lost),
                  (double, 'no event is freed twice: %d double frees' % double)):
    if bad:
        failures += 1
        print('fail ' + text)
    else:
        print('ok   ' + text.split(':')[0])
print('checks: %d failures: %d' % (checks, failures))
raise SystemExit(1 if failures else 0)
