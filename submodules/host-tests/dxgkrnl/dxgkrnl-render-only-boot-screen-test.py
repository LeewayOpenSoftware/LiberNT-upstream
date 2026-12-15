#!/usr/bin/env python3
# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-3.0-or-later (https://spdx.org/licenses/GPL-3.0-or-later)
# PURPOSE:     Starting the render-only Basic Render adapter leaves the boot screen on the display
# COPYRIGHT:   Copyright 2026 LiberNT
import argparse
import pathlib
import re
import subprocess
import sys
import tempfile

parser = argparse.ArgumentParser()
parser.add_argument('--root', required=True)
parser.add_argument('--cc', required=True)
args = parser.parse_args()
directory = pathlib.Path(args.root) / 'drivers/directx/dxgkrnl'
adapter = (directory / 'adapter.c').read_text()
map_core = (directory / 'adapter_map_core.c').read_text()
post_core = (directory / 'postdisplay_core.h').read_text()


def extract(source, prefix, name):
    match = re.search(r'(?ms)^' + prefix + r'\n' + name + r'\(.*?^\}\n', source)
    if not match:
        print('FAIL ' + name + ' not found')
        print('render-only boot screen: FAIL')
        sys.exit(1)
    return match.group(0) + '\n'


is_post = extract(adapter, 'static BOOLEAN', 'DxgkpIsPostDisplayDevice')
location = extract(map_core, 'DXGK_POST_LOCATION', 'DxgkAdapterPostLocation')
post_device = extract(map_core, 'BOOLEAN', 'DxgkAdapterIsPostDevice')
action = re.search(r'(?ms)^typedef enum _DXGK_BOOT_SCREEN_ACTION.*?^\} DXGK_BOOT_SCREEN_ACTION;\n', post_core)
action_fn = re.search(r'(?ms)^FORCEINLINE\nDXGK_BOOT_SCREEN_ACTION\nDxgkPostDisplayCoreBootScreenAction\(.*?^\}\n', post_core)
if not action or not action_fn:
    print('FAIL DxgkPostDisplayCoreBootScreenAction not found')
    print('render-only boot screen: FAIL')
    sys.exit(1)

fixture = r'''
#include <stdio.h>
#include <string.h>
#include <wchar.h>
typedef unsigned char BOOLEAN, UCHAR;
typedef int LONG, NTSTATUS;
typedef unsigned int ULONG;
typedef unsigned long long ULONGLONG;
typedef void VOID, *PVOID;
typedef const wchar_t *PCWSTR;
#define MAXULONG 0xFFFFFFFFUL
#define TRUE 1
#define FALSE 0
#define FORCEINLINE static inline
#define _In_
#define _In_opt_
#define _Out_
#define PAGED_CODE()
#define ASSERT(x)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS 0
#define STATUS_OBJECT_NAME_NOT_FOUND ((NTSTATUS)0xC0000034)
#define DXGKRNL_INFO(...)
typedef union { ULONGLONG QuadPart; } PHYSICAL_ADDRESS;
typedef struct { ULONG Data1; unsigned short Data2, Data3; UCHAR Data4[8]; } GUID;
static const GUID GUID_BUS_TYPE_ACPI = {1};
static const GUID GUID_BUS_TYPE_INTERNAL = {2};
static const GUID GUID_BUS_TYPE_PCI = {3};
#define IsEqualGUID(a, b) (memcmp((a), (b), sizeof(GUID)) == 0)
typedef enum { DevicePropertyBusTypeGuid, DevicePropertyBusNumber, DevicePropertyAddress } DEVICE_REGISTRY_PROPERTY;
typedef struct { int Unused; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef struct { ULONG Count; } CM_RESOURCE_LIST, *PCM_RESOURCE_LIST;
typedef struct
{
    PHYSICAL_ADDRESS FrameBufferBase;
    ULONG PixelFormat;
    ULONG PixelsPerScanLine;
    ULONG VerticalResolution;
} LOADER_PARAMETER_FRAMEBUFFER;
typedef struct
{
    ULONG Flags;
    PCWSTR Name;
    PVOID EntryContext;
    ULONG DefaultType;
    PVOID DefaultData;
    ULONG DefaultLength;
} RTL_QUERY_REGISTRY_TABLE;
#define RTL_QUERY_REGISTRY_DIRECT 0x20
#define RTL_QUERY_REGISTRY_TYPECHECK 0x100
#define RTL_QUERY_REGISTRY_TYPECHECK_SHIFT 24
#define REG_DWORD 4
#define RTL_REGISTRY_CONTROL 2
#define RtlZeroMemory(p, n) memset((p), 0, (n))
typedef enum { DxgkPostLocationUnknown = 0, DxgkPostLocationMatch, DxgkPostLocationMismatch } DXGK_POST_LOCATION;
typedef struct
{
    BOOLEAN IsBasicDisplayFallback;
    BOOLEAN IsBasicRenderAdapter;
    BOOLEAN IsDisplayOnlyDriver;
} DXGKRNL_MINIPORT_CONTEXT;
typedef struct
{
    DXGKRNL_MINIPORT_CONTEXT *MiniportContext;
    BOOLEAN IsBasicDisplayFallback;
    PDEVICE_OBJECT PhysicalDeviceObject;
    PCM_RESOURCE_LIST TranslatedResources;
} DXGKRNL_ADAPTER, *PDXGKRNL_ADAPTER;

static int Failures;
static void Check(int Condition, const char *What)
{
    if (!Condition)
    {
        printf("FAIL %s\n", What);
        Failures++;
    }
}

static BOOLEAN InbvHasValidGopFrameBuffer(VOID) { return TRUE; }
static BOOLEAN InbvGetGopFrameBufferInfo(LOADER_PARAMETER_FRAMEBUFFER *Fb)
{
    memset(Fb, 0, sizeof(*Fb));
    Fb->FrameBufferBase.QuadPart = 0x13C620000ULL;
    Fb->PixelFormat = 1;
    Fb->PixelsPerScanLine = 1370;
    Fb->VerticalResolution = 860;
    return TRUE;
}
static BOOLEAN InbvGetGopPciLocation(ULONG *Segment, ULONG *Bus, ULONG *Address)
{
    *Segment = *Bus = *Address = 0;
    return FALSE;
}
static NTSTATUS IoGetDeviceProperty(PDEVICE_OBJECT Device, DEVICE_REGISTRY_PROPERTY Property, ULONG Length, PVOID Buffer, ULONG *Result)
{
    (void)Device; (void)Property; (void)Length; (void)Buffer;
    *Result = 0;
    return STATUS_OBJECT_NAME_NOT_FOUND;
}
static NTSTATUS RtlQueryRegistryValues(ULONG Relative, PCWSTR Path, RTL_QUERY_REGISTRY_TABLE *Table, PVOID Context, PVOID Environment)
{
    (void)Relative; (void)Path; (void)Table; (void)Context; (void)Environment;
    return STATUS_SUCCESS;
}
static BOOLEAN DxgkAdapterHasMemoryResources(PCM_RESOURCE_LIST Resources) { return Resources != NULL && Resources->Count != 0; }
static BOOLEAN DxgkAdapterMapRangeAssigned(PCM_RESOURCE_LIST Resources, PHYSICAL_ADDRESS Address, ULONG Length, BOOLEAN InIoSpace, BOOLEAN RequireAssigned)
{
    (void)Resources; (void)Address; (void)Length; (void)InIoSpace; (void)RequireAssigned;
    return FALSE;
}
'''

program = fixture + action.group(0) + action_fn.group(0) + location + post_device + is_post + r'''
int main(void)
{
    DEVICE_OBJECT RootDevice = {0};
    DXGKRNL_MINIPORT_CONTEXT RenderContext = {FALSE, TRUE, FALSE};
    DXGKRNL_MINIPORT_CONTEXT DisplayContext = {FALSE, FALSE, FALSE};
    DXGKRNL_MINIPORT_CONTEXT FallbackContext = {TRUE, FALSE, TRUE};
    DXGKRNL_ADAPTER Render = {&RenderContext, FALSE, &RootDevice, NULL};
    DXGKRNL_ADAPTER RootDisplay = {&DisplayContext, FALSE, &RootDevice, NULL};
    DXGKRNL_ADAPTER Fallback = {&FallbackContext, TRUE, &RootDevice, NULL};
    BOOLEAN RenderIsPost = DxgkpIsPostDisplayDevice(&Render);

    Check(!RenderIsPost, "the render-only Basic Render adapter is not the firmware display device");
    Check(DxgkPostDisplayCoreBootScreenAction(Render.IsBasicDisplayFallback, RenderIsPost, FALSE) == DxgkBootScreenKeep,
          "starting Basic Render leaves the boot screen on the display");
    Check(DxgkPostDisplayCoreBootScreenAction(Render.IsBasicDisplayFallback, RenderIsPost, TRUE) == DxgkBootScreenKeep,
          "starting Basic Render with a screen log leaves the boot screen on the display");
    Check(DxgkpIsPostDisplayDevice(&RootDisplay), "a root-enumerated display adapter keeps inheriting the boot framebuffer");
    Check(DxgkPostDisplayCoreBootScreenAction(FALSE, DxgkpIsPostDisplayDevice(&RootDisplay), FALSE) == DxgkBootScreenRelease,
          "a root-enumerated display adapter takes the display from the boot screen");
    Check(DxgkpIsPostDisplayDevice(&Fallback), "the Basic Display fallback is the firmware display device");
    Check(DxgkPostDisplayCoreBootScreenAction(TRUE, DxgkpIsPostDisplayDevice(&Fallback), FALSE) == DxgkBootScreenKeep,
          "the Basic Display fallback leaves the boot screen on the display");
    printf("render-only boot screen: %s\n", Failures ? "FAIL" : "PASS");
    return Failures != 0;
}
'''

with tempfile.TemporaryDirectory() as temp:
    temp = pathlib.Path(temp)
    (temp / 'test.c').write_text(program)
    build = subprocess.run([args.cc, '-std=c11', '-Wall', '-Wno-unused-function', '-o', str(temp / 'test'), str(temp / 'test.c')],
                           capture_output=True, text=True)
    if build.returncode != 0:
        print(build.stdout + build.stderr)
        print('render-only boot screen: FAIL')
        sys.exit(1)
    run = subprocess.run([str(temp / 'test')], capture_output=True, text=True)
    print(run.stdout, end='')
    sys.exit(run.returncode)
