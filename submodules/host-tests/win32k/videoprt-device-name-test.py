#!/usr/bin/env python3
# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that the video port names its devices for every device number it can choose
# COPYRIGHT:   Copyright 2026 LiberNT
import argparse
import pathlib
import re
import subprocess
import tempfile

parser = argparse.ArgumentParser()
parser.add_argument('--root', required=True)
parser.add_argument('--cc', required=True)
args = parser.parse_args()
source = (pathlib.Path(args.root) / 'subsystems/win/win32k/drivers/videoprt/videoprt.c').read_text()

PREFIX = r'''
#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define TRUE 1
#define FALSE 0
#define VOID void
#define NTAPI
#define _In_
#define _In_opt_
#define _Out_opt_
#define INFO_(...) ((void)0)
#define WARN_(...) ((void)0)
#define ERR_(...) ((void)0)
#define STATUS_SUCCESS 0
#define STATUS_UNSUCCESSFUL ((NTSTATUS)0xC0000001)
#define STATUS_INSUFFICIENT_RESOURCES ((NTSTATUS)0xC000009A)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define RTL_REGISTRY_DEVICEMAP 4
#define RTL_QUERY_REGISTRY_DIRECT 0x20
#define RTL_QUERY_REGISTRY_TYPECHECK 0x100
#define RTL_QUERY_REGISTRY_TYPECHECK_SHIFT 24
#define REG_SZ 1
#define REG_DWORD 4
#define UNICODE_NULL 0
#define FILE_DEVICE_VIDEO 0x23
#define DO_BUFFERED_IO 4
#define DO_DEVICE_INITIALIZING 0x80
#define RtlZeroMemory(p, n) memset((p), 0, (n))
typedef void *PVOID;
typedef unsigned char BOOLEAN;
typedef unsigned short USHORT, WCHAR, *PWSTR;
typedef const WCHAR *PCWSTR;
typedef int NTSTATUS, LONG;
typedef unsigned int ULONG, *PULONG;
typedef struct _LIST_ENTRY { struct _LIST_ENTRY *Flink, *Blink; } LIST_ENTRY;
typedef struct { USHORT Length, MaximumLength; PWSTR Buffer; } UNICODE_STRING, *PUNICODE_STRING;
typedef struct { ULONG Flags; PCWSTR Name; PVOID EntryContext; ULONG DefaultType; PVOID DefaultData; ULONG DefaultLength; PVOID QueryRoutine; } RTL_QUERY_REGISTRY_TABLE;
typedef struct { union { struct { ULONG DeviceNumber:5, FunctionNumber:3, Reserved:24; } bits; ULONG AsULONG; } u; } PCI_SLOT_NUMBER;
typedef struct _DEVICE_OBJECT { ULONG Flags; PVOID DeviceExtension; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef struct _DRIVER_OBJECT { int Unused; } DRIVER_OBJECT, *PDRIVER_OBJECT;
typedef struct { struct { ULONG HwDeviceExtensionSize, AdapterInterfaceType, StartingDeviceNumber; } InitializationData; UNICODE_STRING RegistryPath; } VIDEO_PORT_DRIVER_EXTENSION, *PVIDEO_PORT_DRIVER_EXTENSION;
typedef struct { int Dpc; } KDPC;
typedef struct { int Mutex; } KMUTEX;
typedef struct { int Context; } WMILIB_CONTEXT;
enum { VideoPowerOn = 1 };
enum { DevicePropertyBusNumber, DevicePropertyLegacyBusType, DevicePropertyAddress };
typedef struct
{
    struct { BOOLEAN Fdo; } Common;
    ULONG DeviceNumber, SessionId, AdapterNumber, DisplayNumber, CurrentPowerState, DpmsVersion, VideoPowerdownTimeout;
    ULONG SystemIoBusNumber, SystemIoSlotNumber, AdapterInterfaceType;
    BOOLEAN WmiRegistered, DeferredSettingsCopy, SettingsCopyCompleted;
    WMILIB_CONTEXT WmiLibContext;
    int WmiGuidList[4];
    PDRIVER_OBJECT DriverObject;
    PDEVICE_OBJECT PhysicalDeviceObject, FunctionalDeviceObject, NextDeviceObject;
    PVIDEO_PORT_DRIVER_EXTENSION DriverExtension;
    UNICODE_STRING RegistryPath, NewRegistryPath;
    LIST_ENTRY ChildDeviceList, AddressMappingListHead, DmaAdapterList;
    KDPC DpcObject;
    KMUTEX DeviceLock;
} VIDEO_PORT_DEVICE_EXTENSION, *PVIDEO_PORT_DEVICE_EXTENSION;

static ULONG VideoPortMaxObjectNumber = (ULONG)-1;
static BOOLEAN VideoPortUseNewKey;
static ULONG Registered = (ULONG)-1;
static WCHAR Created[64], Linked[64], Deleted[64];

static size_t WideLength(const WCHAR *s) { size_t n = 0; while (s[n]) n++; return n; }
static void Narrow(char *out, const WCHAR *in) { while ((*out++ = (char)*in++)) ; }
static int _swprintf(WCHAR *Buffer, const WCHAR *Format, ...)
{
    va_list Arguments;
    char Ascii[64], Text[64];
    int i, n;

    Narrow(Ascii, Format);
    va_start(Arguments, Format);
    n = vsnprintf(Text, sizeof(Text), Ascii, Arguments);
    va_end(Arguments);
    for (i = 0; i <= n; i++)
        Buffer[i] = (unsigned char)Text[i];
    return n;
}
static void Keep(WCHAR *To, const WCHAR *From) { size_t n = WideLength(From); memcpy(To, From, (n + 1) * sizeof(WCHAR)); }
static void RtlInitUnicodeString(PUNICODE_STRING String, PCWSTR Text)
{
    String->Buffer = (PWSTR)Text;
    String->Length = (USHORT)(WideLength(Text) * sizeof(WCHAR));
    String->MaximumLength = String->Length + sizeof(WCHAR);
}
static void InitializeListHead(LIST_ENTRY *Head) { Head->Flink = Head->Blink = Head; }
static NTSTATUS IntVideoPortCreateDeviceMapKey(void) { return STATUS_SUCCESS; }
static NTSTATUS RtlWriteRegistryValue(ULONG Relative, PCWSTR Path, PCWSTR Name, ULONG Type, PVOID Data, ULONG Length) { return STATUS_SUCCESS; }
static NTSTATUS RtlDeleteRegistryValue(ULONG Relative, PCWSTR Path, PCWSTR Name) { if (Name[0] == '\\') Keep(Deleted, Name); return STATUS_SUCCESS; }
static NTSTATUS IoCreateSymbolicLink(PUNICODE_STRING Link, PUNICODE_STRING Target) { Keep(Linked, Link->Buffer); return STATUS_SUCCESS; }
static NTSTATUS IoDeleteSymbolicLink(PUNICODE_STRING Link) { Keep(Linked, Link->Buffer); return STATUS_SUCCESS; }
static NTSTATUS RtlQueryRegistryValues(ULONG Relative, PCWSTR Path, RTL_QUERY_REGISTRY_TABLE *Table, PVOID Context, PVOID Environment)
{
    *(PULONG)Table[0].EntryContext = Registered;
    return STATUS_SUCCESS;
}
static NTSTATUS IoCreateDevice(PDRIVER_OBJECT Driver, ULONG Size, PUNICODE_STRING Name, ULONG Type, ULONG Characteristics, BOOLEAN Exclusive, PDEVICE_OBJECT *Device)
{
    Keep(Created, Name->Buffer);
    return STATUS_INSUFFICIENT_RESOURCES;
}
static NTSTATUS IntCreateRegistryPath(PUNICODE_STRING From, ULONG Number, PUNICODE_STRING To) { return STATUS_SUCCESS; }
static NTSTATUS IoGetDeviceProperty(PDEVICE_OBJECT Device, int Property, ULONG Size, PVOID Value, PULONG Returned) { return STATUS_SUCCESS; }
static void KeInitializeDpc(KDPC *Dpc, PVOID Routine, PVOID Context) { }
static void KeInitializeMutex(KMUTEX *Mutex, ULONG Level) { }
static void IntVideoPortDeferredRoutine(void) { }
static PDEVICE_OBJECT IoAttachDeviceToDeviceStack(PDEVICE_OBJECT Device, PDEVICE_OBJECT Target) { return NULL; }
static NTSTATUS IntCreateNewRegistryPath(PVIDEO_PORT_DEVICE_EXTENSION Extension) { return STATUS_SUCCESS; }
static void IntSetupDeviceSettingsKey(PVIDEO_PORT_DEVICE_EXTENSION Extension) { }
static void VpInitializeWmi(PVIDEO_PORT_DEVICE_EXTENSION Extension) { }
static void VpTeardownWmi(PVIDEO_PORT_DEVICE_EXTENSION Extension) { }
static void IoDetachDevice(PDEVICE_OBJECT Device) { }
static void IoDeleteDevice(PDEVICE_OBJECT Device) { }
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
static int Same(const WCHAR *Wide, const char *Text)
{
    char Ascii[64];
    Narrow(Ascii, Wide);
    return strcmp(Ascii, Text) == 0;
}
int main(int argc, char **argv)
{
    static const ULONG Numbers[] = { 0, 9, 999999, 4294967293u, 4294967294u };
    VIDEO_PORT_DEVICE_EXTENSION Extension;
    VIDEO_PORT_DRIVER_EXTENSION Driver;
    DRIVER_OBJECT DriverObject;
    PDEVICE_OBJECT Device;
    char Name[64];
    size_t i;

    memset(&Driver, 0, sizeof(Driver));
    for (i = (size_t)atoi(argv[1]); i == (size_t)atoi(argv[1]); i++)
    {
        ULONG Number = Numbers[i];

        memset(&Extension, 0, sizeof(Extension));
        Extension.DeviceNumber = Number;
        RtlInitUnicodeString(&Extension.RegistryPath, u"\\Registry\\Machine\\System\\Video");

        snprintf(Name, sizeof(Name), "\\Device\\Video%u", Number);
        Check(IntVideoPortAddDeviceMapLink(&Extension) == STATUS_SUCCESS, "the device map link is added");
        Check(Same(Linked, (snprintf(Name, sizeof(Name), "\\??\\DISPLAY%u", Number + 1), Name)), "the link has the whole name");
        Check(VideoPortMaxObjectNumber == Number, "the highest number is kept");

        IntVideoPortRemoveDeviceMapLink(&Extension);
        snprintf(Name, sizeof(Name), "\\Device\\Video%u", Number);
        Check(Same(Deleted, Name), "the value of the whole device name is deleted");

        Registered = Number - 1;
        VideoPortMaxObjectNumber = (ULONG)-1;
        Device = NULL;
        Check(IntVideoPortCreateAdapterDeviceObject(&DriverObject, &Driver, NULL, 0, 0, &Device) == STATUS_INSUFFICIENT_RESOURCES,
              "the device object is asked for");
        snprintf(Name, sizeof(Name), "\\Device\\Video%u", Number);
        Check(Same(Created, Name), "the device object has the whole name");
    }
    printf("%d %d\n", Checks, Failures);
    return 0;
}
'''


def function(name):
    match = re.search(r'^(?:static\s*\n)?(?:\w+\s*\n){0,2}' + name + r'\(.*?^\}\n', source, re.S | re.M)
    if not match:
        raise SystemExit('FAIL %s not found' % name)
    return match.group(0).replace('L"', 'u"')


program = PREFIX + ''.join(function(n) for n in ('IntVideoPortAddDeviceMapLink', 'IntVideoPortRemoveDeviceMapLink',
                                                 'IntVideoPortCreateAdapterDeviceObject')) + MAIN
with tempfile.TemporaryDirectory() as folder:
    c = pathlib.Path(folder) / 'test.c'
    exe = pathlib.Path(folder) / 'test'
    c.write_text(program)
    build = subprocess.run([args.cc, '-std=gnu11', '-g', '-fsanitize=address', '-fno-omit-frame-pointer',
                            '-Wno-int-conversion', '-Wno-incompatible-pointer-types', str(c), '-o', str(exe)],
                           capture_output=True, text=True)
    if build.returncode:
        print(build.stderr[:4000])
        raise SystemExit('FAIL the test does not compile')
    checks = failures = 0
    for case in range(5):
        run = subprocess.run([str(exe), str(case)], capture_output=True, text=True,
                             env={'ASAN_OPTIONS': 'detect_leaks=0:halt_on_error=1'})
        for line in run.stdout.splitlines():
            if line.startswith('FAIL'):
                print('case %d: %s' % (case, line))
        last = run.stdout.split()[-2:] if run.returncode == 0 else None
        if last:
            checks += int(last[0])
            failures += int(last[1])
        else:
            checks += 1
            failures += 1
            line = next((l for l in run.stderr.splitlines() if 'ERROR: AddressSanitizer' in l), 'the run ended early')
            print('case %d: FAIL a write goes past a buffer (%s)' % (case, line.split('ERROR: ')[-1][:60]))
    print('%d checks, %d failures' % (checks, failures))
    raise SystemExit(failures != 0)
