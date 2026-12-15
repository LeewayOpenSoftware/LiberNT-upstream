#!/usr/bin/env python3
# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-3.0-or-later (https://spdx.org/licenses/GPL-3.0-or-later)
# PURPOSE:     The live system plays the startup sound when its desktop starts; setup on an installed system does not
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
winlogon = (pathlib.Path(args.root) / 'base/system/winlogon/winlogon.c').read_text()

match = re.search(r'if \(SetupType != 0\)\s*\{(?P<body>.*?)\n    \}\n    else', winlogon, re.S)
if match is None:
    print('FAIL the setup branch of winlogon found')
    print('live startup sound: FAIL')
    sys.exit(1)

program = r'''
#include <stdio.h>
#define TRACE(...)
typedef struct { int LiveSystem; } WLSESSION, *PWLSESSION;
static int Played, Restarted, SetupRan, Failures;
static void RestartDesktopCompositor(PWLSESSION Session) { (void)Session; Restarted++; }
static void RunSetup(void) { SetupRan++; }
static void PlayLogonSound(PWLSESSION Session) { (void)Session; Played++; }

static void Run(PWLSESSION WLSession)
{
    Played = Restarted = SetupRan = 0;
''' + match.group('body') + r'''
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
    WLSESSION Live = {1}, Installed = {0};

    Run(&Live);
    Check(Played == 1, "the live system plays the startup sound");
    Check(SetupRan == 1, "the live system still runs setup");
    Run(&Installed);
    Check(Played == 0, "setup on an installed system plays no startup sound");
    Check(SetupRan == 1, "setup on an installed system runs");
    printf("live startup sound: %s\n", Failures ? "FAIL" : "PASS");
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
        print('live startup sound: FAIL')
        sys.exit(1)
    run = subprocess.run([str(temp / 'test')], capture_output=True, text=True)
    print(run.stdout, end='')
    sys.exit(run.returncode)
