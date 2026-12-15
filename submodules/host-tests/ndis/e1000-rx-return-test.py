#!/usr/bin/env python3
# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Receive buffers returned on several processors at once keep the e1000e receive tail in order
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
from pathlib import Path
import re
import subprocess
import tempfile

parser = argparse.ArgumentParser()
parser.add_argument('--root', type=Path, required=True)
parser.add_argument('--cc', required=True)
args = parser.parse_args()
source = (args.root.resolve() / 'drivers/network/dd/e1000e/receive_ndis6.c').read_text(encoding='latin-1')
match = re.search(r'(?ms)^VOID\nNTAPI\nE1000ReturnNetBufferLists\(.*?^\}\n', source)
if not match:
    raise ValueError('Cannot locate E1000ReturnNetBufferLists')

fixture = r'''
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>

#define VOID void
#define NTAPI
#define _In_
#define TRUE 1
#define FALSE 0
#define UNREFERENCED_PARAMETER(p) ((void)(p))
typedef uint8_t BOOLEAN;
typedef uint32_t ULONG;
typedef int32_t LONG;
typedef void *NDIS_HANDLE;
typedef struct _MDL { int Unused; } MDL, *PMDL;
typedef struct _NET_BUFFER { PMDL MdlChain; } NET_BUFFER, *PNET_BUFFER;
typedef struct _NET_BUFFER_LIST { struct _NET_BUFFER_LIST *Next; PNET_BUFFER FirstNetBuffer; } NET_BUFFER_LIST, *PNET_BUFFER_LIST;
typedef pthread_mutex_t NDIS_SPIN_LOCK;
typedef struct { NDIS_SPIN_LOCK Lock; ULONG Tail; ULONG Count; ULONG CleanedCount; } E1000_RX_QUEUE, *PE1000_RX_QUEUE;
typedef struct { E1000_RX_QUEUE RxQueues[1]; } E1000_ADAPTER, *PE1000_ADAPTER;
#define NET_BUFFER_LIST_NEXT_NBL(n) ((n)->Next)
#define NET_BUFFER_LIST_FIRST_NB(n) ((n)->FirstNetBuffer)
#define NET_BUFFER_FIRST_MDL(b) ((b)->MdlChain)
#define NdisFreeMdl(m) ((void)(m))
#define NdisFreeNetBufferList(n) ((void)(n))
#define NdisAcquireSpinLock(l) pthread_mutex_lock(l)
#define NdisReleaseSpinLock(l) pthread_mutex_unlock(l)
#define KeMemoryBarrier() __atomic_thread_fence(__ATOMIC_SEQ_CST)
#define InterlockedExchange(p, v) __atomic_exchange_n((p), (v), __ATOMIC_SEQ_CST)
#define E1000_RX_BUFFER_WRITE 16
#define E1000_REG_RDT 0x2818

/* The receive tail register: writes reach it one at a time, after a PCIe round trip */
static pthread_mutex_t RegisterLock = PTHREAD_MUTEX_INITIALIZER;
static ULONG Rdt;
static long Backward;
static void WriteRegister(ULONG Reg, ULONG Value)
{
    volatile int Spin;
    for (Spin = 0; Spin < 200; Spin++);
    pthread_mutex_lock(&RegisterLock);
    if (Reg == E1000_REG_RDT)
    {
        if (Value < Rdt)
            Backward++;
        Rdt = Value;
    }
    pthread_mutex_unlock(&RegisterLock);
}
#define E1000_WRITE_REG(Adapter, Reg, Value) ((void)(Adapter), WriteRegister((Reg), (Value)))
'''

harness = r'''
#define THREADS 4
#define PER_THREAD 300000
static E1000_ADAPTER Adapter;
static int Ready, Stop;
static long Returned[THREADS];

static void *Returner(void *Context)
{
    long Index = (long)(intptr_t)Context;
    MDL Mdl;
    NET_BUFFER Nb = { &Mdl };
    NET_BUFFER_LIST Nbl = { NULL, &Nb };
    __atomic_add_fetch(&Ready, 1, __ATOMIC_SEQ_CST);
    while (__atomic_load_n(&Ready, __ATOMIC_SEQ_CST) < THREADS);
    while (!__atomic_load_n(&Stop, __ATOMIC_SEQ_CST) && Returned[Index] < PER_THREAD)
    {
        E1000ReturnNetBufferLists(&Adapter, &Nbl, 0);
        Returned[Index]++;
    }
    return NULL;
}

int main(void)
{
    pthread_t Threads[THREADS];
    long Total = 0;
    long i;
    int Failures = 0;
    struct timespec Start, Now;

    pthread_mutex_init(&Adapter.RxQueues[0].Lock, NULL);
    Adapter.RxQueues[0].Count = 1u << 24;
    for (i = 0; i < THREADS; i++)
        pthread_create(&Threads[i], NULL, Returner, (void *)(intptr_t)i);
    clock_gettime(CLOCK_MONOTONIC, &Start);
    do
    {
        struct timespec Pause = { 0, 10000000 };
        nanosleep(&Pause, NULL);
        clock_gettime(CLOCK_MONOTONIC, &Now);
    } while (Now.tv_sec - Start.tv_sec < 2 && __atomic_load_n(&Ready, __ATOMIC_SEQ_CST) >= 0 &&
             !(Returned[0] >= PER_THREAD && Returned[1] >= PER_THREAD && Returned[2] >= PER_THREAD && Returned[3] >= PER_THREAD));
    __atomic_store_n(&Stop, 1, __ATOMIC_SEQ_CST);
    for (i = 0; i < THREADS; i++)
    {
        pthread_join(Threads[i], NULL);
        Total += Returned[i];
    }

    if (Adapter.RxQueues[0].Tail != (ULONG)Total)
    {
        printf("fail every returned buffer advances the software tail: tail %lu, %ld returned\n",
               (unsigned long)Adapter.RxQueues[0].Tail, Total);
        Failures++;
    }
    else
        printf("ok   every returned buffer advances the software tail (%ld returned)\n", Total);

    if (Backward)
    {
        printf("fail RDT never moves back to an older tail: %ld writes moved it back\n", Backward);
        Failures++;
    }
    else
        printf("ok   RDT never moves back to an older tail\n");

    if (Adapter.RxQueues[0].Tail - Rdt != Adapter.RxQueues[0].CleanedCount)
    {
        printf("fail the buffers not yet given to the hardware are the ones counted: tail %lu, RDT %lu, counted %lu\n",
               (unsigned long)Adapter.RxQueues[0].Tail, (unsigned long)Rdt, (unsigned long)Adapter.RxQueues[0].CleanedCount);
        Failures++;
    }
    else
        printf("ok   the buffers not yet given to the hardware are the ones counted\n");

    printf("checks: 3 failures: %d\n", Failures);
    return Failures != 0;
}
'''

with tempfile.TemporaryDirectory() as work:
    work = Path(work)
    (work / 'test.c').write_text('\n'.join([fixture, match.group(0), harness]))
    subprocess.run([args.cc, '-O2', '-pthread', '-w', str(work / 'test.c'), '-o', str(work / 'test')], check=True)
    result = subprocess.run([str(work / 'test')])
raise SystemExit(result.returncode)
