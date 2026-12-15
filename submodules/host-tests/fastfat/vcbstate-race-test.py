# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     FastFAT changes VcbState and the other shared flag words only with interlocked operations
# COPYRIGHT:   Copyright 2026 LiberNT
#
# Two parts. The first runs FatCleanVolumeDpc and FatMarkDevForVerifyIfVcbMounted,
# taken out of verfysup.c, on two threads against the same VCB. A plain SetFlag or
# ClearFlag of VcbState waits inside its read-modify-write until the other thread
# is inside one too, so a non-atomic update is lost every time; the interlocked
# helpers do not wait. The second part reads every FastFAT source file and fails
# when VcbState, FILE_OBJECT Flags, CCB Flags or DO_VERIFY_VOLUME is still changed
# by a plain read-modify-write, or when a VcbState flag is tested and then set by
# a separate operation.

import argparse
from pathlib import Path
import re
import subprocess
import tempfile


def function(source: str, name: str) -> str:
    match = re.search(r"\n" + name + r" ?\(\n", source)
    start = source.rindex("\n\n", 0, match.start()) + 2
    return source[start:source.index("\n}\n", match.start()) + 3]


def strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/|//[^\n]*", lambda c: re.sub(r"[^\n]", " ", c.group(0)), text, flags=re.S)


def flag_calls(text: str):
    for match in re.finditer(r"\b(SetFlag|ClearFlag)\s*\(", text):
        depth, index, start, args = 1, match.end(), match.end(), []
        while depth:
            character = text[index]
            if character == "(":
                depth += 1
            elif character == ")":
                depth -= 1
            elif character == "," and depth == 1:
                args.append(text[start:index])
                start = index + 1
            index += 1
        args.append(text[start:index - 1])
        yield match.start(), [" ".join(arg.split()) for arg in args]


WORDS = {
    "VcbState": lambda word, flags: word.endswith("VcbState"),
    "FILE_OBJECT Flags": lambda word, flags: word.endswith("FileObject->Flags") and "DeviceObject" not in word,
    "CCB Flags": lambda word, flags: word.endswith("Ccb->Flags"),
    "DO_VERIFY_VOLUME": lambda word, flags: re.search(r"(RealDevice|DeviceObject)->Flags$", word) is not None and "DO_VERIFY_VOLUME" in flags,
}
COMPOUND = re.compile(r"((?:[A-Za-z_][A-Za-z_0-9>.\-]*)?(?:VcbState|FileObject->Flags|Ccb->Flags))\s*([|&^])=\s*([^;]*);")


def plain_writers(sources: dict) -> dict:
    found = {name: [] for name in WORDS}
    for file, text in sources.items():
        for offset, args in flag_calls(text):
            for name, test in WORDS.items():
                if test(args[0], args[1]):
                    found[name].append(f"{file}:{text.count(chr(10), 0, offset) + 1}")
        for match in COMPOUND.finditer(text):
            for name, test in WORDS.items():
                if test(match.group(1), match.group(3)):
                    found[name].append(f"{file}:{text.count(chr(10), 0, match.start()) + 1}")
    return found


def block(text: str, index: int):
    while text[index] in " \t\r\n":
        index += 1
    if text[index] != "{":
        return index, text.index(";", index) + 1
    depth, end = 1, index + 1
    while depth:
        depth += {"{": 1, "}": -1}.get(text[end], 0)
        end += 1
    return index, end


def check_then_set(sources: dict) -> list:
    setter = re.compile(r"\b(SetFlag|FatInterlockedSetFlag)\s*\(\s*[^,]*VcbState\s*,\s*([^)]*)\)|VcbState\s*[|^]=\s*([^;]*);")
    found = []
    for file, text in sources.items():
        for match in re.finditer(r"\bif\s*\(", text):
            depth, index = 1, match.end()
            while depth:
                depth += {"(": 1, ")": -1}.get(text[index], 0)
                index += 1
            flags = set(re.findall(r"FlagOn\s*\(\s*[^,]*VcbState\s*,\s*(VCB_STATE_[A-Z_]+)", text[match.end():index - 1]))
            if not flags:
                continue
            start, end = block(text, index)
            ranges = [(start, end)]
            rest = text[end:end + 40].lstrip()
            if rest.startswith("else") and not rest.startswith("else if"):
                ranges.append(block(text, text.index("else", end) + 4))
            for first, last in ranges:
                for write in setter.finditer(text[first:last]):
                    if any(flag in (write.group(2) or write.group(3) or "") for flag in flags):
                        found.append(f"{file}:{text.count(chr(10), 0, first + write.start()) + 1}")
    return found


parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--cc", required=True)
args = parser.parse_args()
driver = args.root / "drivers/filesystems/fastfat"
verfysup = (driver / "verfysup.c").read_text()
fatprocs = (driver / "fatprocs.h").read_text()
helpers = "".join(m.group(0) for m in re.finditer(r"#define FatInterlocked\w+\(F, SF\) \\\n[^\n]*\n", fatprocs))

fixture = r"""
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>

#define IN
#define NTAPI
#define _In_
#define _In_opt_
typedef void VOID, *PVOID;
typedef unsigned char BOOLEAN, KIRQL;
typedef uint32_t ULONG;
typedef int32_t LONG;
typedef union { long long QuadPart; } LARGE_INTEGER;
typedef struct { int Armed; } KTIMER;
typedef struct { int Queued; } KDPC, *PKDPC;
typedef struct { int Dummy; } IRP, *PIRP;
typedef VOID (*PWORKER_THREAD_ROUTINE)(PVOID);
typedef struct { PWORKER_THREAD_ROUTINE Routine; PVOID Parameter; } WORK_QUEUE_ITEM;
typedef struct _VPB *PVPB;
typedef struct { PVPB Vpb; ULONG Flags; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef struct _VPB { PDEVICE_OBJECT RealDevice; } VPB;
typedef struct { volatile ULONG VcbState; PVPB Vpb; KTIMER CleanVolumeTimer; KDPC CleanVolumeDpc; } VCB, *PVCB;
typedef struct { WORK_QUEUE_ITEM Item; PIRP Irp; PVCB Vcb; } CLEAN_AND_DIRTY_VOLUME_PACKET, *PCLEAN_AND_DIRTY_VOLUME_PACKET;
typedef enum { CriticalWorkQueue } WORK_QUEUE_TYPE;
#define TRUE 1
#define FALSE 0
#define DO_VERIFY_VOLUME 0x00000002
#define VCB_STATE_FLAG_VOLUME_DIRTY 0x00000002
#define VCB_STATE_VPB_NOT_ON_DEVICE 0x00200000
#define NonPagedPoolNx 512
#define UNREFERENCED_PARAMETER(p) ((void)(p))
#define FlagOn(F, SF) ((F) & (SF))
#define BooleanFlagOn(F, SF) ((BOOLEAN)(((F) & (SF)) != 0))
#define InterlockedOr(P, V) __atomic_fetch_or((P), (V), __ATOMIC_SEQ_CST)
#define InterlockedAnd(P, V) __atomic_fetch_and((P), (V), __ATOMIC_SEQ_CST)
#define ExInitializeWorkItem(I, R, P) ((I)->Routine = (PWORKER_THREAD_ROUTINE)(R), (I)->Parameter = (P))

static int Checks, Failures;
static const char *Case;
#define CHECK(x) do { Checks++; if (!(x)) { \
    Failures++; fprintf(stderr, "%s: line %d: %s\n", Case, __LINE__, #x); \
} } while (0)

static VCB TestVcb;
static pthread_mutex_t MeetLock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t MeetChanged = PTHREAD_COND_INITIALIZER;
static int Inside;

static void Meet(void)
{
    struct timeval Now;
    struct timespec Until;

    gettimeofday(&Now, NULL);
    Until.tv_sec = Now.tv_sec + 10;
    Until.tv_nsec = Now.tv_usec * 1000;
    pthread_mutex_lock(&MeetLock);
    Inside++;
    pthread_cond_broadcast(&MeetChanged);
    while (Inside < 2)
        if (pthread_cond_timedwait(&MeetChanged, &MeetLock, &Until) == ETIMEDOUT)
            break;
    pthread_mutex_unlock(&MeetLock);
}

static ULONG PlainUpdate(volatile ULONG *Word, ULONG Bits, int Clear)
{
    ULONG Old = *Word;
    if (Word == &TestVcb.VcbState)
        Meet();
    *Word = Clear ? (Old & ~Bits) : (Old | Bits);
    return *Word;
}
#define SetFlag(F, SF) PlainUpdate((volatile ULONG *)&(F), (ULONG)(SF), 0)
#define ClearFlag(F, SF) PlainUpdate((volatile ULONG *)&(F), (ULONG)(SF), 1)
""" + helpers + r"""
static pthread_mutex_t VpbLock = PTHREAD_MUTEX_INITIALIZER;
static int WorkQueued;
static VOID IoAcquireVpbSpinLock(KIRQL *Irql) { *Irql = 0; pthread_mutex_lock(&VpbLock); }
static VOID IoReleaseVpbSpinLock(KIRQL Irql) { (void)Irql; pthread_mutex_unlock(&VpbLock); }
static BOOLEAN CcIsThereDirtyData(PVPB Vpb) { (void)Vpb; return FALSE; }
static BOOLEAN KeSetTimer(KTIMER *Timer, LARGE_INTEGER Due, PKDPC Dpc) { (void)Due; (void)Dpc; Timer->Armed = 1; return FALSE; }
static PVOID ExAllocatePoolWithTag(int Type, size_t Size, ULONG Tag) { (void)Type; (void)Tag; return calloc(1, Size); }
static VOID ExQueueWorkItem(WORK_QUEUE_ITEM *Item, WORK_QUEUE_TYPE Type) { (void)Type; WorkQueued++; free(Item); }
static VOID FatDeferredCleanVolume(PVOID Parameter) { (void)Parameter; }
""" + function(verfysup, "FatMarkDevForVerifyIfVcbMounted") + function(verfysup, "FatCleanVolumeDpc") + r"""
static BOOLEAN MarkedForVerify = TRUE;

static VOID *VerifyThread(VOID *Context)
{
    MarkedForVerify = FatMarkDevForVerifyIfVcbMounted(Context);
    return NULL;
}

static VOID *DpcThread(VOID *Context)
{
    FatCleanVolumeDpc(NULL, Context, NULL, NULL);
    return NULL;
}

int main(void)
{
    VPB Mounted, Other;
    DEVICE_OBJECT Device = { &Other, 0 };
    pthread_t Verify, Dpc;

    Mounted.RealDevice = &Device;
    Other.RealDevice = &Device;
    TestVcb.Vpb = &Mounted;
    TestVcb.VcbState = VCB_STATE_FLAG_VOLUME_DIRTY;

    Case = "clean-volume DPC and verify marking change VcbState at the same time";
    pthread_create(&Dpc, NULL, DpcThread, &TestVcb);
    pthread_create(&Verify, NULL, VerifyThread, &TestVcb);
    pthread_join(Dpc, NULL);
    pthread_join(Verify, NULL);
    CHECK(WorkQueued == 1 && !MarkedForVerify && Device.Flags == 0);
    CHECK(!FlagOn(TestVcb.VcbState, VCB_STATE_FLAG_VOLUME_DIRTY));
    CHECK(FlagOn(TestVcb.VcbState, VCB_STATE_VPB_NOT_ON_DEVICE));

    printf("%d %d\n", Checks, Failures);
    return 0;
}
"""

checks = failures = 0
with tempfile.TemporaryDirectory() as directory:
    source = Path(directory) / "test.c"
    program = Path(directory) / "test"
    source.write_text(fixture)
    subprocess.run([args.cc, "-std=gnu11", "-Wall", "-Wno-unused-function", "-pthread", "-o", str(program), str(source)], check=True)
    result = subprocess.run([str(program)], stdout=subprocess.PIPE, text=True, check=True)
    count, failed = (int(value) for value in result.stdout.split())
    checks += count
    failures += failed

sources = {path.name: strip_comments(path.read_text(errors="replace")) for path in sorted(driver.glob("*.[ch]"))}
for name, sites in plain_writers(sources).items():
    checks += 1
    if sites:
        failures += 1
        print(f"plain read-modify-write of {name} left at: {', '.join(sites)}", file=__import__("sys").stderr)
checks += 1
sites = check_then_set(sources)
if sites:
    failures += 1
    print(f"VcbState flag tested and then set separately at: {', '.join(sites)}", file=__import__("sys").stderr)

print(f"fastfat vcbstate race: {checks} checks, {failures} failures")
raise SystemExit(1 if failures else 0)
