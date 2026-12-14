# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that device interface names too long for a counted string are refused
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
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>
#define _In_
#define _In_opt_
#define _Out_
#define CONST const
#define VOID void
#define TRUE 1
#define FALSE 0
#define PAGED_CODE() ((void)0)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS 0
#define STATUS_BUFFER_TOO_SMALL ((NTSTATUS)0xC0000023)
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xC000000D)
#define STATUS_INSUFFICIENT_RESOURCES ((NTSTATUS)0xC000009A)
#define MAXUSHORT 0xffff
#define OBJ_NAME_PATH_SEPARATOR ((WCHAR)L'\\')
#define PagedPool 1
#define TAG_IO_NAME 0
#define RtlCopyMemory(d, s, n) memcpy((d), (s), (n))
#define wcslen TestWcslen
typedef int NTSTATUS, BOOLEAN;
typedef unsigned int ULONG;
typedef unsigned short USHORT, WCHAR, *PWCHAR;
typedef const WCHAR *PCWSTR;
typedef struct { unsigned int Data1; unsigned short Data2, Data3; unsigned char Data4[8]; } GUID;
typedef struct { USHORT Length, MaximumLength; PWCHAR Buffer; } UNICODE_STRING, *PUNICODE_STRING;
typedef const UNICODE_STRING *PCUNICODE_STRING;

static size_t TestWcslen(PCWSTR Text) { size_t n = 0; while (Text[n]) n++; return n; }
static void RtlInitEmptyUnicodeString(PUNICODE_STRING String, PWCHAR Buffer, USHORT Size)
{
    String->Buffer = Buffer;
    String->Length = 0;
    String->MaximumLength = Size;
}
static NTSTATUS RtlAppendUnicodeStringToString(PUNICODE_STRING Destination, PCUNICODE_STRING Source)
{
    if ((ULONG)Destination->Length + Source->Length > Destination->MaximumLength)
        return STATUS_BUFFER_TOO_SMALL;
    memcpy((char *)Destination->Buffer + Destination->Length, Source->Buffer, Source->Length);
    Destination->Length += Source->Length;
    if (Destination->Length + sizeof(WCHAR) <= Destination->MaximumLength)
        Destination->Buffer[Destination->Length / sizeof(WCHAR)] = 0;
    return STATUS_SUCCESS;
}
static NTSTATUS RtlAppendUnicodeToString(PUNICODE_STRING Destination, PCWSTR Source)
{
    UNICODE_STRING String;
    String.Buffer = (PWCHAR)Source;
    String.Length = String.MaximumLength = (USHORT)(TestWcslen(Source) * sizeof(WCHAR));
    return RtlAppendUnicodeStringToString(Destination, &String);
}
static NTSTATUS RtlStringFromGUID(const GUID *Guid, PUNICODE_STRING String)
{
    static const char Text[] = "{6BDD1FC6-810F-11D0-BEC7-08002BE2092F}";
    size_t i;
    String->Buffer = malloc(sizeof(Text) * sizeof(WCHAR));
    for (i = 0; i < sizeof(Text); i++)
        String->Buffer[i] = Text[i];
    String->Length = (USHORT)((sizeof(Text) - 1) * sizeof(WCHAR));
    String->MaximumLength = (USHORT)(sizeof(Text) * sizeof(WCHAR));
    return STATUS_SUCCESS;
}
static void RtlFreeUnicodeString(PUNICODE_STRING String) { free(String->Buffer); }
static void *ExAllocatePoolZero(int Type, size_t Size, ULONG Tag)
{
    size_t Page = getpagesize(), Pages = (Size + Page - 1) / Page + 1;
    char *Block = mmap(NULL, Pages * Page, PROT_READ | PROT_WRITE, MAP_ANON | MAP_PRIVATE, -1, 0);
    if (Block == MAP_FAILED)
        return NULL;
    mprotect(Block + (Pages - 1) * Page, Page, PROT_NONE);
    return Block + (Pages - 1) * Page - ((Size + 1) & ~(size_t)1);
}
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

static void Fill(PUNICODE_STRING String, USHORT Bytes, WCHAR Character)
{
    USHORT i;
    String->Buffer = malloc(Bytes + sizeof(WCHAR));
    for (i = 0; i < Bytes / sizeof(WCHAR); i++)
        String->Buffer[i] = Character;
    String->Length = String->MaximumLength = Bytes;
}

static int Child(int Case)
{
    static const GUID Guid;
    UNICODE_STRING Instance, Reference, Name;
    NTSTATUS Status;

    if (Case == 0)
    {
        static const WCHAR Expected[] = L"\\??\\ROOT#X#0000#{6BDD1FC6-810F-11D0-BEC7-08002BE2092F}\\ref";
        static WCHAR Path[] = L"ROOT\\X\\0000";
        static WCHAR Ref[] = L"ref";
        Instance.Buffer = Path;
        Instance.Length = Instance.MaximumLength = sizeof(Path) - sizeof(WCHAR);
        Reference.Buffer = Ref;
        Reference.Length = Reference.MaximumLength = sizeof(Ref) - sizeof(WCHAR);
        Status = IopBuildInterfaceName(&Instance, &Guid, &Reference, FALSE, &Name);
        return Status == STATUS_SUCCESS && Name.Length == sizeof(Expected) - sizeof(WCHAR) &&
               !memcmp(Name.Buffer, Expected, Name.Length) ? 0 : 2;
    }
    if (Case == 1)
    {
        Fill(&Instance, 400, 'I');
        Fill(&Reference, 65200, 'r');
        Status = IopBuildInterfaceName(&Instance, &Guid, &Reference, FALSE, &Name);
        return Status == STATUS_INVALID_PARAMETER ? 0 : 2;
    }
    Fill(&Reference, 65534, 'r');
    Status = IopBuildReferenceKeyName(&Reference, L"\\Control", &Name);
    return Status == STATUS_INVALID_PARAMETER ? 0 : 2;
}

static void Run(int Case, const char *Crash, const char *Wrong)
{
    pid_t Pid = fork();
    int Status;

    if (!Pid)
        _exit(Child(Case));
    waitpid(Pid, &Status, 0);
    if (!WIFEXITED(Status))
        Check(0, Crash);
    else
        Check(WEXITSTATUS(Status) == 0, Wrong);
}

int main(void)
{
    Run(0, "building an ordinary interface link name crashed", "an ordinary interface link name was not built");
    Run(1, "an interface link name longer than a counted string holds overran its buffer",
        "an interface link name longer than a counted string holds was not refused");
    Run(2, "a reference key name longer than a counted string holds overran its buffer",
        "a reference key name longer than a counted string holds came back cut short");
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
source = (options.root / 'ntos/io/pnpmgr/devinterface.c').read_text(errors='replace').replace('\r\n', '\n')
code = PREFIX + function(source, 'IopBuildInterfaceName') + function(source, 'IopBuildReferenceKeyName') + MAIN
with tempfile.TemporaryDirectory() as temp:
    path, binary = Path(temp) / 'test.c', Path(temp) / 'test'
    path.write_text(code)
    subprocess.run([options.cc, '-std=gnu11', '-w', '-fshort-wchar', '-Werror=implicit-function-declaration',
                    '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
