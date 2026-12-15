# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check the node and pin arrays of the mixer library's MMixerAddMixerSourceLines on success and on failure
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
import pathlib
import subprocess
import tempfile

PREFIX = r'''
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>
#define IN
#define OUT
#define TRUE 1
#define FALSE 0
#define MAXULONG 0xFFFFFFFFu
#define ASSERT(x)
#define DPRINT(...)
#define DPRINT1(...)
typedef unsigned int ULONG, *PULONG;
typedef void *PVOID, *HANDLE;
typedef enum { MM_STATUS_SUCCESS, MM_STATUS_NO_MEMORY, MM_STATUS_UNSUCCESSFUL } MIXER_STATUS;
typedef struct _LIST_ENTRY { struct _LIST_ENTRY *Flink, *Blink; } LIST_ENTRY, *PLIST_ENTRY;
typedef struct { PVOID (*Alloc)(ULONG); void (*Free)(PVOID); } MIXER_CONTEXT, *PMIXER_CONTEXT;
typedef struct { LIST_ENTRY LineList; } MIXER_INFO, *LPMIXER_INFO;
typedef struct { LIST_ENTRY Entry; struct { ULONG cConnections; } Line; } MIXERLINE_EXT, *LPMIXERLINE_EXT;
typedef struct { int Unused; } TOPOLOGY, *PTOPOLOGY;

#define NODES 8

static int Outstanding;
static int FailNodeArray, FailPinArray, NodeArrays, PinArrays;
static ULONG PinCount = 2;
static MIXERLINE_EXT DstLine, SrcLines[NODES];
static int SrcUsed;

static PVOID CountedAlloc(ULONG Size) { Outstanding++; return calloc(1, Size); }
static void CountedFree(PVOID Block) { Outstanding--; free(Block); }

static void InsertTailList(PLIST_ENTRY Head, PLIST_ENTRY Entry)
{
    Entry->Flink = Head;
    Entry->Blink = Head->Blink;
    Head->Blink->Flink = Entry;
    Head->Blink = Entry;
}

static LPMIXERLINE_EXT MMixerGetSourceMixerLineByLineId(LPMIXER_INFO MixerInfo, ULONG LineId) { return &DstLine; }

static MIXER_STATUS MMixerAllocateTopologyNodeArray(PMIXER_CONTEXT MixerContext, PTOPOLOGY Topology, PULONG *Nodes)
{
    ULONG i;

    if (++NodeArrays == FailNodeArray)
        return MM_STATUS_NO_MEMORY;
    *Nodes = MixerContext->Alloc(NODES * sizeof(ULONG));
    for (i = 0; i < NODES; i++)
        (*Nodes)[i] = MAXULONG;
    return MM_STATUS_SUCCESS;
}

static MIXER_STATUS MMixerAllocateTopologyPinArray(PMIXER_CONTEXT MixerContext, PTOPOLOGY Topology, PULONG *Pins)
{
    if (++PinArrays == FailPinArray)
        return MM_STATUS_NO_MEMORY;
    *Pins = MixerContext->Alloc(NODES * sizeof(ULONG));
    return MM_STATUS_SUCCESS;
}

static void MMixerGetAllUpOrDownstreamNodesFromNodeIndex(PMIXER_CONTEXT MixerContext, PTOPOLOGY Topology, ULONG NodeIndex,
                                                          ULONG bUpStream, PULONG Count, PULONG Nodes)
{
    ULONG i;

    for (i = 0; i < 3; i++)
        Nodes[(*Count)++] = i + 1;
}

static void MMixerGetAllUpOrDownstreamPinsFromNodeIndex(PMIXER_CONTEXT MixerContext, PTOPOLOGY Topology, ULONG NodeIndex,
                                                         ULONG bUpStream, PULONG Count, PULONG Pins)
{
    ULONG i;

    for (i = 0; i < PinCount; i++)
        Pins[(*Count)++] = i + 10;
}

static MIXER_STATUS MMixerIsNodeConnectedToPin(PMIXER_CONTEXT MixerContext, PTOPOLOGY Topology, ULONG NodeIndex,
                                               ULONG PinId, ULONG bUpStream, PULONG bConnected)
{
    *bConnected = TRUE;
    return MM_STATUS_SUCCESS;
}

static MIXER_STATUS MMixerBuildMixerSourceLine(PMIXER_CONTEXT MixerContext, LPMIXER_INFO MixerInfo, HANDLE hMixer,
                                               PTOPOLOGY Topology, ULONG PinId, ULONG NodesCount, PULONG Nodes,
                                               ULONG DestinationLineID, LPMIXERLINE_EXT *OutSrcLine)
{
    *OutSrcLine = &SrcLines[SrcUsed++ % NODES];
    return MM_STATUS_SUCCESS;
}

static void MMixerSetTopologyPinReserved(PTOPOLOGY Topology, ULONG PinId) {}
'''

MAIN = r'''
/* Leaves the stack below the call full of a non-zero pattern, so an unset local is not NULL by luck */
static void __attribute__((noinline)) Dirty(void)
{
    volatile unsigned char Junk[4096];
    memset((void *)Junk, 0x41, sizeof(Junk));
}

static int Child(int Case)
{
    MIXER_CONTEXT Context = { CountedAlloc, CountedFree };
    MIXER_INFO Info;
    TOPOLOGY Topology;
    MIXER_STATUS Status;

    Info.LineList.Flink = Info.LineList.Blink = &Info.LineList;
    if (Case == 0)
        FailNodeArray = 2;
    else if (Case == 1)
        FailPinArray = 1;
    else if (Case == 3)
        PinCount = 0;
    alarm(5);
    Dirty();
    Status = MMixerAddMixerSourceLines(&Context, &Info, NULL, &Topology, 1, 5);
    if (Case <= 1)
        return Status == MM_STATUS_NO_MEMORY && Outstanding == 0 ? 0 : 2;
    return Status == MM_STATUS_SUCCESS && Outstanding == 0 ? 0 : 3;
}

int main(void)
{
    static const char *What[] =
    {
        "a node array that could not be allocated was used",
        "the node arrays were not freed when the pin array could not be allocated",
        "the node and pin arrays were not freed after the source lines were built",
        "a line terminator with no pin upstream was not handled",
    };
    int Checks = 0, Failures = 0;
    int Case;

    for (Case = 0; Case < 4; Case++)
    {
        pid_t Pid = fork();
        int Status;

        if (!Pid)
            _exit(Child(Case));
        waitpid(Pid, &Status, 0);
        Checks++;
        if (!WIFEXITED(Status) || WEXITSTATUS(Status) != 0)
        {
            Failures++;
            printf("FAIL %s\n", What[Case]);
        }
    }
    printf("checks: %d failures: %d\n", Checks, Failures);
    return Failures != 0;
}
'''


def function(source, name):
    signature = source.index('\n' + name + '(')
    start = source.rfind('\n\n', 0, signature) + 2
    return source[start:source.index('\n}\n', signature) + 3]


parser = argparse.ArgumentParser()
parser.add_argument('--root', required=True)
parser.add_argument('--cc', required=True)
options = parser.parse_args()
source = (pathlib.Path(options.root) / 'sdk/lib/drivers/sound/mmixer/controls.c').read_text(errors='replace').replace('\r\n', '\n')
code = PREFIX + function(source, 'MMixerAddMixerSourceLines') + MAIN
with tempfile.TemporaryDirectory() as temp:
    path, binary = pathlib.Path(temp) / 'test.c', pathlib.Path(temp) / 'test'
    path.write_text(code)
    subprocess.run([options.cc, '-std=gnu11', '-O0', '-w', '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
