# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check the WaveRT pin's format set and event requests: no format left behind, no read of a completed request
# COPYRIGHT:   Copyright 2026 LiberNT
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

PREFIX = r'''
#include <cstdio>
#include <cstdlib>
#include <cstring>
#define NTAPI
#define IN
#define DPRINT(...)
#define UNIMPLEMENTED_ONCE
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS 0
#define STATUS_PENDING 0x103
#define STATUS_UNSUCCESSFUL ((NTSTATUS)0xC0000001)
#define STATUS_NO_MEMORY ((NTSTATUS)0xC0000017)
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xC000000D)
#define STATUS_BUFFER_TOO_SMALL ((NTSTATUS)0xC0000023)
#define STATUS_NOT_FOUND ((NTSTATUS)0xC0000225)
#define IO_NO_INCREMENT 0
#define NonPagedPool 0
#define TAG_PORTCLASS 0
#define IOCTL_KS_PROPERTY 1
#define IOCTL_KS_ENABLE_EVENT 2
#define IOCTL_KS_DISABLE_EVENT 3
#define IOCTL_KS_HANDSHAKE 4
#define IOCTL_KS_METHOD 5
#define KSPROPERTY_CONNECTION_STATE 0
#define KSPROPERTY_CONNECTION_DATAFORMAT 3
#define KSPROPERTY_TYPE_GET 1
#define KSPROPERTY_TYPE_SET 2
#define COMPLETED_STATUS ((NTSTATUS)0x7EEDF00D)
typedef int NTSTATUS;
typedef unsigned int ULONG;
typedef unsigned long ULONG_PTR;
typedef unsigned short USHORT;
typedef void *PVOID, *PDEVICE_OBJECT;
typedef struct { unsigned char b[16]; } GUID;
typedef struct { GUID Set; ULONG Id; ULONG Flags; } KSPROPERTY, *PKSPROPERTY;
typedef enum { KSSTATE_STOP, KSSTATE_ACQUIRE, KSSTATE_PAUSE, KSSTATE_RUN } KSSTATE, *PKSSTATE;
typedef struct { ULONG FormatSize, Flags, SampleSize, Reserved; GUID MajorFormat, SubFormat, Specifier; } KSDATAFORMAT, *PKSDATAFORMAT;
typedef struct { struct { NTSTATUS Status; ULONG_PTR Information; } IoStatus; PVOID UserBuffer; } IRP, *PIRP;
typedef struct { struct { struct { ULONG OutputBufferLength, InputBufferLength, IoControlCode; PVOID Type3InputBuffer; } DeviceIoControl; } Parameters; } IO_STACK_LOCATION, *PIO_STACK_LOCATION;
typedef struct { ULONG FilterPropertySetCount; PVOID FilterPropertySet; } SUBDEVICE_DESCRIPTOR, *PSUBDEVICE_DESCRIPTOR;
static const GUID KSPROPSETID_Connection = { { 0x1d, 0x58, 0xc6, 0x1d } };

static IO_STACK_LOCATION Stack;
static int Allocations, Completions;
static NTSTATUS EventStatus, FormatStatus;
static PIO_STACK_LOCATION IoGetCurrentIrpStackLocation(PIRP Irp) { return &Stack; }
static void IoCompleteRequest(PIRP Irp, int Boost)
{
    Completions++;
    Irp->IoStatus.Status = COMPLETED_STATUS;
}
static bool IsEqualGUIDAligned(const GUID &A, const GUID &B) { return !memcmp(&A, &B, sizeof(GUID)); }
static PVOID AllocateItem(int Pool, size_t Size, ULONG Tag) { Allocations++; return calloc(1, Size); }
static void FreeItem(PVOID Item, ULONG Tag) { Allocations--; free(Item); }
static size_t RtlCompareMemory(const void *A, const void *B, size_t Length)
{
    size_t i = 0;
    while (i < Length && ((const unsigned char *)A)[i] == ((const unsigned char *)B)[i])
        i++;
    return i;
}
#define RtlMoveMemory(d, s, n) memmove((d), (s), (n))
static NTSTATUS PcHandlePropertyWithTable(PIRP Irp, ULONG Count, PVOID Set, PSUBDEVICE_DESCRIPTOR Descriptor) { return STATUS_NOT_FOUND; }
static NTSTATUS PcHandleEnableEventWithTable(PIRP Irp, PSUBDEVICE_DESCRIPTOR Descriptor) { return EventStatus; }
static NTSTATUS PcHandleDisableEventWithTable(PIRP Irp, PSUBDEVICE_DESCRIPTOR Descriptor) { return EventStatus; }
static NTSTATUS KsDefaultDeviceIoCompletion(PDEVICE_OBJECT DeviceObject, PIRP Irp) { return STATUS_SUCCESS; }

struct STREAM
{
    NTSTATUS SetState(KSSTATE State) { return STATUS_SUCCESS; }
    NTSTATUS SetFormat(PKSDATAFORMAT Format) { return FormatStatus; }
};

class CPortPinWaveRT
{
public:
    STREAM *m_Stream;
    KSSTATE m_State;
    PKSDATAFORMAT m_Format;
    PSUBDEVICE_DESCRIPTOR m_Descriptor;
    NTSTATUS HandleKsProperty(PIRP Irp);
    NTSTATUS DeviceIoControl(PDEVICE_OBJECT DeviceObject, PIRP Irp);
};
'''

MAIN = r'''
static int Checks, Failures;
static void Check(bool Ok, const char *What)
{
    Checks++;
    if (!Ok)
    {
        Failures++;
        printf("FAIL %s\n", What);
    }
}

static NTSTATUS Event(CPortPinWaveRT *Pin, ULONG Code, NTSTATUS Status)
{
    IRP Irp = {};

    EventStatus = Status;
    Stack.Parameters.DeviceIoControl.IoControlCode = Code;
    return Pin->DeviceIoControl(NULL, &Irp);
}

static NTSTATUS SetFormat(CPortPinWaveRT *Pin, STREAM *Stream, NTSTATUS Result)
{
    KSPROPERTY Property = { KSPROPSETID_Connection, KSPROPERTY_CONNECTION_DATAFORMAT, KSPROPERTY_TYPE_SET };
    KSDATAFORMAT Format = { sizeof(KSDATAFORMAT), 0, 4 };
    IRP Irp = {};

    Pin->m_Stream = Stream;
    FormatStatus = Result;
    Irp.UserBuffer = &Format;
    Stack.Parameters.DeviceIoControl.IoControlCode = IOCTL_KS_PROPERTY;
    Stack.Parameters.DeviceIoControl.InputBufferLength = sizeof(Property);
    Stack.Parameters.DeviceIoControl.OutputBufferLength = sizeof(Format);
    Stack.Parameters.DeviceIoControl.Type3InputBuffer = &Property;
    return Pin->DeviceIoControl(NULL, &Irp);
}

int main()
{
    PKSDATAFORMAT Current = (PKSDATAFORMAT)calloc(1, sizeof(KSDATAFORMAT));
    SUBDEVICE_DESCRIPTOR Descriptor = {};
    STREAM Stream;
    CPortPinWaveRT Pin = {};

    Pin.m_Descriptor = &Descriptor;
    Current->FormatSize = sizeof(KSDATAFORMAT);
    Current->SampleSize = 2;
    Pin.m_Format = Current;

    Check(Event(&Pin, IOCTL_KS_ENABLE_EVENT, STATUS_NOT_FOUND) == STATUS_NOT_FOUND,
          "enabling an event returned a status read from the request after it was completed");
    Check(Event(&Pin, IOCTL_KS_DISABLE_EVENT, STATUS_SUCCESS) == STATUS_SUCCESS,
          "disabling an event returned a status read from the request after it was completed");

    Allocations = 0;
    Check(SetFormat(&Pin, &Stream, STATUS_UNSUCCESSFUL) == STATUS_UNSUCCESSFUL && Allocations == 0,
          "a format the miniport refused stayed allocated");
    Allocations = 0;
    Check(SetFormat(&Pin, NULL, STATUS_SUCCESS) == STATUS_UNSUCCESSFUL && Allocations == 0,
          "a format set on a pin without a stream stayed allocated");
    Allocations = 0;
    Check(SetFormat(&Pin, &Stream, STATUS_SUCCESS) == STATUS_SUCCESS && Allocations == 0 && Pin.m_Format->SampleSize == 4,
          "a format the miniport accepted did not become the pin's format");
    printf("checks: %d failures: %d\n", Checks, Failures);
    return Failures != 0;
}
'''


def function(source, name):
    match = re.search(r'(?m)^' + re.escape(name) + r'\([^;{]*?\)\n\{', source)
    start = match.start()
    while re.fullmatch(r'[A-Za-z_]\w*', source[source.rfind('\n', 0, start - 1) + 1:start].strip()):
        start = source.rfind('\n', 0, start - 1) + 1
    return source[start:source.index('\n}', match.end()) + 2] + '\n'


parser = argparse.ArgumentParser()
parser.add_argument('--root', type=Path, required=True)
parser.add_argument('--cxx', required=True)
options = parser.parse_args()
source = (options.root / 'drivers/wdm/audio/backpln/portcls/pin_wavert.cpp').read_text(errors='replace').replace('\r\n', '\n')
code = PREFIX + function(source, 'CPortPinWaveRT::HandleKsProperty') + function(source, 'CPortPinWaveRT::DeviceIoControl') + MAIN
with tempfile.TemporaryDirectory() as temp:
    path, binary = Path(temp) / 'test.cpp', Path(temp) / 'test'
    path.write_text(code)
    subprocess.run([options.cxx, '-std=gnu++17', '-w', '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
