#!/usr/bin/env python3
# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that display settings of another type than a DWORD are not stored over what lies next to them
# COPYRIGHT:   Copyright 2026 LiberNT
#
# The stand-in for RtlQueryRegistryValues does what sdk/lib/rtl/regquery.c does with an entry: with
# RTL_QUERY_REGISTRY_DIRECT a string value is stored as a UNICODE_STRING at EntryContext, a value of up to four bytes
# is copied there, and with RTL_QUERY_REGISTRY_TYPECHECK a value of another type ends the query with
# STATUS_OBJECT_TYPE_MISMATCH; without DIRECT the QueryRoutine is given the value and its type.
import argparse
import pathlib
import re
import subprocess
import tempfile

parser = argparse.ArgumentParser()
parser.add_argument('--root', required=True)
parser.add_argument('--cc', required=True)
args = parser.parse_args()
source = (pathlib.Path(args.root) / 'subsystems/win/win32k/gdi/eng/device.c').read_text()

NAMES = ['DefaultSettings.BitsPerPel', 'DefaultSettings.XResolution', 'DefaultSettings.YResolution',
         'DefaultSettings.Flags', 'DefaultSettings.VRefresh', 'DefaultSettings.XPanning', 'DefaultSettings.YPanning',
         'DefaultSettings.Orientation', 'DefaultSettings.FixedOutput', 'Attach.RelativeX', 'Attach.RelativeY',
         'Attach.ToDesktop', 'Acceleration.Level']

PREFIX = r'''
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
#define _Out_
#define ERR(...) ((void)0)
#define TRACE(...) ((void)0)
#define STATUS_SUCCESS 0
#define STATUS_UNSUCCESSFUL ((NTSTATUS)0xC0000001)
#define STATUS_BUFFER_TOO_SMALL ((NTSTATUS)0xC0000023)
#define STATUS_OBJECT_TYPE_MISMATCH ((NTSTATUS)0xC0000024)
#define STATUS_NO_MEMORY ((NTSTATUS)0xC0000017)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define RTL_REGISTRY_HANDLE 0x40000000
#define RTL_QUERY_REGISTRY_DIRECT 0x20
#define RTL_QUERY_REGISTRY_TYPECHECK 0x100
#define RTL_QUERY_REGISTRY_TYPECHECK_SHIFT 24
#define REG_NONE 0
#define REG_SZ 1
#define REG_DWORD 4
#define DISPLAY_DEVICE_PRIMARY_DEVICE 4
typedef void *PVOID, *HKEY;
typedef int BOOL, NTSTATUS, LONG;
typedef unsigned int ULONG, DWORD, *PULONG, *PDWORD;
typedef unsigned short USHORT, WCHAR, *PWSTR;
typedef short SHORT;
typedef const WCHAR *PCWSTR;
typedef struct { USHORT Length, MaximumLength; PWSTR Buffer; } UNICODE_STRING, *PUNICODE_STRING;
typedef NTSTATUS (*PRTL_QUERY_REGISTRY_ROUTINE)(PWSTR, ULONG, PVOID, ULONG, PVOID, PVOID);
typedef struct { PRTL_QUERY_REGISTRY_ROUTINE QueryRoutine; ULONG Flags; PCWSTR Name; PVOID EntryContext; ULONG DefaultType; PVOID DefaultData; ULONG DefaultLength; } RTL_QUERY_REGISTRY_TABLE, *PRTL_QUERY_REGISTRY_TABLE;
typedef struct { LONG x, y; } POINTL;
typedef struct
{
    WCHAR dmDeviceName[32];
    USHORT dmSpecVersion, dmDriverVersion, dmSize, dmDriverExtra;
    DWORD dmFields;
    union { struct { SHORT dmOrientation, dmPaperSize, dmPaperLength, dmPaperWidth, dmScale, dmCopies, dmDefaultSource, dmPrintQuality; };
            struct { POINTL dmPosition; DWORD dmDisplayOrientation, dmDisplayFixedOutput; }; };
    SHORT dmColor, dmDuplex, dmYResolution, dmTTOption, dmCollate;
    WCHAR dmFormName[32];
    USHORT dmLogPixels;
    DWORD dmBitsPerPel, dmPelsWidth, dmPelsHeight;
    union { DWORD dmDisplayFlags, dmNup; };
    DWORD dmDisplayFrequency, dmICMMethod, dmICMIntent, dmMediaType, dmDitherType, dmReserved1, dmReserved2, dmPanningWidth, dmPanningHeight;
} DEVMODEW, *PDEVMODEW;
typedef struct { DWORD StateFlags; } GRAPHICS_DEVICE, *PGRAPHICS_DEVICE;

static const char *ValueName;
static ULONG ValueType;
static const void *ValueData;
static ULONG ValueLength;

static int Same(PCWSTR Wide, const char *Text) { while (*Text && *Wide == (unsigned char)*Text) { Wide++; Text++; } return !*Wide && !*Text; }
static BOOL EngpIsDisconnectedGraphicsDevice(PGRAPHICS_DEVICE Device) { return FALSE; }
static HKEY EngpGetRegistryHandleFromDeviceMap(PGRAPHICS_DEVICE Device) { return (HKEY)1; }
static void ZwClose(HKEY Key) { }

static NTSTATUS StoreString(PUNICODE_STRING String, const void *Data, ULONG Bytes)
{
    ULONG Size = Bytes > sizeof(WCHAR) ? Bytes : sizeof(WCHAR);
    if (!String->Buffer)
    {
        String->Buffer = malloc(Size);
        if (!String->Buffer)
            return STATUS_NO_MEMORY;
        String->MaximumLength = (USHORT)Size;
        String->Buffer[0] = 0;
    }
    else if (Bytes > String->MaximumLength)
    {
        return STATUS_BUFFER_TOO_SMALL;
    }
    memcpy(String->Buffer, Data, Bytes);
    String->Length = (USHORT)((Size - sizeof(WCHAR)) & ~1u);
    return STATUS_SUCCESS;
}

static NTSTATUS StoreDirect(PRTL_QUERY_REGISTRY_TABLE Entry)
{
    LONG Size;
    if (ValueType == REG_SZ)
        return StoreString(Entry->EntryContext, ValueData, ValueLength);
    if (ValueLength <= sizeof(ULONG))
    {
        memcpy(Entry->EntryContext, ValueData, ValueLength);
        return STATUS_SUCCESS;
    }
    Size = *(LONG *)Entry->EntryContext;
    if (Size < 0 ? (ULONG)-Size < ValueLength : (ULONG)Size < ValueLength + 2 * sizeof(ULONG))
        return STATUS_BUFFER_TOO_SMALL;
    memcpy(Entry->EntryContext, ValueData, ValueLength);
    return STATUS_SUCCESS;
}

static NTSTATUS RtlQueryRegistryValues(ULONG Relative, PCWSTR Path, PRTL_QUERY_REGISTRY_TABLE Table, PVOID Context, PVOID Environment)
{
    NTSTATUS Status = STATUS_SUCCESS;
    for (; NT_SUCCESS(Status) && (Table->QueryRoutine || Table->Name); Table++)
    {
        if (!Same(Table->Name, ValueName))
            continue;
        if ((Table->Flags & (RTL_QUERY_REGISTRY_DIRECT | RTL_QUERY_REGISTRY_TYPECHECK)) ==
            (RTL_QUERY_REGISTRY_DIRECT | RTL_QUERY_REGISTRY_TYPECHECK) &&
            (Table->DefaultType >> RTL_QUERY_REGISTRY_TYPECHECK_SHIFT) != ValueType)
            return STATUS_OBJECT_TYPE_MISMATCH;
        if (Table->Flags & RTL_QUERY_REGISTRY_DIRECT)
            Status = StoreDirect(Table);
        else
            Status = Table->QueryRoutine((PWSTR)Table->Name, ValueType, (PVOID)ValueData, ValueLength, Context, Table->EntryContext);
    }
    return Status;
}
'''

MAIN = r'''
static const char *Names[] = { %(names)s };
static int Checks, Failures;
static void Check(int Ok, const char *What)
{
    Checks++;
    if (!Ok)
    {
        Failures++;
        printf("FAIL %%s: %%s\n", ValueName, What);
    }
}
static const DWORD *Field(DEVMODEW *Mode, int Index)
{
    const DWORD *Fields[] = { &Mode->dmBitsPerPel, &Mode->dmPelsWidth, &Mode->dmPelsHeight, &Mode->dmDisplayFlags,
                              &Mode->dmDisplayFrequency, &Mode->dmPanningWidth, &Mode->dmPanningHeight,
                              &Mode->dmDisplayOrientation, &Mode->dmDisplayFixedOutput, (const DWORD *)&Mode->dmPosition.x,
                              (const DWORD *)&Mode->dmPosition.y };
    return Fields[Index];
}
static int OnlyField(DEVMODEW *Mode, const DWORD *Kept)
{
    const unsigned char *Byte = (const unsigned char *)Mode;
    size_t i;
    for (i = 0; i < sizeof(*Mode); i++)
        if (Byte[i] && (Byte + i < (const unsigned char *)Kept || Byte + i >= (const unsigned char *)(Kept + 1)))
            return 0;
    return 1;
}
int main(int argc, char **argv)
{
    static const WCHAR Text[] = { 'n', 'o', 't', ' ', 'a', ' ', 'n', 'u', 'm', 'b', 'e', 'r', 0 };
    static const DWORD Number = 7;
    int Index = atoi(argv[1]), Wrong;
    GRAPHICS_DEVICE Device = { 0 };
    DEVMODEW Mode;

    ValueName = Names[Index];
    for (Wrong = 1; Wrong >= 0; Wrong--)
    {
        ValueType = Wrong ? REG_SZ : REG_DWORD;
        ValueData = Wrong ? (const void *)Text : (const void *)&Number;
        ValueLength = Wrong ? sizeof(Text) : sizeof(Number);
        if (Index < 11)
        {
            memset(&Mode, 0, sizeof(Mode));
            Check(EngpGetDisplayDriverParameters(&Device, &Mode) == STATUS_SUCCESS, Wrong ? "a setting of another type fails the read" : "a DWORD fails the read");
            Check(OnlyField(&Mode, Field(&Mode, Index)), Wrong ? "a setting of another type is written next to its field" : "a DWORD is written next to its field");
            Check(*Field(&Mode, Index) == (Wrong ? 0 : Number), Wrong ? "a setting of another type changes its field" : "a DWORD is not read");
        }
        else if (Index == 11)
        {
            Check(EngpIsDisplayAttached(&Device) == !Wrong, Wrong ? "a setting of another type attaches the display" : "a DWORD does not attach the display");
        }
        else
        {
            Check(EngpGetDisplayDriverAccelerationLevel(&Device) == (Wrong ? 0 : Number), Wrong ? "a setting of another type is the acceleration level" : "a DWORD is not the acceleration level");
        }
    }
    printf("%%d %%d\n", Checks, Failures);
    return 0;
}
'''


def function(name, required=True):
    match = re.search(r'^(?:static\s*\n)?(?:\w+\s*\n){1,2}' + name + r'\(.*?^\}\n', source, re.S | re.M)
    if not match:
        if required:
            raise SystemExit('FAIL %s not found' % name)
        return ''
    return match.group(0)


body = function('EngpQueryDword', False) + ''.join(function(n) for n in (
    'EngpGetDisplayDriverParameters', 'EngpIsDisplayAttached', 'EngpGetDisplayDriverAccelerationLevel'))
body = body.replace('L ##str', 'u ##str').replace('L"', 'u"')
program = PREFIX + body + MAIN % {'names': ', '.join('"%s"' % n for n in NAMES)}
with tempfile.TemporaryDirectory() as folder:
    c = pathlib.Path(folder) / 'test.c'
    exe = pathlib.Path(folder) / 'test'
    c.write_text(program)
    build = subprocess.run([args.cc, '-std=gnu11', '-g', '-fsanitize=address', '-fno-omit-frame-pointer',
                            '-Wno-incompatible-pointer-types', '-Wno-int-conversion', str(c), '-o', str(exe)],
                           capture_output=True, text=True)
    if build.returncode:
        print(build.stderr[:4000])
        raise SystemExit('FAIL the test does not compile')
    checks = failures = 0
    for index, name in enumerate(NAMES):
        run = subprocess.run([str(exe), str(index)], capture_output=True, text=True,
                             env={'ASAN_OPTIONS': 'detect_leaks=0:halt_on_error=1'})
        for line in run.stdout.splitlines():
            if line.startswith('FAIL'):
                print(line)
        if run.returncode == 0:
            last = run.stdout.split()[-2:]
            checks += int(last[0])
            failures += int(last[1])
        else:
            checks += 1
            failures += 1
            line = next((l for l in run.stderr.splitlines() if 'ERROR: AddressSanitizer' in l), 'the run ended early')
            print('FAIL %s: a setting of another type is stored past its variable (%s)' % (name, line.split('ERROR: ')[-1][:40]))
    print('%d checks, %d failures' % (checks, failures))
    raise SystemExit(failures != 0)
