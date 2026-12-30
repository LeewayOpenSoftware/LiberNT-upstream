/*
 * PROJECT:     LiberNT host-native tests
 * LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
 * PURPOSE:     A thread whose creation fails because its client ID or its handle cannot be written never reaches user mode
 * COPYRIGHT:   Copyright 2026 LiberNT
 */

#include <ntoskrnl.h>
#include "ntos/ps/pspriv.h"
#include <hostrt.h>
#include <sys/mman.h>

#undef ExGetPreviousMode
#define ExGetPreviousMode() HostPreviousMode

#define THREAD_HANDLE ((HANDLE)(ULONG_PTR)0x80)
#define THREAD_ID     ((HANDLE)(ULONG_PTR)0x1234)
#define PROCESS_ID    ((HANDLE)(ULONG_PTR)0x5678)

KPROCESSOR_MODE HostPreviousMode = UserMode;
POBJECT_TYPE PsProcessType, PsThreadType;
ULONG MmReadClusterSize = 7;
ULONG PspProcessNotifyRoutineCount, PspThreadNotifyRoutineCount;

static ETHREAD Creator;
static EPROCESS Process;
static TEB Teb;
static union { ETHREAD Thread; UCHAR Bytes[sizeof(ETHREAD) + 4096]; } New;
static ULONG Handles, ProcessReferences, UserModeEntries, Terminations, Readied, Held, Started;
static NTSTATUS InsertStatus;
static HANDLE Written;

NTSTATUS NTAPI
ObCreateObject(KPROCESSOR_MODE ProbeMode, POBJECT_TYPE Type, POBJECT_ATTRIBUTES Attributes, KPROCESSOR_MODE Mode,
               PVOID Context, ULONG Size, ULONG Paged, ULONG NonPaged, PVOID *Object)
{
    HOST_CHECK(Size <= sizeof(New));
    *Object = &New.Thread;
    return STATUS_SUCCESS;
}

LONG_PTR FASTCALL
ObfReferenceObject(PVOID Object)
{
    ProcessReferences += Object == &Process;
    return 1;
}

LONG_PTR FASTCALL
ObfDereferenceObject(PVOID Object)
{
    ProcessReferences -= Object == &Process;
    return 1;
}

NTSTATUS NTAPI
ObInsertObject(PVOID Object, PACCESS_STATE State, ACCESS_MASK Access, ULONG Bias, PVOID *NewObject, PHANDLE Handle)
{
    if (!NT_SUCCESS(InsertStatus))
        return InsertStatus;
    Handles++;
    *Handle = THREAD_HANDLE;
    return STATUS_SUCCESS;
}

static NTSTATUS
CloseHandle(HANDLE Handle)
{
    HOST_CHECK(Handle == THREAD_HANDLE && Handles == 1);
    Handles--;
    return STATUS_SUCCESS;
}

NTSTATUS NTAPI ZwClose(HANDLE Handle) { return CloseHandle(Handle); }
NTSTATUS NTAPI ObCloseHandle(HANDLE Handle, KPROCESSOR_MODE Mode) { return CloseHandle(Handle); }

NTSTATUS NTAPI
PspInsertCid(PVOID Object, PHANDLE Cid)
{
    *Cid = THREAD_ID;
    return STATUS_SUCCESS;
}

PVOID NTAPI MmCreateKernelStack(BOOLEAN Gui, UCHAR Node) { return &New; }

NTSTATUS NTAPI
MmCreateTeb(PEPROCESS Target, PCLIENT_ID ClientId, PINITIAL_TEB InitialTeb, PINITIAL_TEB Wow64InitialTeb, PTEB *Base)
{
    *Base = &Teb;
    return STATUS_SUCCESS;
}

NTSTATUS NTAPI
KeInitThread(PKTHREAD Thread, PVOID KernelStack, PKSYSTEM_ROUTINE SystemRoutine, PKSTART_ROUTINE StartRoutine,
             PVOID StartContext, PCONTEXT Context, PVOID TebBase, PKPROCESS Owner)
{
    Thread->Teb = TebBase;
    Thread->Process = Owner;
    Thread->ApcState.Process = Owner;
    Thread->State = Initialized;
    return STATUS_SUCCESS;
}

NTSTATUS NTAPI
PspInsertThread(PETHREAD Thread, PEPROCESS Target, BOOLEAN FirstThread)
{
    Target->ActiveThreads++;
    return STATUS_SUCCESS;
}

ULONG NTAPI KeSuspendThread(PKTHREAD Thread) { return Thread->SuspendCount++; }

ULONG NTAPI
KeForceResumeThread(PKTHREAD Thread)
{
    ULONG Count = Thread->SuspendCount;

    Thread->SuspendCount = 0;
    return Count;
}

VOID NTAPI KeStartThread(PKTHREAD Thread)
{
    HOST_CHECK(Thread->State == Initialized && Started == 0);
    Started++;
}

VOID NTAPI PspLabelWithPrimaryToken(PVOID Object, PEPROCESS Target) { }
VOID NTAPI DbgkCreateThread(PETHREAD Thread, PVOID StartAddress) { }
NTSTATUS NTAPI PspTerminateProcess(PEPROCESS Target, NTSTATUS Status) { return STATUS_SUCCESS; }

VOID NTAPI
PspArchInitializeUserThreadStartup(PKEXCEPTION_FRAME ExceptionFrame, PKTRAP_FRAME TrapFrame)
{
    UserModeEntries++;
}

NTSTATUS NTAPI
PspTerminateThreadByPointer(PETHREAD Thread, NTSTATUS ExitStatus, BOOLEAN Self)
{
    HOST_CHECK(Self && Thread == PsGetCurrentThread() && Thread == &New.Thread);
    Terminations++;
    return STATUS_SUCCESS;
}

#include "thread_outputs.h"

/* A suspended thread stops before its first look at anything, so only one that is not held gets to its start-up */
VOID NTAPI
KeReadyThread(PKTHREAD Thread)
{
    HOST_CHECK(Thread == &New.Thread.Tcb && Started == 1 && Readied == 0);
    Readied++;
    if (Thread->SuspendCount != 0)
    {
        Held++;
        return;
    }
    __writegsqword(FIELD_OFFSET(KIPCR, Prcb.CurrentThread), (ULONG64)Thread);
    PspUserThreadStartup(NULL, NULL);
    __writegsqword(FIELD_OFFSET(KIPCR, Prcb.CurrentThread), (ULONG64)&Creator);
}

static NTSTATUS
Create(PHANDLE Handle, PCLIENT_ID ClientId, BOOLEAN Suspended, NTSTATUS Insert)
{
    CONTEXT Context;
    INITIAL_TEB InitialTeb;

    memset(&Context, 0, sizeof(Context));
    memset(&InitialTeb, 0, sizeof(InitialTeb));
    memset(&Process, 0, sizeof(Process));
    Process.UniqueProcessId = PROCESS_ID;
    Process.CreateReported = TRUE;
    Handles = ProcessReferences = UserModeEntries = Terminations = Readied = Held = Started = 0;
    InsertStatus = Insert;
    return PspCreateThread(Handle, THREAD_ALL_ACCESS, NULL, NULL, &Process, ClientId, &Context, &InitialTeb, NULL,
                           Suspended ? THREAD_CREATE_FLAGS_CREATE_SUSPENDED : 0, NULL, NULL, NULL, NULL);
}

static void
Fails(const char *What, PHANDLE Handle, PCLIENT_ID ClientId, BOOLEAN Suspended, NTSTATUS Insert, NTSTATUS Expected)
{
    NTSTATUS Status;

    Written = NULL;
    Status = Create(Handle, ClientId, Suspended, Insert);
    HOST_CHECK_MSG(Written == NULL, "%s%s: handle %p is returned", What, Suspended ? ", suspended" : "", Written);
    HOST_CHECK_MSG(Status == Expected, "%s%s: %#x, not %#x", What, Suspended ? ", suspended" : "", (unsigned)Status,
                   (unsigned)Expected);
    HOST_CHECK_MSG(Handles == 0, "%s%s: the handle stays open", What, Suspended ? ", suspended" : "");
    HOST_CHECK_MSG(UserModeEntries == 0, "%s%s: the thread runs in user mode", What, Suspended ? ", suspended" : "");
    HOST_CHECK_MSG(Readied == 1 && Held == 0 && Terminations == 1, "%s%s: readied %u, held %u, ended %u", What,
                   Suspended ? ", suspended" : "", (unsigned)Readied, (unsigned)Held, (unsigned)Terminations);
    HOST_CHECK_MSG(ProcessReferences == 1, "%s%s: %u process references", What, Suspended ? ", suspended" : "",
                   (unsigned)ProcessReferences);
}

int
main(void)
{
    PVOID NoAccess = mmap(NULL, PAGE_SIZE, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    CLIENT_ID ClientId;
    HANDLE Handle;
    ULONG Suspended;

    if (NoAccess == MAP_FAILED)
        HostFail("mmap");
    Creator.Tcb.ApcState.Process = &Process.Pcb;
    __writegsqword(FIELD_OFFSET(KIPCR, Prcb.CurrentThread), (ULONG64)&Creator);

    for (Suspended = 0; Suspended < 2; Suspended++)
    {
        Handle = NULL;
        ClientId.UniqueProcess = ClientId.UniqueThread = NULL;
        HOST_CHECK(Create(&Handle, &ClientId, (BOOLEAN)Suspended, STATUS_SUCCESS) == STATUS_SUCCESS);
        HOST_CHECK(Handle == THREAD_HANDLE && Handles == 1);
        HOST_CHECK(ClientId.UniqueProcess == PROCESS_ID && ClientId.UniqueThread == THREAD_ID);
        HOST_CHECK(Readied == 1 && Held == Suspended && UserModeEntries == !Suspended && Terminations == 0);
        HOST_CHECK(ProcessReferences == 1);

        HOST_CHECK(Create(&Handle, NULL, (BOOLEAN)Suspended, STATUS_SUCCESS) == STATUS_SUCCESS && Handles == 1);

        Fails("client ID", &Written, NoAccess, (BOOLEAN)Suspended, STATUS_SUCCESS, STATUS_ACCESS_VIOLATION);
        Fails("handle", NoAccess, &ClientId, (BOOLEAN)Suspended, STATUS_SUCCESS, STATUS_ACCESS_VIOLATION);
        Fails("both", NoAccess, NoAccess, (BOOLEAN)Suspended, STATUS_SUCCESS, STATUS_ACCESS_VIOLATION);
        Fails("insertion", &Written, &ClientId, (BOOLEAN)Suspended, STATUS_ACCESS_DENIED, STATUS_ACCESS_DENIED);
    }
    return HOST_CHECK_DONE();
}
