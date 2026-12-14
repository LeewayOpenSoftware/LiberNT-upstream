# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that the DirectMusic UART stream plays a package event without taking its lock twice
# COPYRIGHT:   Copyright 2026 LiberNT
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

PREFIX = r'''
#include <csetjmp>
#include <cstdio>
#include <cstring>
#define ASSERT(x)
#define DPRINT(...)
#define STATUS_SUCCESS 0
#define TRUE 1
#define FALSE 0
#define DISPATCH_LEVEL 2
#define kOneMillisec (10 * 1000)
#define DMUS_KEF_PACKAGE_EVENT 0x0002
#define PACKAGE_EVT(evt) ((evt)->usFlags & DMUS_KEF_PACKAGE_EVENT)
typedef int NTSTATUS, BOOL;
typedef unsigned int ULONG, *PULONG;
typedef unsigned short USHORT;
typedef unsigned char BYTE, *PBYTE;
typedef long long LONGLONG;
typedef unsigned long long ULONGLONG;
typedef void *PVOID;
typedef union { LONGLONG QuadPart; } LARGE_INTEGER;
typedef struct { int Unused; } KTIMER, KDPC;
typedef int KSPIN_LOCK;
typedef struct _DMUS_KERNEL_EVENT
{
    BYTE bReserved, cbStruct;
    USHORT cbEvent, usChannelGroup, usFlags;
    LONGLONG ullPresTime100ns;
    ULONGLONG ullBytePosition;
    struct _DMUS_KERNEL_EVENT *pNextEvt;
    union { BYTE abData[sizeof(PBYTE)]; PBYTE pbData; struct _DMUS_KERNEL_EVENT *pPackageEvt; } uData;
} DMUS_KERNEL_EVENT, *PDMUS_KERNEL_EVENT;

static jmp_buf Stuck;
static int TakenTwice, Returned;
static BYTE Played[64];
static ULONG PlayedLength;

static int KeGetCurrentIrql() { return DISPATCH_LEVEL; }
static void KeAcquireSpinLockAtDpcLevel(KSPIN_LOCK *Lock)
{
    if (*Lock)
    {
        TakenTwice++;
        longjmp(Stuck, 1);
    }
    *Lock = 1;
}
static void KeReleaseSpinLockFromDpcLevel(KSPIN_LOCK *Lock) { *Lock = 0; }
static NTSTATUS KeSetTimer(KTIMER *Timer, LARGE_INTEGER Due, KDPC *Dpc) { return 0; }

struct ALLOCATOR_MXF
{
    NTSTATUS PutMessage(PDMUS_KERNEL_EVENT Event) { Returned++; return 0; }
};

class CMiniportDMusUARTStream
{
public:
    BOOL m_fCapture;
    ALLOCATOR_MXF *m_AllocatorMXF;
    PDMUS_KERNEL_EVENT m_DMKEvtQueue;
    ULONG m_NumberOfRetries;
    ULONG m_DMKEvtOffset;
    KDPC m_Dpc;
    KTIMER m_TimerEvent;
    BOOL m_TimerQueued;
    KSPIN_LOCK m_DpcSpinLock;

    NTSTATUS SourceEvtsToPort() { return 0; }
    NTSTATUS ConsumeEvents();
    NTSTATUS PutMessageLocked(PDMUS_KERNEL_EVENT pDMKEvt);
    NTSTATUS Write(PVOID Buffer, ULONG Length, PULONG Written)
    {
        memcpy(Played + PlayedLength, Buffer, Length);
        PlayedLength += Length;
        *Written = Length;
        return STATUS_SUCCESS;
    }
};
'''

MAIN = r'''
static int Checks, Failures;
static void Check(int Ok, const char *What)
{
    Checks++;
    if (!Ok)
    {
        Failures++;
        printf("FAIL %s\n", What);
    }
}

static void Short(DMUS_KERNEL_EVENT *Event, BYTE A, BYTE B, BYTE C, DMUS_KERNEL_EVENT *Next)
{
    memset(Event, 0, sizeof(*Event));
    Event->cbEvent = 3;
    Event->uData.abData[0] = A;
    Event->uData.abData[1] = B;
    Event->uData.abData[2] = C;
    Event->pNextEvt = Next;
}

int main()
{
    static const BYTE Expected[] = { 0x90, 0x3C, 0x7F, 0xB0, 0x07, 0x64, 0x90, 0x40, 0x7F, 0x80, 0x40, 0x00 };
    DMUS_KERNEL_EVENT First, Package, Last, Inner1, Inner2;
    ALLOCATOR_MXF Allocator;
    CMiniportDMusUARTStream Stream;

    Short(&Inner2, 0x80, 0x40, 0x00, NULL);
    Short(&Inner1, 0x90, 0x40, 0x7F, &Inner2);
    Short(&Last, 0xB0, 0x07, 0x64, NULL);
    memset(&Package, 0, sizeof(Package));
    Package.cbEvent = 2 * sizeof(PBYTE);
    Package.usFlags = DMUS_KEF_PACKAGE_EVENT;
    Package.uData.pPackageEvt = &Inner1;
    Package.pNextEvt = &Last;
    Short(&First, 0x90, 0x3C, 0x7F, &Package);

    memset(&Stream, 0, sizeof(Stream));
    Stream.m_AllocatorMXF = &Allocator;
    Stream.m_DMKEvtQueue = &First;
    if (!setjmp(Stuck))
        Stream.ConsumeEvents();

    Check(TakenTwice == 0, "the stream lock was taken again by the processor that holds it");
    Check(PlayedLength == sizeof(Expected) && !memcmp(Played, Expected, sizeof(Expected)),
          "the events of the queue and of the package were not all played in order");
    Check(Returned == 5 && Stream.m_DMKEvtQueue == NULL, "not every event went back to the allocator");
    printf("checks: %d failures: %d\n", Checks, Failures);
    return Failures != 0;
}
'''


def method(source, name):
    match = re.search(r'(?m)^NTSTATUS CMiniportDMusUARTStream::' + name + r'\([^;{]*?\)\n\{', source)
    return source[match.start():source.index('\n}\n', match.end()) + 2] + '\n'


parser = argparse.ArgumentParser()
parser.add_argument('--root', type=Path, required=True)
parser.add_argument('--cxx', required=True)
options = parser.parse_args()
source = (options.root / 'drivers/wdm/audio/backpln/portcls/miniport_dmus.cpp').read_text(errors='replace').replace('\r\n', '\n')
code = PREFIX + method(source, 'PutMessageLocked') + method(source, 'ConsumeEvents') + MAIN
with tempfile.TemporaryDirectory() as temp:
    path, binary = Path(temp) / 'test.cpp', Path(temp) / 'test'
    path.write_text(code)
    subprocess.run([options.cxx, '-std=gnu++17', '-w', '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
