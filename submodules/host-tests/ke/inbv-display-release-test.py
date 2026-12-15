#!/usr/bin/env python3
# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-3.0-or-later (https://spdx.org/licenses/GPL-3.0-or-later)
# PURPOSE:     Giving up the boot display finishes the boot screen and keeps it for the desktop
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
display = (pathlib.Path(args.root) / 'ntos/inbv/display.c').read_text()


def extract(name, prefix=r'VOID\nNTAPI', required=True):
    match = re.search(r'(?ms)^' + prefix + r'\n' + name + r'\(.*?^\}\n', display)
    if not match:
        if not required:
            return ''
        print('FAIL ' + name + ' not found')
        print('inbv display release: FAIL')
        sys.exit(1)
    return match.group(0) + '\n'


fixture = r'''
#include <stdio.h>
typedef unsigned char BOOLEAN, KIRQL;
typedef void VOID;
#define TRUE 1
#define FALSE 0
#define NTAPI
#define _In_
#define PASSIVE_LEVEL 0
typedef enum { INBV_DISPLAY_STATE_OWNED, INBV_DISPLAY_STATE_DISABLED, INBV_DISPLAY_STATE_LOST } INBV_DISPLAY_STATE;
typedef VOID (*INBV_RESET_DISPLAY_PARAMETERS)(int, int);
static INBV_DISPLAY_STATE InbvDisplayState = INBV_DISPLAY_STATE_OWNED;
static BOOLEAN InbvResetDisplayPending;
static INBV_RESET_DISPLAY_PARAMETERS InbvResetDisplayCallback;
static KIRQL Irql = PASSIVE_LEVEL;
static int Step, Locked, LogoStopStep, StatusClearStep, CaptureStep, Captures, CaptureState = -1, LockedAtFinish;

static int Failures;
static void Check(int Condition, const char *What)
{
    if (!Condition)
    {
        printf("FAIL %s\n", What);
        Failures++;
    }
}

static KIRQL KeGetCurrentIrql(VOID) { return Irql; }
static VOID InbvAcquireLock(VOID) { Locked = 1; }
static VOID InbvReleaseLock(VOID) { Locked = 0; }
static VOID InbvGopLogoStop(VOID) { LogoStopStep = ++Step; LockedAtFinish |= Locked; }
static VOID InbvGopClearStatus(VOID) { StatusClearStep = ++Step; LockedAtFinish |= Locked; }
static BOOLEAN InbvGopCaptureScreen(VOID)
{
    CaptureStep = ++Step;
    Captures++;
    CaptureState = InbvDisplayState;
    LockedAtFinish |= Locked;
    return InbvDisplayState == INBV_DISPLAY_STATE_OWNED;
}
static VOID Reset(INBV_DISPLAY_STATE State)
{
    InbvDisplayState = State;
    Step = LogoStopStep = StatusClearStep = CaptureStep = Captures = LockedAtFinish = 0;
    CaptureState = -1;
}
'''

functions = (extract('InbvFinishBootScreen', r'static\nVOID', False) + extract('InbvSetDisplayOwnership') +
             extract('InbvNotifyDisplayOwnershipChange'))
program = fixture + functions + r'''
int main(void)
{
    Reset(INBV_DISPLAY_STATE_OWNED);
    InbvNotifyDisplayOwnershipChange(FALSE);
    Check(LogoStopStep != 0, "giving up the display stops the boot logo");
    Check(StatusClearStep != 0, "giving up the display clears the boot status line");
    Check(Captures == 1, "giving up the display keeps a copy of the boot screen");
    Check(CaptureState == INBV_DISPLAY_STATE_OWNED, "the copy is taken while the boot driver still owns the display");
    Check(LogoStopStep < CaptureStep && StatusClearStep < CaptureStep, "the copy holds the finished boot screen");
    Check(!LockedAtFinish, "the boot screen is finished outside the display lock");
    Check(InbvDisplayState == INBV_DISPLAY_STATE_LOST, "the boot driver no longer owns the display");

    Reset(INBV_DISPLAY_STATE_LOST);
    InbvNotifyDisplayOwnershipChange(TRUE);
    Check(Captures == 0 && LogoStopStep == 0 && StatusClearStep == 0, "taking the display back leaves the screen alone");
    Check(InbvDisplayState == INBV_DISPLAY_STATE_OWNED, "the boot driver owns the display again");

    Reset(INBV_DISPLAY_STATE_OWNED);
    Irql = 2;
    InbvNotifyDisplayOwnershipChange(FALSE);
    Check(Captures == 0 && LogoStopStep == 0, "above passive level the display is given up without touching the screen");
    Check(InbvDisplayState == INBV_DISPLAY_STATE_LOST, "above passive level the boot driver still gives up the display");
    printf("inbv display release: %s\n", Failures ? "FAIL" : "PASS");
    return Failures != 0;
}
'''

with tempfile.TemporaryDirectory() as temp:
    temp = pathlib.Path(temp)
    (temp / 'test.c').write_text(program)
    build = subprocess.run([args.cc, '-std=c11', '-Wall', '-Wno-unused-variable', '-o', str(temp / 'test'), str(temp / 'test.c')],
                           capture_output=True, text=True)
    if build.returncode != 0:
        print(build.stdout + build.stderr)
        print('inbv display release: FAIL')
        sys.exit(1)
    run = subprocess.run([str(temp / 'test')], capture_output=True, text=True)
    print(run.stdout, end='')
    sys.exit(run.returncode)
