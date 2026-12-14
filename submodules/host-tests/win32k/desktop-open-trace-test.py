#!/usr/bin/env python3
# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that opening an existing desktop does not read the caller's attributes after they were captured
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
source = (pathlib.Path(args.root) / 'subsystems/win/win32k/user/ntuser/desktop.c').read_text()

PREFIX = r'''
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#define TRUE 1
#define FALSE 0
#define FASTCALL
#define IN
#define OUT
#define OPTIONAL
#define ASSERT(x) ((void)0)
#define STATUS_SUCCESS 0
#define STATUS_UNSUCCESSFUL ((NTSTATUS)0xC0000001)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define KernelMode 0
#define UserMode 1
#define TIF_DISABLEHOOKS 0x10
#define FNID_DESKTOP 0x29d
#define FNID_MESSAGEWND 0x2a6
#define WS_POPUP 0x80000000u
#define WS_CLIPSIBLINGS 0x04000000u
#define WS_CLIPCHILDREN 0x02000000u
#define WS_VISIBLE 0x10000000u
#define SM_XVIRTUALSCREEN 76
#define SM_YVIRTUALSCREEN 77
#define SM_CXVIRTUALSCREEN 78
#define SM_CYVIRTUALSCREEN 79
#define ICLS_HWNDMESSAGE 3
#define WINVER 0x0A00
#define WC_DESKTOP ((PWSTR)(uintptr_t)0x8001)
#define MAKEINTATOM(a) ((PWSTR)(uintptr_t)(a))
#define RtlZeroMemory(p, n) memset((p), 0, (n))
typedef void *PVOID, *HDESK, *HANDLE, *HINSTANCE, *LPDEVMODEW, *POBJECT_TYPE;
typedef HANDLE *PHANDLE;
typedef int BOOL, NTSTATUS, LONG;
typedef unsigned char BOOLEAN;
typedef unsigned int ULONG, DWORD, ACCESS_MASK;
typedef unsigned short USHORT, WCHAR, *PWSTR;
typedef const WCHAR *LPCWSTR;
typedef char KPROCESSOR_MODE;
typedef struct { USHORT Length, MaximumLength; PWSTR Buffer; } UNICODE_STRING, *PUNICODE_STRING;
typedef struct { ULONG Length; HANDLE RootDirectory; PUNICODE_STRING ObjectName; ULONG Attributes; } OBJECT_ATTRIBUTES, *POBJECT_ATTRIBUTES;
typedef struct { ULONG Length, MaximumLength; PVOID Buffer; } LARGE_STRING;
typedef struct { LONG left, top, right, bottom; } RECTL;
typedef struct { DWORD dwTIFlags; } CLIENTINFO;
typedef struct { ULONG TIF_flags; CLIENTINFO *pClientInfo; } THREADINFO, *PTHREADINFO;
typedef struct _WND { struct { PTHREADINFO pti; HANDLE h; } head; ULONG fnid; RECTL rcWindow, rcClient; } WND, *PWND;
typedef struct { PWND spwnd; } DESKTOPINFO;
typedef struct { HANDLE DesktopWindow; DESKTOPINFO *pDeskInfo; PWND spwndMessage; } DESKTOP, *PDESKTOP;
typedef struct { int Class; } CLS, *PCLS;
typedef struct { LONG x, y, cx, cy; ULONG style; HINSTANCE hInstance; LPCWSTR lpszName, lpszClass; } CREATESTRUCTW;
typedef struct { USHORT atomSysClass[8]; } SERVERINFO;

static SERVERINFO ServerInfo, *gpsi = &ServerInfo;
static HINSTANCE hModClient;
static POBJECT_TYPE ExDesktopObjectType;
static CLIENTINFO Client;
static THREADINFO Thread = { 0, &Client };
static int Closed, Dereferenced;

static void Trace(const char *Format, ...) { va_list a; va_start(a, Format); (void)va_arg(a, void *); va_end(a); }
#define TRACE(...) Trace(__VA_ARGS__, 0)
#define ERR(...) Trace(__VA_ARGS__, 0)
static BOOL UserIsEnteredExclusive(void) { return TRUE; }
static PTHREADINFO PsGetCurrentThreadWin32Thread(void) { return &Thread; }
static PVOID UserGetDesktopThread(void) { return &Thread; }
static NTSTATUS ObOpenObjectByName(POBJECT_ATTRIBUTES Attributes, POBJECT_TYPE Type, KPROCESSOR_MODE Mode, PVOID State, ACCESS_MASK Access, PVOID Context, HANDLE *Handle);
static NTSTATUS ObReferenceObjectByHandle(HANDLE h, ACCESS_MASK a, POBJECT_TYPE t, KPROCESSOR_MODE m, PVOID *o, PVOID i) { return STATUS_UNSUCCESSFUL; }
static PCLS IntGetAndReferenceClass(PUNICODE_STRING Name, HINSTANCE Instance, BOOL Desktop) { return NULL; }
static LONG UserGetSystemMetrics(int Index) { return 0; }
static PWND IntCreateWindow(CREATESTRUCTW *Cs, LARGE_STRING *Name, PCLS Class, PWND Parent, PWND Owner, PVOID Menu, PDESKTOP Desktop, DWORD Version) { return NULL; }
static void RECTL_vSetRect(RECTL *r, LONG a, LONG b, LONG c, LONG d) { }
#define UserHMGetHandle(w) ((w)->head.h)
static void IntSetStyle(PWND w, ULONG set, ULONG clear) { }
static void ObDereferenceObject(PVOID o) { Dereferenced++; }
static void ObCloseHandle(HANDLE h, KPROCESSOR_MODE m) { Closed++; }
static void SetLastNtError(NTSTATUS s) { }

static POBJECT_ATTRIBUTES Callers;
static void Fault(int Signal)
{
    static const char Text[] = "FAIL the attributes of the caller are read after the open\n";
    (void)!write(1, Text, sizeof(Text) - 1);
    _exit(1);
}
static NTSTATUS ObOpenObjectByName(POBJECT_ATTRIBUTES Attributes, POBJECT_TYPE Type, KPROCESSOR_MODE Mode, PVOID State, ACCESS_MASK Access, PVOID Context, HANDLE *Handle)
{
    *(BOOLEAN *)Context = FALSE;
    *Handle = (HANDLE)0x44;
    mprotect(Callers, (size_t)getpagesize(), PROT_NONE);
    return STATUS_SUCCESS;
}
'''

MAIN = r'''
int main(void)
{
    HDESK Desktop = NULL;
    NTSTATUS Status;
    int Checks = 0, Failures = 0;

    signal(SIGSEGV, Fault);
    signal(SIGBUS, Fault);
    Callers = mmap(NULL, (size_t)getpagesize(), PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    Callers->Length = sizeof(*Callers);
    Status = IntCreateDesktop(&Desktop, Callers, UserMode, NULL, NULL, 0, 0x1ff);
#define CHECK(c, what) do { Checks++; if (!(c)) { Failures++; printf("FAIL %s\n", what); } } while (0)
    CHECK(Status == STATUS_SUCCESS, "an existing desktop is opened");
    CHECK(Desktop == (HDESK)0x44, "the handle of the existing desktop is returned");
    CHECK(Closed == 0 && Dereferenced == 0, "the handle is kept and nothing is dereferenced");
    CHECK(!(Thread.TIF_flags & TIF_DISABLEHOOKS), "hooks are turned on again");
    printf("%d checks, %d failures\n", Checks, Failures);
    return Failures != 0;
}
'''

match = re.search(r'^NTSTATUS\s*\nFASTCALL\s*\nIntCreateDesktop\(.*?^\}\n', source, re.S | re.M)
if not match:
    raise SystemExit('FAIL IntCreateDesktop not found')
program = PREFIX + match.group(0) + MAIN
with tempfile.TemporaryDirectory() as folder:
    c = pathlib.Path(folder) / 'test.c'
    exe = pathlib.Path(folder) / 'test'
    c.write_text(program)
    build = subprocess.run([args.cc, '-std=gnu11', '-g', '-Wno-incompatible-pointer-types', '-Wno-int-conversion',
                            str(c), '-o', str(exe)], capture_output=True, text=True)
    if build.returncode:
        print(build.stderr[:4000])
        raise SystemExit('FAIL the test does not compile')
    run = subprocess.run([str(exe)], capture_output=True, text=True)
    print(run.stdout, end='')
    if run.returncode and 'checks' not in run.stdout:
        print('1 checks, 1 failures')
    raise SystemExit(run.returncode != 0)
