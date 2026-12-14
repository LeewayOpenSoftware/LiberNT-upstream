# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check the RDBSS work dispatch and the failure paths of RxCommonRead
# COPYRIGHT:   Copyright 2026 LiberNT
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

COMMON = r'''
#include <setjmp.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>
#define IN
#define OUT
#define VOID void
#define NTAPI
#define TRUE 1
#define FALSE 0
#define ASSERT(x) ((void)0)
#define DPRINT(...) ((void)0)
#define DPRINT1(...) ((void)0)
#define PAGED_CODE() ((void)0)
#define UNIMPLEMENTED ((void)0)
#define CONTAINING_RECORD(p, t, f) ((t *)((char *)(p) - offsetof(t, f)))
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS 0
#define STATUS_PENDING 0x103
#define STATUS_UNSUCCESSFUL ((NTSTATUS)0xC0000001)
#define STATUS_INSUFFICIENT_RESOURCES ((NTSTATUS)0xC000009A)
typedef int NTSTATUS, BOOLEAN, LONG;
typedef unsigned int ULONG;
typedef unsigned long ULONG_PTR;
typedef long long LONGLONG;
typedef unsigned char KIRQL;
typedef void *PVOID;
typedef struct _LIST_ENTRY { struct _LIST_ENTRY *Flink, *Blink; } LIST_ENTRY, *PLIST_ENTRY;
static BOOLEAN IsListEmpty(PLIST_ENTRY Head) { return Head->Flink == Head; }
static void InitializeListHead(PLIST_ENTRY Head) { Head->Flink = Head->Blink = Head; }
static void InsertTailList(PLIST_ENTRY Head, PLIST_ENTRY Entry)
{
    Entry->Flink = Head;
    Entry->Blink = Head->Blink;
    Head->Blink->Flink = Entry;
    Head->Blink = Entry;
}
static PLIST_ENTRY RemoveHeadList(PLIST_ENTRY Head)
{
    PLIST_ENTRY Entry = Head->Flink;
    Head->Flink = Entry->Flink;
    Entry->Flink->Blink = Head;
    return Entry;
}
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
'''

DISPATCH = r'''
#define NonPagedPool 0
#define PagedPool 1
#define RX_WORKQ_POOLTAG 0
typedef int KSPIN_LOCK, WORK_QUEUE_TYPE, POOL_TYPE;
typedef void (*PRX_WORKERTHREAD_ROUTINE)(PVOID);
typedef struct { LIST_ENTRY List; PVOID WorkerRoutine, Parameter; PVOID pDeviceObject; } RX_WORK_QUEUE_ITEM, *PRX_WORK_QUEUE_ITEM;
typedef struct { RX_WORK_QUEUE_ITEM WorkQueueItem; PRX_WORKERTHREAD_ROUTINE DispatchRoutine; PVOID DispatchRoutineParameter; } RX_WORK_DISPATCH_ITEM, *PRX_WORK_DISPATCH_ITEM;
typedef struct { struct { PVOID pTearDownEvent; LONG NumberOfWorkerThreads; } DispatcherContext; } RDBSS_DEVICE_OBJECT, *PRDBSS_DEVICE_OBJECT;
static int Pool[2];
static PVOID LastBlock;
static int LastPool;
static PVOID RxAllocatePoolWithTag(POOL_TYPE Type, size_t Size, ULONG Tag) { LastPool = Type; return LastBlock = calloc(1, Size); }
static void RxFreePoolWithTag(PVOID P, ULONG Tag) { free(P); }
static void RxWorkItemDispatcher(PVOID Context) { }
static int QueuedPool = -1;
static NTSTATUS RxInsertWorkQueueItem(PRDBSS_DEVICE_OBJECT Device, WORK_QUEUE_TYPE Type, PRX_WORK_QUEUE_ITEM Item)
{
    QueuedPool = ((PVOID)CONTAINING_RECORD(Item, RX_WORK_DISPATCH_ITEM, WorkQueueItem) == LastBlock) ? LastPool : -1;
    return STATUS_SUCCESS;
}
static void Routine(PVOID Context) { }
'''

DISPATCH_MAIN = r'''
int main(void)
{
    RDBSS_DEVICE_OBJECT Device = { { 0 } };

    Check(RxDispatchToWorkerThread(&Device, 0, Routine, NULL) == STATUS_SUCCESS && QueuedPool == NonPagedPool,
          "the dispatch item that goes on the work queue under its spin lock is paged pool");
    printf("checks: %d failures: %d\n", Checks, Failures);
    return Failures != 0;
}
'''

SPIN_UP = r'''
#define THREAD_ALL_ACCESS 0x1fffff
#define KernelMode 0
#define Executive 0
#define RxDispatcherActive 1
#define RxDispatcherInactive 2
typedef int KSPIN_LOCK;
typedef struct { int Signaled; } KEVENT;
typedef struct { LONGLONG QuadPart; } LARGE_INTEGER;
typedef struct { LIST_ENTRY List; void (*WorkerRoutine)(PVOID); PVOID Parameter; } WORK_QUEUE_ITEM, *PWORK_QUEUE_ITEM;
typedef struct { LONG WorkQueueItemForSpinUpWorkerThreadInUse; } RX_WORK_QUEUE, *PRX_WORK_QUEUE;
typedef struct { int State; LIST_ENTRY SpinUpRequests; KSPIN_LOCK SpinUpRequestsLock; KEVENT SpinUpRequestsEvent, SpinUpRequestsTearDownEvent; } RX_DISPATCHER, *PRX_DISPATCHER;
static PVOID ThreadType, *PsThreadType = &ThreadType;
#define IO_NO_INCREMENT 0
static LARGE_INTEGER RxSpinUpDispatcherWaitInterval;
static jmp_buf Ended;
static RX_DISPATCHER Dispatcher;
static int Runs[2];
static NTSTATUS ObReferenceObjectByPointer(PVOID Object, ULONG Access, PVOID Type, int Mode) { return STATUS_SUCCESS; }
static PVOID PsGetCurrentThread(void) { return NULL; }
static void PsTerminateSystemThread(NTSTATUS Status) { longjmp(Ended, 1); }
static NTSTATUS KeWaitForSingleObject(PVOID Object, int Reason, int Mode, BOOLEAN Alertable, LARGE_INTEGER *Timeout)
{
    Dispatcher.State = RxDispatcherInactive;
    return STATUS_SUCCESS;
}
static void KeAcquireSpinLock(KSPIN_LOCK *Lock, KIRQL *Old) { }
static void KeReleaseSpinLock(KSPIN_LOCK *Lock, KIRQL Old) { }
static void KeClearEvent(KEVENT *Event) { }
static void KeSetEvent(KEVENT *Event, int Increment, BOOLEAN Wait) { }
static LONG InterlockedDecrement(LONG *Value) { return --*Value; }
static RX_WORK_QUEUE Queues[2];
static void SpinUp(PVOID Context)
{
    int Which = Context == &Queues[1];
    if (++Runs[Which] > 3)
        longjmp(Ended, 2);
}
'''

SPIN_UP_MAIN = r'''
int main(void)
{
    WORK_QUEUE_ITEM Items[2];
    int i, How;

    InitializeListHead(&Dispatcher.SpinUpRequests);
    Dispatcher.State = RxDispatcherActive;
    for (i = 0; i < 2; i++)
    {
        Queues[i].WorkQueueItemForSpinUpWorkerThreadInUse = 1;
        Items[i].WorkerRoutine = SpinUp;
        Items[i].Parameter = &Queues[i];
        InsertTailList(&Dispatcher.SpinUpRequests, &Items[i].List);
    }
    How = setjmp(Ended);
    if (!How)
        RxSpinUpRequestsDispatcher(&Dispatcher);
    Check(How != 2 && Runs[0] == 1, "one spin-up request was run again and again");
    Check(Runs[1] == 1 && IsListEmpty(&Dispatcher.SpinUpRequests), "a queued spin-up request was never run");
    Check(Queues[0].WorkQueueItemForSpinUpWorkerThreadInUse == 0 && Queues[1].WorkQueueItemForSpinUpWorkerThreadInUse == 0,
          "the spin-up item of a work queue was not given back exactly once");
    printf("checks: %d failures: %d\n", Checks, Failures);
    return Failures != 0;
}
'''

READ = r'''
#define _SEH2_TRY {
#define _SEH2_LEAVE goto SehFinally
#define _SEH2_FINALLY } SehFinally: {
#define _SEH2_END }
#define _SEH2_AbnormalTermination() 0
#define BooleanFlagOn(f, b) (((f) & (b)) != 0)
#define SetFlag(f, b) ((f) |= (b))
#define ClearFlag(f, b) ((f) &= ~(b))
#define NodeType(p) ((p)->NodeTypeCode)
#define RxItsTheSameContext() ((void)0)
#define STATUS_END_OF_FILE ((NTSTATUS)0xC0000011)
#define STATUS_FILE_CLOSED ((NTSTATUS)0xC0000128)
#define STATUS_FILE_LOCK_CONFLICT ((NTSTATUS)0xC0000054)
#define STATUS_INVALID_DEVICE_REQUEST ((NTSTATUS)0xC0000010)
#define STATUS_LOCK_NOT_GRANTED ((NTSTATUS)0xC0000055)
#define RX_CONTEXT_FLAG_WAIT 0x1
#define RX_CONTEXT_FLAG_ASYNC_OPERATION 0x2
#define RX_CONTEXT_FLAG_IN_FSP 0x4
#define RXCONTEXT_FLAG4LOWIO_PIPE_SYNC_OPERATION 0x8
#define IRP_PAGING_IO 0x2
#define IRP_NOCACHE 0x1
#define IRP_MN_MDL 0x2
#define LOWIO_CONTEXT_FLAG_LOUDOPS 0x4
#define LOWIO_OP_READ 1
#define NET_ROOT_DISK 1
#define NET_ROOT_PIPE 2
#define RDBSS_NTC_STORAGE_TYPE_FILE 0xEB07
#define RDBSS_NTC_VOLUME_FCB 0xEB02
#define FCB_STATE_READCACHING_ENABLED 0x1
#define FCB_STATE_READAHEAD_DEFERRED 0x2
#define FO_CLEANUP_COMPLETE 0x4000
#define FO_FILE_FAST_IO_READ 0x80000
#define FO_SYNCHRONOUS_IO 0x2
#define SRVOPEN_FLAG_DONTUSE_READ_CACHING 0x1
#define RDBSS_NO_DEFERRED_CACHE_READAHEAD 0x1
typedef union { LONGLONG QuadPart; struct { ULONG LowPart; LONG HighPart; }; } LARGE_INTEGER;
typedef struct { int Unused; } ERESOURCE, *PERESOURCE, FILE_LOCK, *PCC_FILE_SIZES;
typedef struct { NTSTATUS Status; ULONG_PTR Information; } IO_STATUS_BLOCK;
typedef struct { ULONG Flags; IO_STATUS_BLOCK IoStatus; PVOID MdlAddress; } IRP, *PIRP;
typedef struct { LARGE_INTEGER CurrentByteOffset; ULONG Flags; PVOID PrivateCacheMap, SectionObjectPointer; } FILE_OBJECT, *PFILE_OBJECT;
typedef struct { PFILE_OBJECT FileObject; struct { struct { ULONG Length; LARGE_INTEGER ByteOffset; } Read; } Parameters; } IO_STACK_LOCATION, *PIO_STACK_LOCATION;
typedef struct { int Type; struct { ULONG ReadAheadGranularity; } DiskParameters; } NET_ROOT, *PNET_ROOT;
typedef struct { ULONG MRxFlags; } MINIRDR_DISPATCH;
typedef struct { unsigned short NodeTypeCode; int CachedNetRootType; ULONG FcbState; FILE_LOCK FileLock;
                 struct { LARGE_INTEGER AllocationSize, FileSize, ValidDataLength; PERESOURCE Resource, PagingIoResource; } Header;
                 MINIRDR_DISPATCH *MRxDispatch; PNET_ROOT NetRoot; PVOID pNetRoot; } FCB, *PFCB;
typedef struct { ULONG Flags; } SRV_OPEN;
typedef struct { union { struct { LONGLONG PredictedReadOffset; } DiskFile; struct { LIST_ENTRY ReadSerializationQueue; } NamedPipe; } Specific; SRV_OPEN *pSrvOpen; } FOBX, *PFOBX;
typedef struct { ULONG Flags; struct { struct { ULONG ByteCount; LONGLONG ByteOffset; } ReadWrite; } ParamsFor; PERESOURCE Resource; ULONG_PTR ResourceThreadId; } LOWIO_CONTEXT, *PLOWIO_CONTEXT;
typedef struct { LARGE_INTEGER CacheReadBytesRequested, NonPagingReadBytesRequested, PagingReadBytesRequested; LONG RandomReadOperations, ReadOperations; } RDBSS_DEVICE_OBJECT, *PRDBSS_DEVICE_OBJECT;
typedef struct { PIRP CurrentIrp; PIO_STACK_LOCATION CurrentIrpSp; ULONG Flags, FlagsForLowIo; LOWIO_CONTEXT LowIoContext; ULONG MinorFunction;
                 LONG ReferenceCount; PRDBSS_DEVICE_OBJECT RxDeviceObject; ULONG SerialNumber; PVOID pFcb, pFobx; } RX_CONTEXT, *PRX_CONTEXT;

static int FcbHeld;
static ULONG SharedCount;
static PVOID Mapped;
static NTSTATUS Acquire(void) { FcbHeld++; return STATUS_SUCCESS; }
#define RxAcquireExclusiveFcb(c, f) Acquire()
#define RxAcquireSharedFcb(c, f) Acquire()
#define RxAcquireSharedFcbWaitForEx(c, f) Acquire()
#define RxReleaseFcb(c, f) (FcbHeld--)
#define RxReleaseFcbForThread(c, f, t) (FcbHeld--)
#define RxIsFcbAcquiredShared(f) SharedCount
#define RxAcquirePagingIoResource(c, f) ((void)0)
#define RxReleasePagingIoResource(c, f) ((void)0)
#define RxReleasePagingIoResourceForThread(c, f, t) ((void)0)
static BOOLEAN ExAcquireResourceSharedLite(PERESOURCE Resource, BOOLEAN Wait) { return TRUE; }
static void ExSetResourceOwnerPointer(PERESOURCE Resource, PVOID Owner) { }
static void ExInterlockedAddLargeStatistic(LARGE_INTEGER *Value, ULONG Add) { Value->QuadPart += Add; }
#define InterlockedIncrement(p) (++*(p))
#define RtlZeroMemory(p, n) memset((p), 0, (n))
static void CheckForLoudOperations(PRX_CONTEXT Context) { }
static void RxInitializeLowIoContext(PRX_CONTEXT Context, ULONG Operation, PLOWIO_CONTEXT LowIo) { }
static void RxGetFileSizeWithLock(PFCB Fcb, LONGLONG *Size) { *Size = Fcb->Header.FileSize.QuadPart; }
static BOOLEAN FsRtlCheckLockForReadAccess(FILE_LOCK *Lock, PIRP Irp) { return TRUE; }
static PVOID RxNewMapUserBuffer(PRX_CONTEXT Context) { return Mapped; }
static NTSTATUS RxLowIoReadShell(PRX_CONTEXT Context) { return STATUS_SUCCESS; }
static NTSTATUS RxFsdPostRequest(PRX_CONTEXT Context) { return STATUS_PENDING; }
static void RxDereferenceAndDeleteRxContext(PRX_CONTEXT Context) { }
static void RxResumeBlockedOperations_Serially(PRX_CONTEXT Context, PLIST_ENTRY Queue) { }
static void CcFlushCache(PVOID S, LARGE_INTEGER *O, ULONG L, IO_STATUS_BLOCK *I) { }
static void CcInitializeCacheMap(PFILE_OBJECT F, PCC_FILE_SIZES S, BOOLEAN P, PVOID C, PVOID X) { }
static void CcSetAdditionalCacheAttributes(PFILE_OBJECT F, BOOLEAN A, BOOLEAN B) { }
static void CcSetReadAheadGranularity(PFILE_OBJECT F, ULONG G) { }
static void CcMdlRead(PFILE_OBJECT F, LARGE_INTEGER *O, ULONG L, PVOID *M, IO_STATUS_BLOCK *I) { }
static BOOLEAN CcCopyRead(PFILE_OBJECT F, LARGE_INTEGER *O, ULONG L, BOOLEAN W, PVOID B, IO_STATUS_BLOCK *I) { return TRUE; }
static void RxAdjustAllocationSizeforCC(PFCB Fcb) { }
static struct { int CacheManagerCallbacks; } RxData;
'''

READ_MAIN = r'''
static NTSTATUS Read(ULONG ContextFlags, ULONG Shared)
{
    static NET_ROOT NetRoot = { NET_ROOT_DISK };
    static MINIRDR_DISPATCH Dispatch;
    static SRV_OPEN SrvOpen;
    FCB Fcb = { RDBSS_NTC_STORAGE_TYPE_FILE, NET_ROOT_DISK };
    FOBX Fobx = { { { 0 } }, &SrvOpen };
    FILE_OBJECT FileObject = { { 0 } };
    IO_STACK_LOCATION Stack = { &FileObject, { { 512 } } };
    IRP Irp = { IRP_NOCACHE };
    RDBSS_DEVICE_OBJECT Device = { { 0 } };
    RX_CONTEXT Context = { &Irp, &Stack, ContextFlags };

    Fcb.Header.FileSize.QuadPart = 4096;
    Fcb.MRxDispatch = &Dispatch;
    Fcb.NetRoot = &NetRoot;
    Fcb.pNetRoot = &NetRoot;
    Context.RxDeviceObject = &Device;
    Context.pFcb = &Fcb;
    Context.pFobx = &Fobx;
    SharedCount = Shared;
    FcbHeld = 0;
    return RxCommonRead(&Context, &Irp);
}

static int Child(int Case)
{
    NTSTATUS Status;

    if (Case == 0)
    {
        Mapped = NULL;
        Status = Read(RX_CONTEXT_FLAG_WAIT, 1);
        return Status == STATUS_INSUFFICIENT_RESOURCES && FcbHeld == 0 ? 0 : 2;
    }
    Status = Read(0, 0xF001);
    return Status == STATUS_PENDING && FcbHeld == 0 ? 0 : 2;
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
    Run(0, "a read past the valid data with a buffer that cannot be mapped crashed",
        "a read with a buffer that cannot be mapped did not fail with STATUS_INSUFFICIENT_RESOURCES and release the FCB");
    Run(1, "the posted read crashed", "a read posted because the FCB has too many shared owners kept one of them");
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


CASES = {
    'dispatch_pool': lambda read: DISPATCH + function(read('rxce/rxce.c'), 'RxDispatchToWorkerThread') + DISPATCH_MAIN,
    'spin_up': lambda read: SPIN_UP + function(read('rxce/rxce.c'), 'RxSpinUpRequestsDispatcher') + SPIN_UP_MAIN,
    'read': lambda read: READ + function(read('rdbsslib/rdbss.c'), 'RxCommonRead') + READ_MAIN,
}

parser = argparse.ArgumentParser()
parser.add_argument('--root', type=Path, required=True)
parser.add_argument('--cc', required=True)
parser.add_argument('--case', choices=CASES, required=True)
options = parser.parse_args()
library = options.root / 'sdk/lib/drivers'
read = lambda name: (library / name).read_text(errors='replace').replace('\r\n', '\n')
with tempfile.TemporaryDirectory() as temp:
    path, binary = Path(temp) / 'test.c', Path(temp) / 'test'
    path.write_text(COMMON + CASES[options.case](read))
    subprocess.run([options.cc, '-std=gnu11', '-w', '-Werror=implicit-function-declaration',
                    '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
