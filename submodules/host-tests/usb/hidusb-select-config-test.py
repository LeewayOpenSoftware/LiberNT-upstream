# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that hidusb reports a configuration it could not record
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
#define NTAPI
#define ASSERT(x) ((void)0)
#define DPRINT(...) ((void)0)
#define PAGED_CODE() ((void)0)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS 0
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xC000000D)
#define STATUS_INSUFFICIENT_RESOURCES ((NTSTATUS)0xC000009A)
#define USB_DEVICE_CLASS_HUMAN_INTERFACE 3
#define USB_INTERFACE_DESCRIPTOR_TYPE 4
#define NonPagedPool 0
#define HIDUSB_TAG 0
#define RtlZeroMemory(p, n) memset((p), 0, (n))
#define RtlCopyMemory(d, s, n) memcpy((d), (s), (n))
typedef int NTSTATUS, LONG;
typedef unsigned char UCHAR;
typedef unsigned short USHORT;
typedef unsigned int ULONG;
typedef void *PVOID;
typedef struct { UCHAR bLength, bDescriptorType, bInterfaceNumber, bAlternateSetting, bNumEndpoints, bInterfaceClass, bInterfaceSubClass, bInterfaceProtocol, iInterface; } USB_INTERFACE_DESCRIPTOR, *PUSB_INTERFACE_DESCRIPTOR;
typedef struct { USHORT Length; UCHAR InterfaceNumber, AlternateSetting; ULONG Pipes[4]; } USBD_INTERFACE_INFORMATION, *PUSBD_INTERFACE_INFORMATION;
typedef struct { PUSB_INTERFACE_DESCRIPTOR InterfaceDescriptor; PUSBD_INTERFACE_INFORMATION Interface; } USBD_INTERFACE_LIST_ENTRY;
typedef struct { struct { PVOID ConfigurationHandle; USBD_INTERFACE_INFORMATION Interface; } UrbSelectConfiguration; } URB, *PURB;
typedef struct { PVOID ConfigurationDescriptor, ConfigurationHandle; PUSBD_INTERFACE_INFORMATION InterfaceInfo; LONG ConfigurationActive; } HID_USB_DEVICE_EXTENSION, *PHID_USB_DEVICE_EXTENSION;
typedef struct { PVOID MiniDeviceExtension; } HID_DEVICE_EXTENSION, *PHID_DEVICE_EXTENSION;
typedef struct { PVOID DeviceExtension; } DEVICE_OBJECT, *PDEVICE_OBJECT;

static USB_INTERFACE_DESCRIPTOR Hid = { sizeof(USB_INTERFACE_DESCRIPTOR), USB_INTERFACE_DESCRIPTOR_TYPE, 0, 0, 1, USB_DEVICE_CLASS_HUMAN_INTERFACE };
static int FailInterfaceCopy;
static PUSB_INTERFACE_DESCRIPTOR USBD_ParseConfigurationDescriptorEx(PVOID Configuration, PVOID Start, LONG Number, LONG Alternate, LONG Class, LONG SubClass, LONG Protocol) { return &Hid; }
static PURB USBD_CreateConfigurationRequestEx(PVOID Configuration, USBD_INTERFACE_LIST_ENTRY *List)
{
    PURB Urb = calloc(1, sizeof(URB));
    Urb->UrbSelectConfiguration.Interface.Length = sizeof(USBD_INTERFACE_INFORMATION);
    return Urb;
}
static NTSTATUS Hid_DispatchUrb(PDEVICE_OBJECT Device, PURB Urb)
{
    Urb->UrbSelectConfiguration.ConfigurationHandle = (PVOID)0x1000;
    Urb->UrbSelectConfiguration.Interface.Pipes[0] = 0xABCD;
    return STATUS_SUCCESS;
}
static PVOID ExAllocatePoolWithTag(int Type, size_t Size, ULONG Tag) { return FailInterfaceCopy ? NULL : malloc(Size); }
static void ExFreePoolWithTag(PVOID Block, ULONG Tag) { free(Block); }
static LONG InterlockedExchange(LONG *Target, LONG Value) { LONG Old = *Target; *Target = Value; return Old; }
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

int main(void)
{
    HID_USB_DEVICE_EXTENSION Usb = { (PVOID)&Hid };
    HID_DEVICE_EXTENSION Extension = { &Usb };
    DEVICE_OBJECT Device = { &Extension };
    NTSTATUS Status;

    Status = Hid_SelectConfiguration(&Device);
    Check(Status == STATUS_SUCCESS && Usb.ConfigurationActive == 1 && Usb.InterfaceInfo && Usb.InterfaceInfo->Pipes[0] == 0xABCD,
          "a selected configuration was not recorded");

    memset(&Usb, 0, sizeof(Usb));
    Usb.ConfigurationDescriptor = &Hid;
    FailInterfaceCopy = 1;
    Status = Hid_SelectConfiguration(&Device);
    Check(Status == STATUS_INSUFFICIENT_RESOURCES && Usb.ConfigurationActive == 0,
          "a configuration whose interface could not be recorded was reported as selected");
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
source = (options.root / 'drivers/hid/hidusb/hidusb.c').read_text(errors='replace').replace('\r\n', '\n')
code = PREFIX + function(source, 'Hid_SelectConfiguration') + MAIN
with tempfile.TemporaryDirectory() as temp:
    path, binary = Path(temp) / 'test.c', Path(temp) / 'test'
    path.write_text(code)
    subprocess.run([options.cc, '-std=gnu11', '-w', '-Werror=implicit-function-declaration',
                    '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
