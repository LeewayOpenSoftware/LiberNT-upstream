#!/usr/bin/env python3
# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that a search for a cached cursor or icon ends when its parameters cannot be read
# COPYRIGHT:   Copyright 2026 LiberNT
import argparse
import pathlib
import re
import subprocess
import tempfile

parser = argparse.ArgumentParser()
parser.add_argument('--root', required=True)
parser.add_argument('--cc', required=True)
args = parser.parse_args()
source = (pathlib.Path(args.root) / 'subsystems/win/win32k/user/ntuser/cursoricon.c').read_text()

PREFIX = r'''
#include <setjmp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define TRUE 1
#define FALSE 0
#define APIENTRY
#define NTAPI
#define _In_
#define TRACE(...) ((void)0)
#define STATUS_SUCCESS 0
#define STATUS_ACCESS_VIOLATION ((NTSTATUS)0xC0000005)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define UserMode 1
#define TAG_STRING 1
#define ERROR_INVALID_CURSOR_HANDLE 1402
#define IS_INTRESOURCE(p) (((uintptr_t)(p) >> 16) == 0)
#define RtlCopyMemory(d, s, n) memcpy((d), (s), (n))
typedef void *PVOID, *HICON;
typedef int BOOL, LONG, NTSTATUS;
typedef unsigned int ULONG;
typedef unsigned short USHORT, WCHAR, RTL_ATOM, *PWSTR;
typedef struct { USHORT Length, MaximumLength; PWSTR Buffer; } UNICODE_STRING, *PUNICODE_STRING;
typedef struct { BOOL bIcon; LONG cx; LONG cy; } FINDEXISTINGCURICONPARAM;
typedef struct _CURICON_OBJECT { struct _CURICON_OBJECT *pcurNext; RTL_ATOM atomModName; UNICODE_STRING strName; BOOL Icon; HICON Handle; } CURICON_OBJECT, *PCURICON_OBJECT;
typedef struct { PCURICON_OBJECT pCursorCache; } PROCESSINFO, *PPROCESSINFO;

static sigjmp_buf Frame;
static volatile int Depth;
static FINDEXISTINGCURICONPARAM *Unreadable;
static PROCESSINFO Process;
static PCURICON_OBJECT gcurFirst;
static PVOID gAtomTable;
static int Entered, Searched;
static ULONG LastError;

#define _SEH2_TRY if (!sigsetjmp(Frame, 1)) { Depth++; do
#define _SEH2_EXCEPT(x) while (0); Depth--; } else
#define _SEH2_END
#define _SEH2_YIELD(x) x
#define _SEH2_GetExceptionCode() STATUS_ACCESS_VIOLATION
static void ProbeForRead(const void *Address, ULONG Length, ULONG Alignment)
{
    if (Address == Unreadable)
    {
        Depth--;
        siglongjmp(Frame, 1);
    }
}
static PPROCESSINFO PsGetCurrentProcessWin32Process(void) { return &Process; }
static NTSTATUS ProbeAndCaptureUnicodeStringOrAtom(PUNICODE_STRING Out, PUNICODE_STRING In) { *Out = *In; return STATUS_SUCCESS; }
static NTSTATUS ProbeAndCaptureUnicodeString(PUNICODE_STRING Out, int Mode, PUNICODE_STRING In) { *Out = *In; return STATUS_SUCCESS; }
static void ReleaseCapturedUnicodeString(PUNICODE_STRING String, int Mode) { }
static NTSTATUS RtlLookupAtomInAtomTable(PVOID Table, PWSTR Name, RTL_ATOM *Atom) { *Atom = 5; return STATUS_SUCCESS; }
static int RtlCompareUnicodeString(PUNICODE_STRING a, PUNICODE_STRING b, BOOL CaseInsensitive) { return 1; }
static void UserEnterShared(void) { Entered++; }
static void UserLeave(void) { }
static BOOL is_icon(PCURICON_OBJECT Object) { Searched++; return Object->Icon; }
#define UserHMGetHandle(o) ((o)->Handle)
static void ExFreePoolWithTag(PVOID p, ULONG t) { }
static void EngSetLastError(ULONG Error) { LastError = Error; }
static void SetLastNtError(NTSTATUS Status) { LastError = (ULONG)Status; }
'''

MAIN = r'''
int main(int argc, char **argv)
{
    static FINDEXISTINGCURICONPARAM Bad, Good = { TRUE, 32, 32 };
    static CURICON_OBJECT Cached = { NULL, 5, { 0, 0, (PWSTR)(uintptr_t)0x10 }, TRUE, (HICON)0x1234 };
    UNICODE_STRING Module = { 2, 2, (PWSTR)u"m" }, Resource = { 0, 0, (PWSTR)(uintptr_t)0x10 };
    int Checks = 0, Failures = 0;
    HICON Found;

#define CHECK(c, what) do { Checks++; if (!(c)) { Failures++; printf("FAIL %s\n", what); } } while (0)
    Process.pCursorCache = &Cached;
    Found = NtUserFindExistingCursorIcon(&Module, &Resource, &Good);
    CHECK(Found == (HICON)0x1234, "a cached icon is found");

    Unreadable = &Bad;
    Entered = Searched = 0;
    Found = NtUserFindExistingCursorIcon(&Module, &Resource, &Bad);
    CHECK(Found == NULL, "parameters that cannot be read find nothing");
    CHECK(Entered == 0 && Searched == 0, "parameters that cannot be read do not start a search");
    printf("%d checks, %d failures\n", Checks, Failures);
    return Failures != 0;
}
'''

match = re.search(r'^HICON\s*\n\w+\s*\nNtUserFindExistingCursorIcon\(.*?^\}\n', source, re.S | re.M)
if not match:
    raise SystemExit('FAIL NtUserFindExistingCursorIcon not found')
program = PREFIX + match.group(0) + MAIN
with tempfile.TemporaryDirectory() as folder:
    c = pathlib.Path(folder) / 'test.c'
    exe = pathlib.Path(folder) / 'test'
    c.write_text(program)
    build = subprocess.run([args.cc, '-std=gnu11', '-g', '-Wno-incompatible-pointer-types', str(c), '-o', str(exe)],
                           capture_output=True, text=True)
    if build.returncode:
        print(build.stderr[:4000])
        raise SystemExit('FAIL the test does not compile')
    run = subprocess.run([str(exe)], capture_output=True, text=True)
    print(run.stdout, end='')
    raise SystemExit(run.returncode)
