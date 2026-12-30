/*
 * PROJECT:     LiberNT host-native tests
 * LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
 * PURPOSE:     Path walk of the Linux subsystem when a string cannot be allocated
 * COPYRIGHT:   Copyright 2026 LiberNT
 */

#include "subsystems/linux/lxcore/lxcore.h"
#include <hostrt.h>

static LX_MOUNT Mount;
static ULONG Strings, FailString;
static LONG Allocated;
static PCSTR Cwd = "/dir";

PVOID
LxAlloc(SIZE_T Size)
{
    if (++Strings == FailString)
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
LxProcessRoot(PLX_PROCESS Process)
{
    return LxStrDup("/");
}

PSTR
LxProcessCwd(PLX_PROCESS Process)
{
    return LxStrDup(Cwd);
}

static LONG
LxNodeQuery(PLX_PROCESS Process, PCSTR Path, PLX_MOUNT *MountOut, PCSTR *Relative, PULONG Type, PSTR *LinkTarget,
            PBOOLEAN LeafMissing)
{
    static const struct { PCSTR Path, Target; ULONG Type; } Nodes[] =
    {
        { "/", NULL, LX_S_IFDIR }, { "/dir", NULL, LX_S_IFDIR }, { "/dir/file", NULL, LX_S_IFREG },
        { "/absolute", "/dir", LX_S_IFLNK }, { "/relative", "dir", LX_S_IFLNK }
    };
    ULONG Index;

    if (LinkTarget != NULL)
        *LinkTarget = NULL;
    if (LeafMissing != NULL)
        *LeafMissing = FALSE;
    *MountOut = &Mount;
    *Relative = Path;
    if (strncmp(Path, "/deep", 5) == 0)
    {
        *Type = LX_S_IFDIR;
        return 0;
    }
    for (Index = 0; Index < RTL_NUMBER_OF(Nodes); Index++)
    {
        if (strcmp(Path, Nodes[Index].Path) != 0)
            continue;
        *Type = Nodes[Index].Type;
        if (Nodes[Index].Target == NULL || LinkTarget == NULL)
            return 0;
        *LinkTarget = LxStrDup(Nodes[Index].Target);
        return *LinkTarget != NULL ? 0 : -LX_ENOMEM;
    }
    return -LX_ENOENT;
}

static LONG
LxLookupFinish(PLX_PROCESS Process, PLX_NODE Node, PSTR Path, BOOLEAN Exists, ULONG Type, PSTR LinkTarget)
{
    Node->Path = Path;
    Node->Exists = Exists;
    Node->Type = Type;
    Node->LinkTarget = LinkTarget;
    return 0;
}

static PSTR
LxFileLookupBase(PLX_PROCESS Process, PLX_FILE File, PBOOLEAN Foreign)
{
    HostFail("no directory is open");
}

#include "lookup_walk.h"

static LONG
Walk(PCSTR Path, ULONG Fail, PLX_NODE Node, PBOOLEAN Faulted)
{
    LX_PROCESS *Process = calloc(1, sizeof(*Process));
    volatile LONG Error = 0;
    BOOLEAN Synthetic;

    *Faulted = FALSE;
    Strings = 0;
    FailString = Fail;
    Allocated = 0;
    _SEH2_TRY
    {
        Error = LxLookupWalk(Process, LX_AT_FDCWD, Path, LX_LOOKUP_FOLLOW, Node, &Synthetic);
    }
    _SEH2_EXCEPT(EXCEPTION_EXECUTE_HANDLER)
    {
        *Faulted = TRUE;
    }
    _SEH2_END;
    free(Process);
    return Error;
}

static void
TooLong(void)
{
    static CHAR Path[LX_PATH_MAX];
    LX_NODE Node = {0};
    BOOLEAN Faulted;
    LONG Error;
    ULONG Index;

    memset(Path, 'd', sizeof(Path) - 3);
    for (Index = 200; Index < sizeof(Path) - 3; Index += 200)
        Path[Index] = '/';
    Cwd = "/deep";
    Error = Walk(Path, 0, &Node, &Faulted);
    HOST_CHECK_MSG(!Faulted && Error == -LX_ENAMETOOLONG, "a path that is too long gives %d", (int)Error);
    HOST_CHECK(Allocated == 0);
    Path[sizeof(Path) - 3 - sizeof("/deep")] = '\0';
    Error = Walk(Path, 0, &Node, &Faulted);
    HOST_CHECK_MSG(!Faulted && Error == 0, "a path that just fits gives %d", (int)Error);
    LxFree(Node.Path);
    LxFree(Node.LinkTarget);
    HOST_CHECK(Allocated == 0);
}

int
main(void)
{
    static const PCSTR Paths[] =
    {
        "/dir/file", "/dir/../dir/file", "/../dir/file", "/./dir/../absolute/file", "/absolute/file", "/relative/file",
        "file", "../dir/file", "../absolute/file"
    };
    ULONG Index, Fail, Count;

    Mount.Kind = LxFsNt;
    for (Index = 0; Index < RTL_NUMBER_OF(Paths); Index++)
    {
        Count = 1;
        for (Fail = 0; Fail <= Count; Fail++)
        {
            LX_NODE Node = {0};
            BOOLEAN Faulted;
            LONG Error = Walk(Paths[Index], Fail, &Node, &Faulted);

            HOST_CHECK_MSG(!Faulted, "'%s' with string %u missing", Paths[Index], (unsigned)Fail);
            if (Faulted)
                continue;
            if (Fail == 0)
                Count = Strings;
            HOST_CHECK_MSG(Error == 0 || (Fail != 0 && Error == -LX_ENOMEM), "'%s' with string %u missing gives %d",
                           Paths[Index], (unsigned)Fail, (int)Error);
            if (Error == 0)
            {
                HOST_CHECK(Node.Exists && Node.Type == LX_S_IFREG && !strcmp(Node.Path, "/dir/file"));
                LxFree(Node.Path);
                LxFree(Node.LinkTarget);
            }
            HOST_CHECK_MSG(Allocated == 0, "'%s' with string %u missing leaves %d allocations", Paths[Index],
                           (unsigned)Fail, (int)Allocated);
        }
    }
    TooLong();
    return HOST_CHECK_DONE();
}
