#!/usr/bin/env python3
# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-3.0-or-later (https://spdx.org/licenses/GPL-3.0-or-later)
# PURPOSE:     Setup draws its small body text in a hinted face; titles keep the system message font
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
frame = (pathlib.Path(args.root) / 'base/setup/libernt/frame.c').read_text()


def extract(prefix, name):
    match = re.search(r'(?ms)^' + prefix + r'\n' + name + r'\(.*?^\}\n', frame)
    if match is None:
        print('FAIL ' + name + ' found')
        print('setup body font: FAIL')
        sys.exit(1)
    return match.group(0) + '\n'


program = r'''
#include <stdio.h>
#include <string.h>
#include <wchar.h>
typedef int INT, BOOL;
typedef long LONG;
typedef unsigned int UINT;
typedef unsigned short WORD, LANGID;
typedef unsigned char BYTE;
typedef const wchar_t *PCWSTR;
typedef wchar_t WCHAR;
typedef void *HDC, *HFONT, *HWND;
#define VOID void
#define _In_
#define TRUE 1
#define FALSE 0
#define LF_FACESIZE 32
#define FW_NORMAL 400
#define FW_BOLD 700
#define DEFAULT_CHARSET 1
#define ANTIALIASED_QUALITY 4
#define LOGPIXELSY 90
#define SPI_GETNONCLIENTMETRICS 0x29
#define ARRAYSIZE(a) (sizeof(a) / sizeof((a)[0]))
#define PRIMARYLANGID(l) ((WORD)(l) & 0x3ff)
#define SUBLANGID(l) ((WORD)(l) >> 10)
#define LANG_JAPANESE 0x11
#define LANG_KOREAN 0x12
#define LANG_CHINESE 0x04
#define SUBLANG_CHINESE_TRADITIONAL 0x01
#define SUBLANG_CHINESE_HONGKONG 0x03
#define SUBLANG_CHINESE_MACAU 0x05
typedef struct { LONG lfHeight, lfWidth, lfEscapement, lfOrientation, lfWeight; BYTE lfItalic, lfUnderline, lfStrikeOut,
                 lfCharSet, lfOutPrecision, lfClipPrecision, lfQuality, lfPitchAndFamily; WCHAR lfFaceName[LF_FACESIZE]; } LOGFONTW;
typedef struct { UINT cbSize; LOGFONTW lfMessageFont; } NONCLIENTMETRICSW;

static LANGID Language = 0x0409;
static LOGFONTW Created;
static LANGID GetThreadUILanguage(void) { return Language; }
static BOOL SystemParametersInfoW(UINT Action, UINT Param, void *Data, UINT Flags)
{
    NONCLIENTMETRICSW *Metrics = Data;
    (void)Action; (void)Param; (void)Flags;
    memset(&Metrics->lfMessageFont, 0, sizeof(Metrics->lfMessageFont));
    Metrics->lfMessageFont.lfHeight = -12;
    Metrics->lfMessageFont.lfWeight = FW_NORMAL;
    wcscpy(Metrics->lfMessageFont.lfFaceName, L"Segoe UI");
    return TRUE;
}
static HDC GetDC(HWND Window) { (void)Window; return (HDC)1; }
static int ReleaseDC(HWND Window, HDC Dc) { (void)Window; (void)Dc; return 1; }
static int GetDeviceCaps(HDC Dc, int Index) { (void)Dc; (void)Index; return 96; }
static int MulDiv(int a, int b, int c) { return (int)(((long long)a * b + c / 2) / c); }
static int StringCchCopyW(WCHAR *Dest, size_t Count, PCWSTR Source) { wcsncpy(Dest, Source, Count - 1); Dest[Count - 1] = 0; return 0; }
static HFONT CreateFontIndirectW(const LOGFONTW *Font) { Created = *Font; return (HFONT)1; }
''' + extract('static PCWSTR', 'SetupUiFaceName') + extract('static HFONT', 'CreateFrameFont') + r'''
static int Failures;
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
    CreateFrameFont(8, FW_NORMAL);
    Check(wcscmp(Created.lfFaceName, L"Tahoma") == 0, "English body text uses the hinted Tahoma");
    Check(Created.lfQuality == ANTIALIASED_QUALITY, "English body text keeps grayscale quality");
    Check(Created.lfHeight == -11, "body text stays at 8 points");
    CreateFrameFont(12, FW_BOLD);
    Check(wcscmp(Created.lfFaceName, L"Segoe UI") == 0, "the title keeps the system message font");
    CreateFrameFont(0, FW_BOLD);
    Check(wcscmp(Created.lfFaceName, L"Segoe UI") == 0, "the bold label keeps the system message font");
    Language = 0x0411;
    CreateFrameFont(8, FW_NORMAL);
    Check(wcscmp(Created.lfFaceName, L"Yu Gothic UI") == 0, "Japanese body text keeps its own face");
    printf("setup body font: %s\n", Failures ? "FAIL" : "PASS");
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
        print('setup body font: FAIL')
        sys.exit(1)
    run = subprocess.run([str(temp / 'test')], capture_output=True, text=True)
    print(run.stdout, end='')
    sys.exit(run.returncode)
