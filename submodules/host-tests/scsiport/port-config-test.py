# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     SCSI port names fit their buffers and the hardware keys of the adapter scan are closed
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
from pathlib import Path
import re
import subprocess
import tempfile


parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--cc", required=True)
args = parser.parse_args()
port = args.root / "drivers/storage/port/scsiport"
fdo = (port / "fdo.c").read_text()
scsiport = (port / "scsiport.c").read_text()

names = re.findall(r"\n    WCHAR dosNameBuffer\[(\d+)\];\n(?:.*\n)*?    (_swprintf\(dosNameBuffer, L\"[^\"]*\", \w+->PortNumber\);)\n", fdo)
assert len(names) == 2
scan = scsiport[scsiport.index("\nTryNextAd:\n") + 1:scsiport.index("    /* Look at device params */\n    Key = NULL;")]

fixture = r"""
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>

typedef void VOID, *PVOID, *HANDLE;
typedef unsigned char UCHAR, *PUCHAR;
typedef uint16_t USHORT;
typedef uint32_t ULONG;
typedef int32_t NTSTATUS;
typedef wchar_t WCHAR, *PWSTR;
typedef struct { USHORT Length, MaximumLength; PWSTR Buffer; } UNICODE_STRING, *PUNICODE_STRING;
typedef struct { PUNICODE_STRING ObjectName; ULONG Attributes; HANDLE RootDirectory; } OBJECT_ATTRIBUTES;
typedef enum { Isa = 1, Internal = 0 } INTERFACE_TYPE;
typedef struct { INTERFACE_TYPE AdapterInterfaceType; } PORT_CONFIGURATION_INFORMATION, *PPORT_CONFIGURATION_INFORMATION;
typedef struct { ULONG AdapterNumber, LastAdapterNumber, BusNumber; } CONFIGURATION_INFO, *PCONFIGURATION_INFO;
typedef struct { PUNICODE_STRING HardwareDatabase; } DRIVER_OBJECT;
typedef struct { DRIVER_OBJECT *DriverObject; } DEVICE_OBJECT;
typedef struct { struct { DEVICE_OBJECT *DeviceObject; } Common; ULONG PortNumber; } SCSI_PORT_DEVICE_EXTENSION, *PSCSI_PORT_DEVICE_EXTENSION;
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS ((NTSTATUS)0)
#define STATUS_OBJECT_NAME_NOT_FOUND ((NTSTATUS)0xC0000034)
#define STATUS_DEVICE_DOES_NOT_EXIST ((NTSTATUS)0xC00000C0)
#define OBJ_CASE_INSENSITIVE 0x40
#define OBJ_KERNEL_HANDLE 0x200
#define KEY_READ 0x20019
#define DPRINT(...) ((void)0)
#define DPRINT1(...) ((void)0)
#define InitializeObjectAttributes(p, n, a, r, s) ((p)->ObjectName = (n), (p)->Attributes = (a), (p)->RootDirectory = (r))

static int Checks, Failures;
static const char *Case;
#define CHECK(x) do { Checks++; if (!(x)) { \
    Failures++; fprintf(stderr, "%s: line %d: %s\n", Case, __LINE__, #x); \
} } while (0)

static int _swprintf(WCHAR *Buffer, const WCHAR *Format, ...)
{
    WCHAR Text[128];
    va_list Arguments;
    va_start(Arguments, Format);
    vswprintf(Text, 128, Format, Arguments);
    va_end(Arguments);
    wcscpy(Buffer, Text);
    return (int)wcslen(Text);
}
static VOID RtlInitUnicodeString(PUNICODE_STRING String, PWSTR Source) { String->Buffer = Source; String->Length = String->MaximumLength = (USHORT)(wcslen(Source) * sizeof(WCHAR)); }

static int OpenKeys, ExistingAdapters, Parsed;
static NTSTATUS ZwOpenKey(HANDLE *Key, ULONG Access, OBJECT_ATTRIBUTES *Attributes)
{
    (void)Access;
    if (Attributes->RootDirectory != NULL)
    {
        ULONG Adapter = (ULONG)wcstoul(Attributes->ObjectName->Buffer + wcslen(L"ScsiAdapter\\"), NULL, 10);
        if (Adapter >= (ULONG)ExistingAdapters)
            return STATUS_OBJECT_NAME_NOT_FOUND;
    }
    OpenKeys++;
    *Key = (HANDLE)(uintptr_t)OpenKeys;
    return STATUS_SUCCESS;
}
static NTSTATUS ZwClose(HANDLE Key) { (void)Key; OpenKeys--; return STATUS_SUCCESS; }
static VOID SpiParseDeviceInfo(PSCSI_PORT_DEVICE_EXTENSION DeviceExtension, HANDLE Key, PPORT_CONFIGURATION_INFORMATION ConfigInfo,
                               PCONFIGURATION_INFO InternalConfigInfo, PUCHAR Buffer)
{
    (void)DeviceExtension; (void)Key; (void)ConfigInfo; (void)InternalConfigInfo; (void)Buffer;
    Parsed++;
}

static NTSTATUS Scan(PSCSI_PORT_DEVICE_EXTENSION DeviceExtension, PPORT_CONFIGURATION_INFORMATION ConfigInfo,
                     PCONFIGURATION_INFO InternalConfigInfo)
{
    UNICODE_STRING UnicodeString;
    OBJECT_ATTRIBUTES ObjectAttributes;
    HANDLE RootKey, Key;
    WCHAR StrBuffer[512];
    NTSTATUS Status;

""" + scan + r"""
    (void)Key;
    return STATUS_SUCCESS;
}
"""
for index, (size, call) in enumerate(names):
    fixture += f"""
static int Name{index}(PSCSI_PORT_DEVICE_EXTENSION Extension, WCHAR *Out)
{{
    struct {{ WCHAR dosNameBuffer[{size}]; WCHAR Guard[16]; }} Guarded;
    PSCSI_PORT_DEVICE_EXTENSION DeviceExtension = Extension, PortExtension = Extension;
    unsigned i;

    (void)DeviceExtension; (void)PortExtension;
    wmemset(Guarded.Guard, 0x5A5A, 16);
#define dosNameBuffer Guarded.dosNameBuffer
    {call}
#undef dosNameBuffer
    wcscpy(Out, Guarded.dosNameBuffer);
    for (i = 0; i < 16; i++)
        if (Guarded.Guard[i] != 0x5A5A)
            return 0;
    return 1;
}}
"""
fixture += r"""
int main(void)
{
    static UNICODE_STRING Database = { 0, 0, L"\\Registry\\Machine\\Hardware\\Description\\System" };
    DRIVER_OBJECT Driver = { &Database };
    DEVICE_OBJECT Device = { &Driver };
    SCSI_PORT_DEVICE_EXTENSION Extension = { { &Device }, 100 };
    PORT_CONFIGURATION_INFORMATION Config = { Internal };
    CONFIGURATION_INFO Info;
    WCHAR Name[64];
    NTSTATUS Status;

    Case = "name of port 100 when the adapter is removed";
    CHECK(Name0(&Extension, Name) && wcscmp(Name, L"\\??\\Scsi100:") == 0);
    Case = "name of port 100 when the adapter is started";
    CHECK(Name1(&Extension, Name) && wcscmp(Name, L"\\??\\Scsi100:") == 0);
    Case = "name of the last port number";
    Extension.PortNumber = 0xFFFFFFFF;
    CHECK(Name0(&Extension, Name) && Name1(&Extension, Name));

    Case = "adapter scan that skips the adapter of the last pass";
    Info = (CONFIGURATION_INFO){ 0, 0, 5 };
    ExistingAdapters = 2;
    OpenKeys = Parsed = 0;
    Status = Scan(&Extension, &Config, &Info);
    CHECK(Status == STATUS_SUCCESS && Parsed == 1 && Info.AdapterNumber == 1);
    CHECK(OpenKeys == 0);

    Case = "adapter scan that runs out of adapters";
    Info = (CONFIGURATION_INFO){ 0, 0, 5 };
    ExistingAdapters = 1;
    OpenKeys = Parsed = 0;
    Status = Scan(&Extension, &Config, &Info);
    CHECK(Status == STATUS_DEVICE_DOES_NOT_EXIST && Parsed == 0);
    CHECK(OpenKeys == 0);

    printf("scsiport port config: %d checks, %d failures\n", Checks, Failures);
    return Failures ? 1 : 0;
}
"""

with tempfile.TemporaryDirectory() as directory:
    source = Path(directory) / "test.c"
    program = Path(directory) / "test"
    source.write_text(fixture)
    subprocess.run([args.cc, "-std=c11", "-Wall", "-Wno-unused-function", "-Wno-unused-label", "-o", str(program), str(source)],
                   check=True)
    raise SystemExit(subprocess.run([str(program)]).returncode)
