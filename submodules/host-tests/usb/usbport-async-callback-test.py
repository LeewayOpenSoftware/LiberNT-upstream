# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that no miniport timer callback runs after the host controller is stopped or restarted
# COPYRIGHT:   Copyright 2026 LiberNT
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

PREFIX = r'''
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>
#define IN
#define NTAPI
#define VOID void
#define TRUE 1
#define FALSE 0
#define ASSERT(x) ((void)0)
#define DPRINT(...) ((void)0)
#define DPRINT_CORE(...) ((void)0)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS 0
#define STATUS_UNSUCCESSFUL ((NTSTATUS)0xC0000001)
#define STATUS_INSUFFICIENT_RESOURCES ((NTSTATUS)0xC000009A)
#define DISPATCH_LEVEL 2
#define IO_NO_INCREMENT 0
#define NonPagedPool 0
#define NotificationEvent 0
#define Executive 0
#define KernelMode 0
#define USB_PORT_TAG 0
#define USBPORT_FLAG_HC_STARTED 0x00000002
#define USBPORT_FLAG_INTERRUPT_ENABLED 0x00000020
#define USBPORT_MPFLAG_INTERRUPTS_ENABLED 0x00000001
#define USBPORT_MPFLAG_SUSPENDED 0x00000002
#define USBPORT_FLAG_HC_SUSPEND 0x00000100
#define USBPORT_TMFLAG_HC_SUSPENDED 0x00000002
#define USBPORT_TMFLAG_HC_RESUME 0x00000004
#define USBPORT_TMFLAG_RH_SUSPENDED 0x00000008
#define RtlZeroMemory(p, n) memset((p), 0, (n))
#define RtlCopyMemory(d, s, n) memcpy((d), (s), (n))
#define InterlockedOr(p, v) (*(p) |= (v))
#define InterlockedAnd(p, v) (*(p) &= (v))
typedef int NTSTATUS, BOOLEAN, LONG;
typedef unsigned int ULONG;
typedef unsigned long ULONG_PTR, SIZE_T, KSPIN_LOCK;
typedef unsigned char KIRQL;
typedef void *PVOID;
typedef union { struct { ULONG LowPart; LONG HighPart; }; long long QuadPart; } LARGE_INTEGER;
typedef struct { int Signaled; } KEVENT;
typedef struct _KDPC { void (*Routine)(struct _KDPC *, PVOID, PVOID, PVOID); PVOID Context; } KDPC, *PRKDPC;
typedef struct { struct { int Type; } Header; PRKDPC Dpc; } KTIMER;
typedef struct _DEVICE_OBJECT { PVOID DeviceExtension; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef void ASYNC_TIMER_CALLBACK(PVOID MiniPortExtension, PVOID CallBackContext);
typedef ULONG MPSTATUS;
typedef struct { ULONG_PTR StartVA; BOOLEAN IsChirpHandled; } USBPORT_RESOURCES, *PUSBPORT_RESOURCES;
typedef struct { void (*StopController)(PVOID, BOOLEAN); MPSTATUS (*StartController)(PVOID, PUSBPORT_RESOURCES);
                 MPSTATUS (*ResumeController)(PVOID); ULONG MiniPortExtensionSize, MiniPortResourcesSize; } USBPORT_REGISTRATION_PACKET, *PUSBPORT_REGISTRATION_PACKET;
typedef struct { USBPORT_REGISTRATION_PACKET Packet; } USBPORT_MINIPORT_INTERFACE, *PUSBPORT_MINIPORT_INTERFACE;
'''

EXTENSION = r'''
typedef struct _USBPORT_DEVICE_EXTENSION {
  struct { PDEVICE_OBJECT SelfDevice; } CommonExtension;
  PVOID MiniPortExt;
  ULONG Flags, MiniPortFlags, TimerFlags;
  KSPIN_LOCK TimerFlagsSpinLock;
  KTIMER TimerSoftInterrupt;
  PUSBPORT_MINIPORT_INTERFACE MiniPortInterface;
  USBPORT_RESOURCES UsbPortResources;
  struct { PVOID TtClearRundown; struct _USBPORT_ASYNC_CALLBACK_RUNDOWN *AsyncCallbackRundown; } Aux;
} USBPORT_DEVICE_EXTENSION, *PUSBPORT_DEVICE_EXTENSION;

static KTIMER *Armed[8];
static int ArmedCount, Stopped, LateCallbacks, Callbacks;

static PVOID ExAllocatePoolWithTag(int Type, size_t Size, ULONG Tag) { return calloc(1, Size); }
static void ExFreePoolWithTag(PVOID Block, ULONG Tag) { free(Block); }
static ULONG KeQueryTimeIncrement(void) { return 156250; }
static KIRQL KeGetCurrentIrql(void) { return DISPATCH_LEVEL; }
static void KeInitializeTimer(KTIMER *Timer) { Timer->Header.Type = 8; }
static void KeInitializeDpc(PRKDPC Dpc, void (*Routine)(PRKDPC, PVOID, PVOID, PVOID), PVOID Context) { Dpc->Routine = Routine; Dpc->Context = Context; }
static BOOLEAN KeSetTimer(KTIMER *Timer, LARGE_INTEGER Due, PRKDPC Dpc) { Timer->Dpc = Dpc; Armed[ArmedCount++] = Timer; return FALSE; }
static BOOLEAN KeCancelTimer(KTIMER *Timer) { return FALSE; }
static void KeInitializeSpinLock(KSPIN_LOCK *Lock) { *Lock = 0; }
static void KeAcquireSpinLock(KSPIN_LOCK *Lock, KIRQL *Old) { }
static void KeReleaseSpinLock(KSPIN_LOCK *Lock, KIRQL Old) { }
static void KeAcquireSpinLockAtDpcLevel(KSPIN_LOCK *Lock) { }
static void KeReleaseSpinLockFromDpcLevel(KSPIN_LOCK *Lock) { }
static void KeInitializeEvent(KEVENT *Event, int Type, BOOLEAN State) { Event->Signaled = State; }
static void KeClearEvent(KEVENT *Event) { Event->Signaled = 0; }
static LONG KeSetEvent(KEVENT *Event, int Boost, BOOLEAN Wait) { Event->Signaled = 1; return 0; }
static void FireTimers(void)
{
    while (ArmedCount)
    {
        KTIMER *Timer = Armed[--ArmedCount];
        Timer->Dpc->Routine(Timer->Dpc, Timer->Dpc->Context, NULL, NULL);
    }
}
static NTSTATUS KeWaitForSingleObject(PVOID Object, int Reason, int Mode, BOOLEAN Alertable, PVOID Timeout)
{
    if (!((KEVENT *)Object)->Signaled)
        FireTimers();
    return STATUS_SUCCESS;
}
static void KeFlushQueuedDpcs(void) { }
static void USBPORT_StopTtClearRundown(PUSBPORT_DEVICE_EXTENSION Fdo) { }
static void USBPORT_MiniportInterrupts(PDEVICE_OBJECT Fdo, BOOLEAN Enable) { }
static void USBPORT_StopControllerTimer(PUSBPORT_DEVICE_EXTENSION Fdo) { }
static void USBPORT_StopIsrDpcRundown(PUSBPORT_DEVICE_EXTENSION Fdo) { }
static NTSTATUS USBPORT_Wait(PDEVICE_OBJECT Fdo, ULONG Milliseconds) { return STATUS_SUCCESS; }
static void USBPORT_NukeAllEndpoints(PDEVICE_OBJECT Fdo) { }
static void USBPORT_StartIsrDpcRundown(PUSBPORT_DEVICE_EXTENSION Fdo) { }

/* The miniport keeps its register block in its extension; a restart zeroes the extension and maps it again */
typedef struct { volatile int *Registers; } MINIPORT;
static int Hardware;
static void StopController(PVOID MiniPort, BOOLEAN Suspend) { Stopped = 1; }
static MPSTATUS FailResume(PVOID MiniPort) { return 1; }
static MPSTATUS StartController(PVOID MiniPort, PUSBPORT_RESOURCES Resources)
{
    /* Starting takes long enough for a pending port timer to expire */
    FireTimers();
    ((MINIPORT *)MiniPort)->Registers = &Hardware;
    return 0;
}
static void PortResetDone(PVOID MiniPort, PVOID Context) { Callbacks++; if (Stopped) LateCallbacks++; }
static void PortResumeDone(PVOID MiniPort, PVOID Context) { Callbacks++; *((MINIPORT *)MiniPort)->Registers = 1; }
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

static PUSBPORT_DEVICE_EXTENSION StartedController(DEVICE_OBJECT *Device)
{
    static USBPORT_MINIPORT_INTERFACE Interface = { { StopController, StartController, FailResume, sizeof(MINIPORT), 64 } };
    PUSBPORT_DEVICE_EXTENSION Fdo = calloc(1, sizeof(USBPORT_DEVICE_EXTENSION) + sizeof(MINIPORT));

    Device->DeviceExtension = Fdo;
    Fdo->CommonExtension.SelfDevice = Device;
    Fdo->MiniPortExt = (char *)Fdo + sizeof(USBPORT_DEVICE_EXTENSION);
    Fdo->MiniPortInterface = &Interface;
    Fdo->UsbPortResources.StartVA = (ULONG_PTR)calloc(1, 64);
    Fdo->Flags = USBPORT_FLAG_HC_STARTED;
    ((MINIPORT *)Fdo->MiniPortExt)->Registers = &Hardware;
    START_CALLBACKS;
    return Fdo;
}

static int ResumeChild(void)
{
    DEVICE_OBJECT Device;
    PUSBPORT_DEVICE_EXTENSION Fdo = StartedController(&Device);
    ULONG Port = 1;

    Callbacks = 0;
    Fdo->Flags |= USBPORT_FLAG_HC_SUSPEND;
    Fdo->MiniPortFlags = USBPORT_MPFLAG_SUSPENDED;
    USBPORT_RequestAsyncCallback(Fdo->MiniPortExt, 20, &Port, sizeof(Port), PortResumeDone);
    USBPORT_ResumeController(&Device);
    FireTimers();
    return Callbacks == 1 && ((MINIPORT *)Fdo->MiniPortExt)->Registers == &Hardware ? 0 : 2;
}

int main(void)
{
    DEVICE_OBJECT Device;
    PUSBPORT_DEVICE_EXTENSION Fdo = StartedController(&Device);
    ULONG Port = 1;
    pid_t Pid;
    int Status;

    USBPORT_RequestAsyncCallback(Fdo->MiniPortExt, 50, &Port, sizeof(Port), PortResetDone);
    USBPORT_RequestAsyncCallback(Fdo->MiniPortExt, 10, &Port, sizeof(Port), PortResetDone);
    USBPORT_StopDevice(&Device);
    FireTimers();

    Check(Callbacks == 2, "a requested miniport callback never ran");
    Check(LateCallbacks == 0, "a miniport timer callback ran after the host controller was stopped");

    Pid = fork();
    if (!Pid)
        _exit(ResumeChild());
    waitpid(Pid, &Status, 0);
    Check(WIFEXITED(Status) && WEXITSTATUS(Status) == 0,
          "a miniport timer callback ran against the zeroed miniport extension while a failed resume restarted the controller");
    printf("checks: %d failures: %d\n", Checks, Failures);
    return Failures != 0;
}
'''


def function(source, name, required=True):
    match = re.search(r'(?ms)^' + re.escape(name) + r'\([^;{]*?\)\n(?:/\*.*?\*/\n)?\{', source)
    if not match and not required:
        return ''
    start = match.start()
    while re.fullmatch(r'[A-Za-z_][\w ]*', source[source.rfind('\n', 0, start - 1) + 1:start].strip()):
        start = source.rfind('\n', 0, start - 1) + 1
    return source[start:source.index('\n}', match.end()) + 2] + '\n'


def stop_slice(source):
    text = function(source, 'USBPORT_StopDevice')
    end = text.index('Packet->StopController(FdoExtension->MiniPortExt, FALSE);')
    end = text.index('}', end) + 1
    return text[:end] + '\n    return STATUS_SUCCESS;\n}\n'


parser = argparse.ArgumentParser()
parser.add_argument('--root', type=Path, required=True)
parser.add_argument('--cc', required=True)
options = parser.parse_args()
port = options.root / 'drivers/usb/usbport'
read = lambda name: (port / name).read_text(errors='replace').replace('\r\n', '\n')
header = read('usbport.h')
types = re.search(r'(?ms)^typedef struct _USBPORT_ASYNC_CALLBACK_DATA \{.*?\} USBPORT_ASYNC_CALLBACK_DATA, \*PUSBPORT_ASYNC_CALLBACK_DATA;\n', header).group(0)
rundown = re.search(r'(?ms)^typedef struct _USBPORT_ASYNC_CALLBACK_RUNDOWN \{.*?\} USBPORT_ASYNC_CALLBACK_RUNDOWN, \*PUSBPORT_ASYNC_CALLBACK_RUNDOWN;\n', header)
core = read('usbport.c')
start = function(core, 'USBPORT_StartAsyncCallbacks', False)
code = (PREFIX + types + (rundown.group(0) if rundown else '') + EXTENSION +
        function(core, 'USBPORT_AsyncTimerDpc') + function(core, 'USBPORT_RequestAsyncCallback') + start +
        function(core, 'USBPORT_DrainAsyncCallbacks', False) + function(core, 'USBPORT_AllowAsyncCallbacks', False) +
        function(core, 'USBPORT_StopAsyncCallbacks', False) + stop_slice(read('pnp.c')) +
        function(read('power.c'), 'USBPORT_ResumeController') +
        MAIN.replace('START_CALLBACKS', 'USBPORT_StartAsyncCallbacks(Fdo)' if start else '(void)0'))
with tempfile.TemporaryDirectory() as temp:
    path, binary = Path(temp) / 'test.c', Path(temp) / 'test'
    path.write_text(code)
    subprocess.run([options.cc, '-std=gnu11', '-w', '-Werror=implicit-function-declaration',
                    '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
