# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Updates of the USB port controller flags from two threads lose no bit
# COPYRIGHT:   Copyright 2026 LiberNT
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

PREFIX = r"""
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>
#define IN
#define NTAPI
#define USB_BUSIFFN
#define VOID void
#define TRUE 1
#define FALSE 0
#define STATUS_SUCCESS 0
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define REG_DWORD 4
#define DPRINT(...) ((void)0)
#define DPRINT_INT(...) ((void)0)
typedef void *PVOID;
typedef uint8_t BOOLEAN, KIRQL;
typedef uint32_t ULONG;
typedef int32_t LONG, NTSTATUS;
typedef pthread_mutex_t KSPIN_LOCK;
#define InterlockedOr(p, v) __atomic_fetch_or((p), (LONG)(v), __ATOMIC_SEQ_CST)
#define InterlockedAnd(p, v) __atomic_fetch_and((p), (LONG)(v), __ATOMIC_SEQ_CST)
#define KeAcquireSpinLock(l, o) (pthread_mutex_lock(l), *(o) = 0)
#define KeReleaseSpinLock(l, o) pthread_mutex_unlock(l)
#define KeAcquireSpinLockAtDpcLevel(l) pthread_mutex_lock(l)
#define KeReleaseSpinLockFromDpcLevel(l) pthread_mutex_unlock(l)
typedef struct _DEVICE_OBJECT { PVOID DeviceExtension; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef struct {
    ULONG MiniPortFlags;
    void (*EnableInterrupts)(PVOID);
    void (*DisableInterrupts)(PVOID);
} USBPORT_REGISTRATION_PACKET, *PUSBPORT_REGISTRATION_PACKET;
typedef struct { USBPORT_REGISTRATION_PACKET Packet; } USBPORT_MINIPORT_INTERFACE, *PUSBPORT_MINIPORT_INTERFACE;
typedef struct {
    struct { PDEVICE_OBJECT LowerPdoDevice; } CommonExtension;
    ULONG Flags;
    PVOID MiniPortExt;
    PUSBPORT_MINIPORT_INTERFACE MiniPortInterface;
    KSPIN_LOCK MiniportSpinLock;
    KSPIN_LOCK MiniportInterruptsSpinLock;
} USBPORT_DEVICE_EXTENSION, *PUSBPORT_DEVICE_EXTENSION;
typedef struct { PDEVICE_OBJECT FdoDevice; } USBPORT_RHDEVICE_EXTENSION, *PUSBPORT_RHDEVICE_EXTENSION;
static NTSTATUS USBPORT_SetRegistryKeyValue(PDEVICE_OBJECT Device, BOOLEAN UseDriverKey, ULONG Type,
                                            const void *Name, PVOID Data, ULONG Length)
{
    (void)Device; (void)UseDriverKey; (void)Type; (void)Name; (void)Data; (void)Length;
    return STATUS_SUCCESS;
}
"""

MAIN = r"""
static void Nothing(PVOID Extension) { (void)Extension; }
static USBPORT_MINIPORT_INTERFACE Interface = { { 0, Nothing, Nothing } };
static USBPORT_DEVICE_EXTENSION FdoExtension;
static DEVICE_OBJECT Fdo = { &FdoExtension }, Lower;
static USBPORT_RHDEVICE_EXTENSION PdoExtension = { &Fdo };
static DEVICE_OBJECT Pdo = { &PdoExtension };
static int Ready, Stop;

static void *Suspend(void *Context)
{
    long Lost = 0;
    (void)Context;
    __atomic_add_fetch(&Ready, 1, __ATOMIC_SEQ_CST);
    while (__atomic_load_n(&Ready, __ATOMIC_SEQ_CST) < 2);
    for (long i = 0; !__atomic_load_n(&Stop, __ATOMIC_SEQ_CST); i++)
    {
        BOOLEAN Enable = (i & 1) == 0;
        USBHI_ControllerSelectiveSuspend(&Pdo, Enable);
        if (!!(__atomic_load_n(&FdoExtension.Flags, __ATOMIC_SEQ_CST) & USBPORT_FLAG_SELECTIVE_SUSPEND) != Enable)
            Lost++;
    }
    return (void *)Lost;
}

static void *Interrupts(void *Context)
{
    long Lost = 0;
    (void)Context;
    __atomic_add_fetch(&Ready, 1, __ATOMIC_SEQ_CST);
    while (__atomic_load_n(&Ready, __ATOMIC_SEQ_CST) < 2);
    for (long i = 0; !__atomic_load_n(&Stop, __ATOMIC_SEQ_CST); i++)
    {
        BOOLEAN Enable = (i & 1) == 0;
        USBPORT_MiniportInterrupts(&Fdo, Enable);
        if (!!(__atomic_load_n(&FdoExtension.Flags, __ATOMIC_SEQ_CST) & USBPORT_FLAG_INTERRUPT_ENABLED) != Enable)
            Lost++;
    }
    return (void *)Lost;
}

int main(void)
{
    pthread_t A, B;
    void *LostA, *LostB;
    FdoExtension.CommonExtension.LowerPdoDevice = &Lower;
    FdoExtension.MiniPortInterface = &Interface;
    pthread_mutex_init(&FdoExtension.MiniportSpinLock, NULL);
    pthread_mutex_init(&FdoExtension.MiniportInterruptsSpinLock, NULL);
    pthread_create(&A, NULL, Suspend, NULL);
    pthread_create(&B, NULL, Interrupts, NULL);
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
    while start > 0 and re.fullmatch(r'(VOID|NTSTATUS|NTAPI|USB_BUSIFFN)', lines[start - 1].strip()):
        start -= 1
    end = next(i for i in range(start, len(lines)) if lines[i] == '}')
    return '\n'.join(lines[start:end + 1])


def plain_writers(root):
    found = {}
    for path in sorted((root / 'drivers/usb/usbport').glob('*.c')):
        text = path.read_text(encoding='latin-1')
        names = set(re.findall(r'\bPUSBPORT_DEVICE_EXTENSION\s+(\w+)\s*[;=,)]', text))
        if not names:
            continue
        pattern = re.compile(r'\b(%s)->Flags\s*(\|=|&=|\^=|=(?!=))' % '|'.join(sorted(names)))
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
    print('fail every runtime write of a controller extension\'s Flags is interlocked: %d plain read-modify-write writers' % plain)
    for name, lines in writers.items():
        if lines:
            print('     %s: %s' % (name, ', '.join(map(str, lines))))
else:
    print('ok   every runtime write of a controller extension\'s Flags is interlocked')

usbport = options.root / 'drivers/usb/usbport'
header = (usbport / 'usbport.h').read_text(encoding='latin-1')
defines = '\n'.join(re.findall(r'(?m)^#define USBPORT_FLAG_\w+ +0x[0-9A-Fa-f]+', header))
mport = (options.root / 'sdk/include/libernt/drivers/usbport/usbmport.h').read_text(encoding='latin-1')
defines += '\n' + re.search(r'(?m)^#define USB_MINIPORT_FLAGS_NOT_LOCK_INT +0x[0-9A-Fa-f]+', mport).group(0)
source = '\n'.join([
    PREFIX, defines,
    function((usbport / 'iface.c').read_text(encoding='latin-1'), 'USBHI_ControllerSelectiveSuspend'),
    function((usbport / 'usbport.c').read_text(encoding='latin-1'), 'USBPORT_MiniportInterrupts'),
    MAIN])

with tempfile.TemporaryDirectory() as work:
    work = Path(work)
    (work / 'flags.c').write_text(source)
    subprocess.run([options.cc, '-O2', '-pthread', '-w', str(work / 'flags.c'), '-o', str(work / 'flags')], check=True)
    lost = [int(x) for x in subprocess.run([str(work / 'flags')], check=True, capture_output=True, text=True).stdout.split()]

checks += 1
if sum(lost):
    failures += 1
    print('fail selective suspend and interrupt state set from two threads keep both bits: '
          '%d selective suspend and %d interrupt updates lost' % (lost[0], lost[1]))
else:
    print('ok   selective suspend and interrupt state set from two threads keep both bits')

print('checks: %d failures: %d' % (checks, failures))
raise SystemExit(1 if failures else 0)
