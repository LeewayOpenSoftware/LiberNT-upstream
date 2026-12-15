#!/usr/bin/env python3
# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-3.0-or-later (https://spdx.org/licenses/GPL-3.0-or-later)
# PURPOSE:     Asking the size of the boot screen does not copy it, so the copy kept is the finished screen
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
gop = (pathlib.Path(args.root) / 'ntos/inbv/inbvgop.c').read_text()


def extract(prefix, name, required=True):
    match = re.search(r'(?ms)^' + prefix + r'\n' + name + r'\(.*?^\}\n', gop)
    if not match:
        if not required:
            return ''
        print('FAIL ' + name + ' not found')
        print('inbv boot screen query: FAIL')
        sys.exit(1)
    return match.group(0) + '\n'


functions = (extract(r'static\nPULONG', 'InbvTakeBootScreen') +
             extract(r'static\nBOOLEAN', 'InbvGopScreenReadable', False) +
             extract(r'BOOLEAN\nNTAPI', 'InbvGopCaptureScreen') +
             extract(r'NTSTATUS\nNTAPI', 'InbvQueryBootScreen'))

fixture = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned char BOOLEAN, UCHAR, KIRQL, *PUCHAR;
typedef int LONG, NTSTATUS;
typedef unsigned int ULONG, *PULONG;
typedef unsigned long long ULONGLONG, SIZE_T;
typedef long long LONG_PTR;
typedef void VOID, *PVOID;
#define TRUE 1
#define FALSE 0
#define NTAPI
#define _In_
#define _Out_
#define _Inout_
#define _Out_writes_bytes_opt_(x)
#define PASSIVE_LEVEL 0
#define MAXULONG 0xFFFFFFFFUL
#define STATUS_SUCCESS 0
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xC000000D)
#define STATUS_NOT_FOUND ((NTSTATUS)0xC0000225)
#define STATUS_BUFFER_TOO_SMALL ((NTSTATUS)0xC0000023)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define INBV_LOGO_POOL_TAG 0
#define PagedPool 1
#define RtlCopyMemory memcpy
typedef int EX_PUSH_LOCK;
typedef enum { INBV_DISPLAY_STATE_OWNED, INBV_DISPLAY_STATE_DISABLED, INBV_DISPLAY_STATE_LOST } INBV_DISPLAY_STATE;
typedef struct { ULONG RedMask, GreenMask, BlueMask; } LOADER_PARAMETER_FRAMEBUFFER, *PLOADER_PARAMETER_FRAMEBUFFER;
typedef struct { ULONG PhysicalWidth, PhysicalHeight; } VID_DISPLAY_INFO, *PVID_DISPLAY_INFO;

static PULONG InbvBootScreen;
static ULONG InbvBootScreenWidth;
static ULONG InbvBootScreenHeight;
static EX_PUSH_LOCK InbvBootScreenLock;
static ULONG ScreenPixel = 0xA;
static int Copies;

static KIRQL KeGetCurrentIrql(VOID) { return PASSIVE_LEVEL; }
static BOOLEAN InbvIsBootDriverInstalled(VOID) { return TRUE; }
static INBV_DISPLAY_STATE InbvGetDisplayState(VOID) { return INBV_DISPLAY_STATE_OWNED; }
static BOOLEAN InbvGetGopFrameBufferInfo(PLOADER_PARAMETER_FRAMEBUFFER Fb)
{
    Fb->RedMask = 0x00FF0000;
    Fb->GreenMask = 0x0000FF00;
    Fb->BlueMask = 0x000000FF;
    return TRUE;
}
static VOID InbvQueryDisplayInfo(PVID_DISPLAY_INFO Info)
{
    Info->PhysicalWidth = 4;
    Info->PhysicalHeight = 2;
}
static VOID VidScreenToBufferBlt(PUCHAR Buffer, ULONG Left, ULONG Top, ULONG Width, ULONG Height, ULONG Delta)
{
    ULONG x, y;
    (void)Left; (void)Top;
    Copies++;
    for (y = 0; y < Height; y++)
        for (x = 0; x < Width; x++)
            ((PULONG)(Buffer + y * Delta))[x] = ScreenPixel;
}
static UCHAR InbvGopExtractChannel(ULONG Pixel, ULONG Mask) { (void)Pixel; (void)Mask; return 0; }
static PVOID ExAllocatePoolWithTag(int Pool, SIZE_T Size, ULONG Tag) { (void)Pool; (void)Tag; return malloc(Size); }
static VOID ExFreePoolWithTag(PVOID P, ULONG Tag) { (void)Tag; free(P); }
static VOID KeEnterCriticalRegion(VOID) {}
static VOID KeLeaveCriticalRegion(VOID) {}
static VOID ExAcquirePushLockExclusive(EX_PUSH_LOCK *Lock) { (void)Lock; }
static VOID ExReleasePushLockExclusive(EX_PUSH_LOCK *Lock) { (void)Lock; }
static PVOID InterlockedExchangePointer(PVOID *Target, PVOID Value) { PVOID Old = *Target; *Target = Value; return Old; }

static int Failures;
static void Check(int Condition, const char *What)
{
    if (!Condition)
    {
        printf("FAIL %s\n", What);
        Failures++;
    }
}
'''

program = fixture + functions + r'''
int main(void)
{
    ULONG Width = 0, Height = 0;
    ULONG Bits[8];
    NTSTATUS Status;

    Status = InbvQueryBootScreen(NULL, 0, &Width, &Height);
    Check(Status == STATUS_BUFFER_TOO_SMALL && Width == 4 && Height == 2, "the size of the boot screen is answered");
    Check(Copies == 0, "asking the size reads nothing from the screen");

    ScreenPixel = 0xB;
    Check(InbvGopCaptureScreen(), "the finished boot screen is kept");
    Check(Copies == 1, "the finished boot screen is read from the screen");

    memset(Bits, 0, sizeof(Bits));
    Width = 4;
    Height = 2;
    Status = InbvQueryBootScreen(Bits, 4 * sizeof(ULONG), &Width, &Height);
    Check(Status == STATUS_SUCCESS, "the kept boot screen is handed out");
    Check(Bits[0] == 0xB && Bits[7] == 0xB, "the copy handed out is the finished boot screen");
    Check(InbvQueryBootScreen(NULL, 0, &Width, &Height) == STATUS_BUFFER_TOO_SMALL && Copies == 1,
          "asking the size again does not read the screen again");
    printf("inbv boot screen query: %s\n", Failures ? "FAIL" : "PASS");
    return Failures != 0;
}
'''

with tempfile.TemporaryDirectory() as temp:
    temp = pathlib.Path(temp)
    (temp / 'test.c').write_text(program)
    build = subprocess.run([args.cc, '-std=c11', '-Wall', '-Wno-unused-variable', '-Wno-unused-function', '-o', str(temp / 'test'),
                            str(temp / 'test.c')], capture_output=True, text=True)
    if build.returncode != 0:
        print(build.stdout + build.stderr)
        print('inbv boot screen query: FAIL')
        sys.exit(1)
    run = subprocess.run([str(temp / 'test')], capture_output=True, text=True)
    print(run.stdout, end='')
    sys.exit(run.returncode)
