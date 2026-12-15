#!/usr/bin/env python3
# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-3.0-or-later (https://spdx.org/licenses/GPL-3.0-or-later)
# PURPOSE:     Only a window shown for the user ends the boot screen, not the compositor's output window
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
winpos = (pathlib.Path(args.root) / 'subsystems/win/win32k/user/ntuser/winpos.c').read_text()
composition = (pathlib.Path(args.root) / 'subsystems/win/win32k/user/ntuser/composition.h').read_text()

match = re.search(r'if \((?P<cond>[^{;]*?)\)\s*\{\s*UserReleaseBootDisplay\(\);\s*\}', winpos, re.S)
if match is None:
    print('FAIL the release of the boot display when a window is shown found')
    print('boot display window: FAIL')
    sys.exit(1)

helpers = sorted(set(re.findall(r'\b(IntComposition\w+)\s*\(', match.group('cond'))))
missing = [name for name in helpers if not re.search(r'\b' + name + r'\s*\(\s*_In_opt_\s+PWND\s+\w+\s*\)\s*;', composition)]
if len(helpers) > 1 or missing:
    print('FAIL the compositor check is one helper declared in composition.h: ' + ', '.join(helpers or ['none']))
    print('boot display window: FAIL')
    sys.exit(1)
stub = helpers[0] if helpers else 'IntCompositionNotCalled'

fixture = r'''
#include <stdio.h>
typedef int BOOL;
typedef unsigned int DWORD;
#define TRUE 1
#define FALSE 0
#define WS_MINIMIZE 0x20000000
typedef struct _WINSTATION { int Unused; } WINSTATION;
typedef struct _DESKTOP { WINSTATION *rpwinstaParent; } DESKTOP;
typedef struct _WND
{
    DWORD style;
    struct _WND *spwndParent;
    struct { DESKTOP *rpdesk; } head;
} WND, *PWND;

static WINSTATION InputStation, OtherStation;
static DESKTOP Default = {&InputStation}, Service = {&OtherStation};
static WND Desktop, GpuOutput;
static int Released, Failures;

static BOOL UserIsDesktopWindow(PWND Window) { return Window == &Desktop; }
static WINSTATION *UserGetDisplayInputWindowStation(void) { return &InputStation; }
static BOOL ''' + stub + r'''(PWND Window) { return Window == &GpuOutput; }
static void UserReleaseBootDisplay(void) { Released++; }

static int Shown(PWND Window)
{
    Released = 0;
    if (''' + match.group('cond') + r''')
    {
        UserReleaseBootDisplay();
    }
    return Released;
}

static void Check(int Condition, const char *What)
{
    if (!Condition)
    {
        printf("FAIL %s\n", What);
        Failures++;
    }
}

int main(void)
{
    WND App = {0, &Desktop, {&Default}};
    WND Minimized = {WS_MINIMIZE, &Desktop, {&Default}};
    WND Child = {0, &App, {&Default}};
    WND OtherStationWindow = {0, &Desktop, {&Service}};

    GpuOutput.spwndParent = &Desktop;
    GpuOutput.head.rpdesk = &Default;
    Check(!Shown(&GpuOutput), "the compositor's output window leaves the boot screen up");
    Check(Shown(&App), "a top-level window shown for the user ends the boot screen");
    Check(!Shown(&Minimized), "a minimized window leaves the boot screen up");
    Check(!Shown(&Child), "a child window leaves the boot screen up");
    Check(!Shown(&OtherStationWindow), "a window of another window station leaves the boot screen up");
    printf("boot display window: %s\n", Failures ? "FAIL" : "PASS");
    return Failures != 0;
}
'''

with tempfile.TemporaryDirectory() as temp:
    temp = pathlib.Path(temp)
    (temp / 'test.c').write_text(fixture)
    build = subprocess.run([args.cc, '-std=c11', '-Wall', '-Wno-unused-function', '-o', str(temp / 'test'), str(temp / 'test.c')],
                           capture_output=True, text=True)
    if build.returncode != 0:
        print(build.stdout + build.stderr)
        print('boot display window: FAIL')
        sys.exit(1)
    run = subprocess.run([str(temp / 'test')], capture_output=True, text=True)
    print(run.stdout, end='')
    sys.exit(run.returncode)
