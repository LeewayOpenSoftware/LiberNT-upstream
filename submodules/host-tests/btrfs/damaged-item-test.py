# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Adding a name to an item that does not fit its leaf is refused
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
from pathlib import Path
import re
import subprocess
import tempfile


def function(source: str, name: str) -> str:
    for match in re.finditer(r"\n" + name + r"\(\n", source):
        body = source.index("\n{\n", match.start())
        if source.find(";", match.start(), body) != -1:
            continue
        start = source.rindex("\n\n", 0, match.start()) + 2
        return source[start:source.index("\n}\n", body) + 3]
    raise LookupError(name)


parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--cc", required=True)
args = parser.parse_args()
btrfs = args.root / "drivers/filesystems/btrfs"
fmt = (btrfs / "btrfsfmt.h").read_text()
tree = (btrfs / "tree.c").read_text()
cow = (btrfs / "cow.c").read_text()
modify = (btrfs / "modify.c").read_text()

fixture = r"""
#include <setjmp.h>
#include <signal.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define _In_
#define _Out_
#define _Inout_
#define _In_reads_bytes_(x)
typedef void VOID, *PVOID;
typedef unsigned char UCHAR, BOOLEAN, *PUCHAR;
typedef char CHAR;
typedef uint16_t USHORT;
typedef uint32_t ULONG, *PULONG;
typedef int32_t LONG, NTSTATUS;
typedef uint64_t ULONGLONG;
typedef int64_t LONGLONG;
typedef size_t SIZE_T;
#define FIELD_OFFSET(t, f) offsetof(t, f)
#define C_ASSERT(e) _Static_assert(e, #e)
#define RTL_FIELD_SIZE(t, f) sizeof(((t *)0)->f)
#define TRUE 1
#define FALSE 0
#define RtlCopyMemory memcpy
#define RtlMoveMemory memmove
#define RtlZeroMemory(d, n) memset((d), 0, (n))
#define ASSERT(x) ((void)0)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS ((NTSTATUS)0)
#define STATUS_DISK_FULL ((NTSTATUS)0xC000007F)
#define STATUS_FILE_CORRUPT_ERROR ((NTSTATUS)0xC0000102)
""" + fmt.replace("#pragma once\n", "") + r"""
#define BTRFS_MAX_LEVEL 8
typedef struct { int Dummy; } BTRFS_LIVE_ROOT, *PBTRFS_LIVE_ROOT;
typedef struct { BOOLEAN Dirty; PBTRFS_HEADER Header; } BTRFS_NODE, *PBTRFS_NODE;
typedef struct { PBTRFS_NODE Nodes[BTRFS_MAX_LEVEL]; ULONG Slots[BTRFS_MAX_LEVEL]; UCHAR Levels; } BTRFS_PATH, *PBTRFS_PATH;
typedef struct { ULONG NodeSize; ULONGLONG TransId; } BTRFS_VCB, *PBTRFS_VCB;

static int Checks, Failures;
static const char *Case;
#define CHECK(x) do { Checks++; if (!(x)) { \
    Failures++; fprintf(stderr, "%s: line %d: %s\n", Case, __LINE__, #x); \
} } while (0)

#define NODE_SIZE 4096
#define GUARD 256
static UCHAR Space[GUARD + NODE_SIZE + GUARD];
static BTRFS_NODE Leaf;
static int Inserts;
static ULONG BtrfsNameHash(const CHAR *Name, SIZE_T Length) { (void)Name; (void)Length; return 0x1234; }
static NTSTATUS BtrfsSearchForWrite(PBTRFS_VCB Vcb, PBTRFS_LIVE_ROOT Live, PBTRFS_KEY Key, LONG Room, PBTRFS_PATH Path)
{
    (void)Vcb; (void)Live; (void)Key; (void)Room;
    memset(Path, 0, sizeof(*Path));
    Path->Nodes[0] = &Leaf;
    return STATUS_SUCCESS;
}
static VOID BtrfsReleasePath(PBTRFS_VCB Vcb, PBTRFS_PATH Path) { (void)Vcb; (void)Path; }
static NTSTATUS BtrfsInsertItem(PBTRFS_VCB Vcb, PBTRFS_LIVE_ROOT Live, PBTRFS_KEY Key, const VOID *Data, ULONG Size, PVOID *Out)
{
    (void)Vcb; (void)Live; (void)Key; (void)Data; (void)Size; (void)Out;
    Inserts++;
    return STATUS_SUCCESS;
}
"""
fixture += function(tree, "BtrfsCompareKeys") + function(tree, "BtrfsItems") + function(tree, "BtrfsPathItem")
fixture += function(tree, "BtrfsPathItemData")
fixture += "#define BTRFS_LEAF_DATA(Vcb) ((Vcb)->NodeSize - (ULONG)sizeof(BTRFS_HEADER))\n"
fixture += function(cow, "BtrfsLeafItems") + function(cow, "BtrfsLeafData") + function(cow, "BtrfsLeafDataEnd")
fixture += function(cow, "BtrfsLeafFree") + function(cow, "BtrfsResizeItemAt")
fixture += function(modify, "BtrfsFillDirItem") + function(modify, "BtrfsAddDirEntries") + function(modify, "BtrfsAddInodeRef")
fixture += r"""
static sigjmp_buf Fault;
static void OnFault(int Signal) { (void)Signal; siglongjmp(Fault, 1); }

static void BuildLeaf(PBTRFS_VCB Vcb, ULONGLONG ObjectId, UCHAR Type, ULONGLONG Offset, ULONG ItemOffset, ULONG ItemSize)
{
    PBTRFS_ITEM Item;

    memset(Space, 0xA5, sizeof(Space));
    memset(Space + GUARD, 0, NODE_SIZE);
    Leaf.Dirty = TRUE;
    Leaf.Header = (PBTRFS_HEADER)(Space + GUARD);
    Leaf.Header->ItemCount = 1;
    Item = (PBTRFS_ITEM)(Leaf.Header + 1);
    Item->Key.ObjectId = ObjectId;
    Item->Key.Type = Type;
    Item->Key.Offset = Offset;
    Item->Offset = ItemOffset;
    Item->Size = ItemSize;
    Vcb->NodeSize = NODE_SIZE;
}

static int GuardsIntact(void)
{
    ULONG i;
    for (i = 0; i < GUARD; i++)
        if (Space[i] != 0xA5 || Space[GUARD + NODE_SIZE + i] != 0xA5)
            return 0;
    return 1;
}

int main(void)
{
    BTRFS_VCB Vcb = { 0, 7 };
    BTRFS_LIVE_ROOT Live;
    ULONG DataArea = NODE_SIZE - (ULONG)sizeof(BTRFS_HEADER);
    volatile NTSTATUS Status;
    volatile int Faulted;

    signal(SIGSEGV, OnFault);
    signal(SIGBUS, OnFault);

    Case = "directory item that ends past its leaf";
    BuildLeaf(&Vcb, 256, BTRFS_DIR_ITEM_KEY, 0x1234, DataArea + 8, 8);
    Status = 0;
    Faulted = sigsetjmp(Fault, 1);
    if (!Faulted)
        Status = BtrfsAddDirEntries(&Vcb, &Live, 256, 2, 257, 1, "name", 4);
    CHECK(!Faulted && Status == STATUS_FILE_CORRUPT_ERROR);
    CHECK(GuardsIntact());

    Case = "inode reference that ends past its leaf";
    BuildLeaf(&Vcb, 257, BTRFS_INODE_REF_KEY, 256, DataArea + 8, 8);
    Status = 0;
    Faulted = sigsetjmp(Fault, 1);
    if (!Faulted)
        Status = BtrfsAddInodeRef(&Vcb, &Live, 257, 256, 2, "name", 4);
    CHECK(!Faulted && Status == STATUS_FILE_CORRUPT_ERROR);
    CHECK(GuardsIntact());

    Case = "directory item that fits its leaf";
    BuildLeaf(&Vcb, 256, BTRFS_DIR_ITEM_KEY, 0x1234, DataArea - 64, 64);
    Inserts = 0;
    Status = BtrfsAddDirEntries(&Vcb, &Live, 256, 2, 257, 1, "name", 4);
    CHECK(Status == STATUS_SUCCESS && Inserts == 1 && GuardsIntact());
    CHECK(((PBTRFS_ITEM)(Leaf.Header + 1))->Size == 64 + BTRFS_DIR_ITEM_FIXED_SIZE + 4);

    printf("btrfs damaged item: %d checks, %d failures\n", Checks, Failures);
    return Failures ? 1 : 0;
}
"""

with tempfile.TemporaryDirectory() as directory:
    source = Path(directory) / "test.c"
    program = Path(directory) / "test"
    source.write_text(fixture)
    subprocess.run([args.cc, "-std=c11", "-D_XOPEN_SOURCE=700", "-D_DARWIN_C_SOURCE", "-Wall", "-Wno-unused-function",
                    "-Wno-pragma-pack", "-o", str(program), str(source)], check=True)
    raise SystemExit(subprocess.run([str(program)]).returncode)
