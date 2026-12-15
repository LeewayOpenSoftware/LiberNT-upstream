# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that concurrent misses of the ARM64 PCI interrupt route cache each record their own route
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
import pathlib
import subprocess
import tempfile

PREFIX = r'''
#include <pthread.h>
#include <stdio.h>
#include <string.h>
typedef unsigned char UCHAR, BOOLEAN, *PUCHAR;
typedef unsigned short USHORT;
typedef unsigned int ULONG, *PULONG;
typedef int LONG;
#define TRUE 1
#define _In_
#define _Out_
#define FALSE 0
#define ReadAcquire(p) __atomic_load_n((p), __ATOMIC_ACQUIRE)
#define WriteRelease(p, v) __atomic_store_n((p), (v), __ATOMIC_RELEASE)
#define InterlockedCompareExchange(p, n, o) __sync_val_compare_and_swap((p), (o), (n))

static ULONG Route(USHORT Segment, UCHAR Bus, UCHAR Device, UCHAR Function, UCHAR Pin)
{
    return ((ULONG)Segment << 24) | ((ULONG)Bus << 16) | ((ULONG)Device << 8) | ((ULONG)Function << 4) | Pin;
}

/* The ACPI _PRT answer, slow enough that the callers reach the cache together */
static BOOLEAN HalpArm64PciRouteQueryCallback(USHORT Segment, UCHAR Bus, UCHAR Device, UCHAR Function,
                                              UCHAR Pin, PULONG Gsi, PUCHAR Polarity, PUCHAR Trigger)
{
    volatile int Spin;

    for (Spin = 0; Spin < 200; Spin++)
        ;
    *Gsi = Route(Segment, Bus, Device, Function, Pin);
    *Polarity = Device;
    *Trigger = Function;
    return TRUE;
}
'''

MAIN = r'''
#define THREADS 8
#define ROUNDS 400

static volatile int Arrived, Go;

static void *Caller(void *Context)
{
    UCHAR Device = (UCHAR)(size_t)Context;
    UCHAR Polarity, Trigger;
    ULONG Gsi = 0;

    __sync_fetch_and_add(&Arrived, 1);
    while (!__atomic_load_n(&Go, __ATOMIC_ACQUIRE))
        ;
    HalpArm64QueryPciRouteCached(0, 1, Device, 2, 1, &Gsi, &Polarity, &Trigger);
    return NULL;
}

/* THREADS functions miss at once; each route has to end up whole in a slot of its own */
static int Round(void)
{
    pthread_t Threads[THREADS];
    int Seen[THREADS + 1] = { 0 };
    int i;

    memset(HalpArm64PrtCache, 0, sizeof(HalpArm64PrtCache));
    HalpArm64PrtCacheCount = 0;
    Arrived = 0;
    Go = 0;
    for (i = 0; i < THREADS; i++)
        pthread_create(&Threads[i], NULL, Caller, (void *)(size_t)(i + 1));
    while (__atomic_load_n(&Arrived, __ATOMIC_ACQUIRE) < THREADS)
        ;
    __atomic_store_n(&Go, 1, __ATOMIC_RELEASE);
    for (i = 0; i < THREADS; i++)
        pthread_join(Threads[i], NULL);

    if (HalpArm64PrtCacheCount != THREADS)
        return 0;
    for (i = 0; i < THREADS; i++)
    {
        HALP_PRT_CACHE_ENTRY *Entry = &HalpArm64PrtCache[i];

        if (!Entry->Valid || !Entry->Found || Entry->Segment != 0 || Entry->Bus != 1 || Entry->Function != 2 ||
            Entry->Pin != 1 || Entry->Device < 1 || Entry->Device > THREADS || Seen[Entry->Device]++ ||
            Entry->Gsi != Route(0, 1, Entry->Device, 2, 1) || Entry->Polarity != Entry->Device || Entry->Trigger != 2)
            return 0;
    }
    return 1;
}

int main(void)
{
    int Bad = 0;
    int r;

    for (r = 0; r < ROUNDS; r++)
        Bad += !Round();
    if (Bad)
        printf("FAIL concurrent misses of %d functions did not each record their route in a slot of their own in %d of %d rounds\n",
               THREADS, Bad, ROUNDS);
    printf("checks: 1 failures: %d\n", Bad != 0);
    return Bad != 0;
}
'''


def cache(source):
    start = source.index('#define HALP_PRT_CACHE_MAX')
    signature = source.index('\nHalpArm64QueryPciRouteCached(', start)
    return source[start:source.index('\n}\n', signature) + 3]


parser = argparse.ArgumentParser()
parser.add_argument('--root', required=True)
parser.add_argument('--cc', required=True)
options = parser.parse_args()
source = (pathlib.Path(options.root) / 'ntos/hal/armcommon/halarm64.c').read_text(errors='replace').replace('\r\n', '\n')
code = PREFIX + cache(source) + MAIN
with tempfile.TemporaryDirectory() as temp:
    path, binary = pathlib.Path(temp) / 'test.c', pathlib.Path(temp) / 'test'
    path.write_text(code)
    subprocess.run([options.cc, '-std=gnu11', '-O2', '-w', '-pthread', '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
