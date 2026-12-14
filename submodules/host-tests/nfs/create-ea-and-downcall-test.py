# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     NFS creates refuse a short NfsV3Attributes value and a downcall without memory reports a failure
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
from pathlib import Path
import re
import subprocess
import tempfile


parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--cc", required=True)
args = parser.parse_args()
nfs = (args.root / "drivers/filesystems/nfs/nfs41_driver.c").read_text()

names = nfs[nfs.index("DECLARE_CONST_ANSI_STRING(NfsV3Attributes"):nfs.index("} nfs3_attrs;") + len("} nfs3_attrs;")] + "\n"
check = nfs.index("NTSTATUS check_nfs41_create_args(")
ea = nfs.index("    if (ea) {\n", nfs.index("FILE_DELETE_ON_CLOSE", check))
ea_block = nfs[ea:nfs.index("\nout:\n    return status;\n}\n", ea) + len("\nout:\n    return status;\n}\n")]
down = nfs.index("NTSTATUS nfs41_downcall(")
body = nfs.index("\n{\n", down) + 3
failed = re.compile(r"    if \(tmp == NULL\)(?: goto out;\n|\s*\{\n(?:.*\n)*?\s*\}\n)").search(nfs, body)
down_block = nfs[body:failed.end()] + "\nout:\n    return status;\n}\n"

fixture = r"""
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define IN
#define INLINE inline
typedef void VOID, *PVOID;
typedef unsigned char UCHAR, BOOLEAN;
typedef char CHAR, *PCHAR;
typedef int BOOL;
typedef uint16_t USHORT;
typedef uint32_t ULONG, DWORD;
typedef int32_t NTSTATUS;
typedef int64_t LONGLONG;
typedef union { LONGLONG QuadPart; } LARGE_INTEGER;
typedef struct { USHORT Length, MaximumLength; PCHAR Buffer; } ANSI_STRING;
typedef struct { ULONG NextEntryOffset; UCHAR Flags; UCHAR EaNameLength; USHORT EaValueLength; CHAR EaName[1]; } FILE_FULL_EA_INFORMATION, *PFILE_FULL_EA_INFORMATION;
typedef struct { ULONG FileSystemAttributes; } FILE_FS_ATTRIBUTE_INFORMATION, *PFILE_FS_ATTRIBUTE_INFORMATION;
typedef struct _LIST_ENTRY { struct _LIST_ENTRY *Flink, *Blink; } LIST_ENTRY, *PLIST_ENTRY;
typedef struct { struct { struct { struct { ULONG EaLength; } Create; } Parameters; } *CurrentIrpSp;
                 struct { union { struct { ULONG InputBufferLength; unsigned char *pInputBuffer; } IoCtl; } ParamsFor; } LowIoContext; } RX_CONTEXT, *PRX_CONTEXT;
typedef struct nfs41_updowncall_entry { int Opaque; } nfs41_updowncall_entry;
#define TRUE 1
#define FALSE 0
#define STATUS_SUCCESS ((NTSTATUS)0)
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xC000000D)
#define STATUS_EAS_NOT_SUPPORTED ((NTSTATUS)0xC000004F)
#define STATUS_INSUFFICIENT_RESOURCES ((NTSTATUS)0xC000009A)
#define FILE_SUPPORTS_EXTENDED_ATTRIBUTES 0x00800000
#define NonPagedPool 0
#define NFS41_MM_POOLTAG_DOWN 0
#define DECLARE_CONST_ANSI_STRING(n, s) static const ANSI_STRING n = { sizeof(s) - 1, sizeof(s), (PCHAR)(s) }
static size_t RtlCompareMemory(const void *a, const void *b, size_t n) { size_t i = 0; while (i < n && ((const char *)a)[i] == ((const char *)b)[i]) i++; return i; }
static VOID print_hexbuf(int level, unsigned char *title, unsigned char *buf, ULONG len) { (void)level; (void)title; (void)buf; (void)len; }
static PVOID RxAllocatePoolWithTag(int Type, size_t Size, ULONG Tag) { (void)Type; (void)Size; (void)Tag; return NULL; }

static int Checks, Failures;
static const char *Case;
#define CHECK(x) do { Checks++; if (!(x)) { \
    Failures++; fprintf(stderr, "%s: line %d: %s\n", Case, __LINE__, #x); \
} } while (0)
""" + names + r"""
static NTSTATUS CheckEa(PFILE_FULL_EA_INFORMATION ea, PFILE_FS_ATTRIBUTE_INFORMATION FsAttrs, PRX_CONTEXT RxContext)
{
    NTSTATUS status = STATUS_SUCCESS;

""" + ea_block + r"""
static NTSTATUS Downcall(PRX_CONTEXT RxContext)
{
""" + down_block.replace("PLOWIO_CONTEXT LowIoContext = &RxContext->LowIoContext;",
                         "__typeof__(RxContext->LowIoContext) *LowIoContext = &RxContext->LowIoContext;") + r"""
static PFILE_FULL_EA_INFORMATION BuildEa(void *Buffer, USHORT ValueLength)
{
    PFILE_FULL_EA_INFORMATION Ea = Buffer;
    memset(Buffer, 0, 256);
    Ea->EaNameLength = (UCHAR)strlen("NfsV3Attributes");
    Ea->EaValueLength = ValueLength;
    memcpy(Ea->EaName, "NfsV3Attributes", Ea->EaNameLength + 1);
    return Ea;
}

int main(void)
{
    static union { char Bytes[256]; ULONG Align; } Buffer;
    FILE_FS_ATTRIBUTE_INFORMATION Attributes = { 0 };
    RX_CONTEXT Context;
    unsigned char Input[64] = { 0 };

    memset(&Context, 0, sizeof(Context));
    Case = "NfsV3Attributes value shorter than nfs3_attrs";
    CHECK(CheckEa(BuildEa(&Buffer, 0), &Attributes, &Context) == STATUS_INVALID_PARAMETER);
    CHECK(CheckEa(BuildEa(&Buffer, sizeof(nfs3_attrs) - 1), &Attributes, &Context) == STATUS_INVALID_PARAMETER);

    Case = "NfsV3Attributes value that holds nfs3_attrs";
    CHECK(CheckEa(BuildEa(&Buffer, sizeof(nfs3_attrs)), &Attributes, &Context) == STATUS_SUCCESS);

    Case = "downcall entry that cannot be allocated";
    Context.LowIoContext.ParamsFor.IoCtl.InputBufferLength = sizeof(Input);
    Context.LowIoContext.ParamsFor.IoCtl.pInputBuffer = Input;
    CHECK(Downcall(&Context) != STATUS_SUCCESS);

    printf("nfs create ea and downcall: %d checks, %d failures\n", Checks, Failures);
    return Failures ? 1 : 0;
}
"""

with tempfile.TemporaryDirectory() as directory:
    source = Path(directory) / "test.c"
    program = Path(directory) / "test"
    source.write_text(fixture)
    subprocess.run([args.cc, "-std=gnu11", "-Wall", "-Wno-unused-function", "-Wno-unused-variable", "-Wno-unused-label",
                    "-Wno-unused-but-set-variable", "-o", str(program), str(source)], check=True)
    raise SystemExit(subprocess.run([str(program)]).returncode)
