# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that the system audio device compares interface names outside its spin lock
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
#define IN
#define OUT
#define VOID void
#define NTAPI
#define TRUE 1
#define FALSE 0
#define ASSERT(x) ((void)0)
#define DPRINT(...) ((void)0)
#define DPRINT1(...) ((void)0)
#define PAGED_CODE() ((void)0)
#define CONTAINING_RECORD(p, t, f) ((t *)((char *)(p) - offsetof(t, f)))
#define RTL_CONSTANT_STRING(s) { sizeof(s) - sizeof((s)[0]), sizeof(s), (WCHAR *)(s) }
#define STATUS_SUCCESS 0
#define IO_NO_INCREMENT 0
#define Executive 0
#define KernelMode 0
typedef int NTSTATUS, BOOLEAN, LONG, *PLONG;
typedef unsigned int ULONG;
typedef unsigned long ULONG_PTR;
typedef unsigned char KIRQL;
typedef unsigned short USHORT, WCHAR;
typedef void *PVOID;
typedef struct { USHORT Length, MaximumLength; WCHAR *Buffer; } UNICODE_STRING, *PUNICODE_STRING;
typedef const UNICODE_STRING *PCUNICODE_STRING;
typedef struct _LIST_ENTRY { struct _LIST_ENTRY *Flink, *Blink; } LIST_ENTRY, *PLIST_ENTRY;
typedef int KSPIN_LOCK, KMUTEX;
typedef struct { LIST_ENTRY Entry; UNICODE_STRING DeviceName; BOOLEAN Removed; PVOID TargetNotification; } KSAUDIO_DEVICE_ENTRY, *PKSAUDIO_DEVICE_ENTRY;
typedef struct { LIST_ENTRY KsAudioDeviceList, RemovedKsAudioDeviceList; KSPIN_LOCK Lock; KMUTEX DeviceStateLock; ULONG NumberOfKsAudioDevices; } SYSAUDIODEVEXT, *PSYSAUDIODEVEXT;
typedef struct { PVOID DeviceExtension; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef struct { struct { NTSTATUS Status; ULONG_PTR Information; } IoStatus; } IRP, *PIRP;

static int SpinHeld, MutexHeld, ComparedUnderSpin, UnlinkedWithoutMutex, Closed;
static void InitializeListHead(PLIST_ENTRY Head) { Head->Flink = Head->Blink = Head; }
static BOOLEAN IsListEmpty(PLIST_ENTRY Head) { return Head->Flink == Head; }
static void InsertTailList(PLIST_ENTRY Head, PLIST_ENTRY Entry)
{
    Entry->Flink = Head;
    Entry->Blink = Head->Blink;
    Head->Blink->Flink = Entry;
    Head->Blink = Entry;
}
static void RemoveEntryList(PLIST_ENTRY Entry)
{
    Entry->Blink->Flink = Entry->Flink;
    Entry->Flink->Blink = Entry->Blink;
}
static PLIST_ENTRY RemoveHeadList(PLIST_ENTRY Head)
{
    PLIST_ENTRY Entry = Head->Flink;
    RemoveEntryList(Entry);
    return Entry;
}
static PLIST_ENTRY ExInterlockedRemoveHeadList(PLIST_ENTRY Head, KSPIN_LOCK *Lock)
{
    if (IsListEmpty(Head))
        return NULL;
    if (!MutexHeld)
        UnlinkedWithoutMutex++;
    return RemoveHeadList(Head);
}
static void KeAcquireSpinLock(KSPIN_LOCK *Lock, KIRQL *Old) { SpinHeld++; }
static void KeReleaseSpinLock(KSPIN_LOCK *Lock, KIRQL Old) { SpinHeld--; }
static NTSTATUS KeWaitForSingleObject(PVOID Object, int Reason, int Mode, BOOLEAN Alertable, PVOID Timeout) { MutexHeld++; return 0; }
static LONG KeReleaseMutex(KMUTEX *Mutex, BOOLEAN Wait) { MutexHeld--; return 0; }
static LONG InterlockedDecrement(PLONG Value) { return --*Value; }
static LONG InterlockedExchange(PLONG Value, LONG New) { LONG Old = *Value; *Value = New; return Old; }
static BOOLEAN RtlEqualUnicodeString(PCUNICODE_STRING A, PCUNICODE_STRING B, BOOLEAN CaseInSensitive)
{
    USHORT i;

    if (SpinHeld)
        ComparedUnderSpin++;
    if (A->Length != B->Length)
        return FALSE;
    for (i = 0; i < A->Length / 2; i++)
    {
        WCHAR x = A->Buffer[i], y = B->Buffer[i];
        if (x >= 'a' && x <= 'z') x -= 32;
        if (y >= 'a' && y <= 'z') y -= 32;
        if (x != y)
            return FALSE;
    }
    return TRUE;
}
static void CloseAudioDevice(PSYSAUDIODEVEXT Extension, PKSAUDIO_DEVICE_ENTRY Entry) { Closed++; }
static void IoUnregisterPlugPlayNotificationEx(PVOID Notification) { }
static void RtlFreeUnicodeString(PUNICODE_STRING String) { }
static void FreeItem(PVOID Item) { }
static void IoCompleteRequest(PIRP Irp, int Boost) { }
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

static void Name(PUNICODE_STRING String, WCHAR *Text)
{
    USHORT n = 0;
    while (Text[n])
        n++;
    String->Buffer = Text;
    String->Length = String->MaximumLength = n * sizeof(WCHAR);
}

int main(void)
{
    static WCHAR First[] = L"\\??\\HDAUDIO#FUNC_01#1&WAVE";
    static WCHAR Second[] = L"\\??\\HDAUDIO#FUNC_01#2&WAVE";
    static WCHAR Asked[] = L"\\??\\hdaudio#func_01#2&wave";
    KSAUDIO_DEVICE_ENTRY A = { { 0 } }, B = { { 0 } };
    SYSAUDIODEVEXT Extension = { { 0 } };
    DEVICE_OBJECT Device = { &Extension };
    UNICODE_STRING Removed;
    IRP Irp;

    InitializeListHead(&Extension.KsAudioDeviceList);
    InitializeListHead(&Extension.RemovedKsAudioDeviceList);
    Name(&A.DeviceName, First);
    Name(&B.DeviceName, Second);
    InsertTailList(&Extension.KsAudioDeviceList, &A.Entry);
    InsertTailList(&Extension.KsAudioDeviceList, &B.Entry);
    Extension.NumberOfKsAudioDevices = 2;

    Name(&Removed, Asked);
    RemoveAudioDevice(&Device, &Removed);
    Check(ComparedUnderSpin == 0, "interface names were compared while the device list spin lock was held");
    Check(B.Removed && Closed == 1 && Extension.NumberOfKsAudioDevices == 1 &&
          Extension.KsAudioDeviceList.Flink == &A.Entry && Extension.RemovedKsAudioDeviceList.Flink == &B.Entry,
          "the device named by the notification was not moved to the removed list and closed");

    SysAudio_Shutdown(&Device, &Irp);
    Check(UnlinkedWithoutMutex == 0, "shutdown took a device off the list without holding DeviceStateLock");
    Check(IsListEmpty(&Extension.KsAudioDeviceList) && A.Removed && Closed == 2 && MutexHeld == 0,
          "shutdown did not close every listed device and give the lock back");
    printf("checks: %d failures: %d\n", Checks, Failures);
    return Failures != 0;
}
'''


def function(source, name):
    match = re.search(r'(?ms)^' + re.escape(name) + r'\([^;{]*?\)\n(?:/\*.*?\*/\n)?\{', source)
    start = match.start()
    while re.fullmatch(r'[A-Za-z_][\w ]*', source[source.rfind('\n', 0, start - 1) + 1:start].strip()):
        start = source.rfind('\n', 0, start - 1) + 1
    return source[start:source.index('\n}', match.end()) + 2] + '\n'


parser = argparse.ArgumentParser()
parser.add_argument('--root', type=Path, required=True)
parser.add_argument('--cc', required=True)
options = parser.parse_args()
sysaudio = options.root / 'drivers/wdm/audio/sysaudio'
read = lambda name: (sysaudio / name).read_text(errors='replace').replace('\r\n', '\n')
interface = read('deviface.c')
code = PREFIX + function(interface, 'IsAudioDeviceName') + function(interface, 'RemoveAudioDevice') + \
    function(read('main.c'), 'SysAudio_Shutdown') + MAIN
with tempfile.TemporaryDirectory() as temp:
    path, binary = Path(temp) / 'test.c', Path(temp) / 'test'
    path.write_text(code)
    subprocess.run([options.cc, '-std=gnu11', '-w', '-fshort-wchar', '-Werror=implicit-function-declaration',
                    '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
