/*
 * PROJECT:     LiberNT host-native tests
 * LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
 * PURPOSE:     Search permission of the Linux subsystem's path lookup when an allocation fails
 * COPYRIGHT:   Copyright 2026 LiberNT
 */

#include "subsystems/linux/lxcore/lxcore.h"
#include <hostrt.h>

static LX_MOUNT Mount;
static LX_INSTANCE Instance;
static LX_NS UserNs;
static LX_PROCESS Process;
static LX_FILE Files[2];
static LONG DirFd = LX_AT_FDCWD;
static ULONG Allocations, FailAllocation;
static LONG Allocated;

static const struct { PCSTR Path, Target; ULONG Mode; } Nodes[] =
{
    { "/", NULL, LX_S_IFDIR | 0755 }, { "/open", NULL, LX_S_IFDIR | 0755 }, { "/closed", NULL, LX_S_IFDIR | 0700 },
    { "/open/file", NULL, LX_S_IFREG | 0644 }, { "/closed/file", NULL, LX_S_IFREG | 0644 },
    { "/open/link", "/closed/file", LX_S_IFLNK | 0777 }, { "/open/relative", "../closed/file", LX_S_IFLNK | 0777 },
    { "/open/dir", "/closed", LX_S_IFLNK | 0777 }, { "/open/good", "file", LX_S_IFLNK | 0777 }
};

PVOID
LxAlloc(SIZE_T Size)
{
    if (++Allocations == FailAllocation)
        return NULL;
    Allocated++;
    return calloc(1, Size);
}

PVOID
LxAllocString(SIZE_T Size)
{
    return LxAlloc(Size);
}

VOID
LxFree(PVOID Buffer)
{
    if (Buffer != NULL)
        Allocated--;
    free(Buffer);
}

PSTR
LxStrDup(PCSTR String)
{
    PSTR Copy = LxAllocString(strlen(String) + 1);

    return Copy != NULL ? strcpy(Copy, String) : NULL;
}

PSTR
LxProcessRoot(PLX_PROCESS Owner)
{
    return LxStrDup("/");
}

PSTR
LxProcessCwd(PLX_PROCESS Owner)
{
    return LxStrDup("/open");
}

PLX_THREAD
LxCurrentThread(VOID)
{
    return NULL;
}

PLX_CRED
LxProcessCred(PLX_PROCESS Owner)
{
    return &Owner->Cred;
}

PLX_NS
LxCredUserNs(PLX_PROCESS Owner)
{
    return &UserNs;
}

BOOLEAN
LxCapable(PLX_PROCESS Owner, ULONG Capability)
{
    return FALSE;
}

LONG
LxPermission(PLX_PROCESS Owner, ULONG Mode, ULONG Uid, ULONG Gid, ULONG Mask)
{
    return (Mode & Mask) == Mask ? 0 : -LX_EACCES;
}

PLX_FILE
LxFdGet(PLX_PROCESS Owner, LONG Fd)
{
    if (Fd < 0 || Fd >= RTL_NUMBER_OF(Files))
        return NULL;
    Files[Fd].RefCount++;
    return &Files[Fd];
}

VOID
LxFileDereference(PLX_FILE File)
{
    File->RefCount--;
}

static PSTR
LxFileLookupBase(PLX_PROCESS Owner, PLX_FILE File, PBOOLEAN Foreign)
{
    HOST_CHECK(File->Type == LX_S_IFDIR);
    return LxStrDup(File->Path);
}

VOID
LxNodeFree(PLX_NODE Node)
{
    LxFree(Node->Path);
    LxFree(Node->NtPath.Buffer);
    memset(Node, 0, sizeof(*Node));
}

static LONG
LxLookupFinish(PLX_PROCESS Owner, PLX_NODE Node, PSTR Path, BOOLEAN Exists, ULONG Type, PSTR LinkTarget)
{
    Node->Path = Path;
    Node->Mount = &Mount;
    Node->NtPath.Buffer = LxAlloc(sizeof(WCHAR));
    if (Node->NtPath.Buffer != NULL)
        return 0;
    LxNodeFree(Node);
    return -LX_ENOMEM;
}

static ULONG
FindNode(PLX_NODE Node)
{
    ULONG Index;

    for (Index = 0; Index < RTL_NUMBER_OF(Nodes) && strcmp(Nodes[Index].Path, Node->Path) != 0; Index++)
        ;
    return Index;
}

LONG
LxVfsStatNode(PLX_PROCESS Owner, PLX_NODE Node, PLX_STAT Stat)
{
    PVOID Buffer = LxAlloc(1);
    ULONG Index = FindNode(Node);

    if (Buffer == NULL)
        return -LX_ENOMEM;
    LxFree(Buffer);
    if (Index == RTL_NUMBER_OF(Nodes))
        return -LX_ENOENT;
    memset(Stat, 0, sizeof(*Stat));
    Stat->Mode = Nodes[Index].Mode;
    return 0;
}

LONG
LxVfsReadlink(PLX_PROCESS Owner, PLX_NODE Node, PSTR *Target)
{
    *Target = LxStrDup(Nodes[FindNode(Node)].Target);
    return *Target != NULL ? 0 : -LX_ENOMEM;
}

#include "search_walk.h"

static LONG
Search(PCSTR Path, ULONG Flags, ULONG Fail)
{
    Allocations = 0;
    FailAllocation = Fail;
    return LxLookupMaySearch(&Process, DirFd, Path, Flags);
}

/* One failed allocation may cost the lookup, but it lets nobody through, now or from the cache */
static VOID
Check(PCSTR Path, ULONG Flags, LONG Expected)
{
    ULONG Fail, Count;
    LONG Error = Search(Path, Flags, 0);

    Count = Allocations;
    HOST_CHECK_MSG(Error == Expected, "'%s' gives %d, not %d", Path, (int)Error, (int)Expected);
    for (Fail = 1; Fail <= Count; Fail++)
    {
        LxVcacheInvalidate();
        Error = Search(Path, Flags, Fail);
        HOST_CHECK_MSG(Error == Expected || Error == -LX_ENOMEM, "'%s' with allocation %u missing gives %d", Path,
                       (unsigned)Fail, (int)Error);
        Error = Search(Path, Flags, 0);
        HOST_CHECK_MSG(Error == Expected, "'%s' after allocation %u was missing gives %d, not %d", Path, (unsigned)Fail,
                       (int)Error, (int)Expected);
    }
    while (!IsListEmpty(&LxVcacheLru))
        LxVcacheFreeEntry(CONTAINING_RECORD(LxVcacheLru.Flink, LX_VCACHE_ENTRY, Lru));
    HOST_CHECK_MSG(Allocated == 0, "'%s' leaves %d allocations", Path, (int)Allocated);
    HOST_CHECK(Files[0].RefCount == 0 && Files[1].RefCount == 0);
}

/* What the cache keeps is used: the second lookup looks at no node */
static VOID
CheckCached(PCSTR Path)
{
    ULONG First;

    LxVcacheInvalidate();
    HOST_CHECK(Search(Path, LX_LOOKUP_FOLLOW, 0) == 0);
    First = Allocations;
    HOST_CHECK(Search(Path, LX_LOOKUP_FOLLOW, 0) == 0);
    HOST_CHECK_MSG(Allocations < First && Allocations <= 3, "'%s' is walked again", Path);
}

int
main(void)
{
    HostSetInterruptTime(600000000);
    Mount.Kind = LxFsNt;
    Process.Instance = &Instance;
    Process.Cred.Fsuid = 1000;
    Process.Ns[LxNsMnt] = &UserNs;
    LxVcacheInitialize();

    Check("/open/file", LX_LOOKUP_FOLLOW, 0);
    Check("file", LX_LOOKUP_FOLLOW, 0);
    Check("/open/none", LX_LOOKUP_FOLLOW, 0);
    Check("/open/good", LX_LOOKUP_FOLLOW, 0);
    Check("/open/link", 0, 0);
    Check("/closed/file", LX_LOOKUP_FOLLOW, -LX_EACCES);
    Check("../closed/file", 0, -LX_EACCES);
    Check("/open/link", LX_LOOKUP_FOLLOW, -LX_EACCES);
    Check("link", LX_LOOKUP_FOLLOW, -LX_EACCES);
    Check("/open/relative", LX_LOOKUP_FOLLOW, -LX_EACCES);
    Check("/open/dir/file", 0, -LX_EACCES);
    Check("/open/dir/", 0, 0);
    Check("/open/dir/.", 0, -LX_EACCES);
    CheckCached("/open/file");
    CheckCached("/open/good");

    Files[0].Type = LX_S_IFDIR;
    Files[0].Path = "/open";
    Files[1].Type = LX_S_IFREG;
    Files[1].Path = "/open/file";
    DirFd = 0;
    Check("file", LX_LOOKUP_FOLLOW, 0);
    Check("link", LX_LOOKUP_FOLLOW, -LX_EACCES);
    Check("../closed/file", 0, -LX_EACCES);
    DirFd = 1;
    HOST_CHECK(Search("file", 0, 0) == 0);
    DirFd = 2;
    HOST_CHECK(Search("file", 0, 0) == 0);
    HOST_CHECK(Allocated == 0);
    return HOST_CHECK_DONE();
}
