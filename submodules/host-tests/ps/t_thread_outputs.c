/*
 * PROJECT:     LiberNT host-native tests
 * LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
 * PURPOSE:     A thread is placed and its creator told about it before it runs, and one whose creation fails never reaches
 *              user mode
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
#define TARGET_HANDLE ((HANDLE)(LONG_PTR)(LONG)0x80000100)
#define PROCESSORS    4
#define ALL_PROCESSORS (((KAFFINITY)1 << PROCESSORS) - 1)
#define NO_PROCESSOR  MAXULONG

KPROCESSOR_MODE HostPreviousMode = UserMode;
POBJECT_TYPE PsProcessType, PsThreadType;
ULONG MmReadClusterSize = 7;
ULONG PspProcessNotifyRoutineCount, PspThreadNotifyRoutineCount;
PVOID PspRtlUserThreadStart;

static ETHREAD Creator;
static EPROCESS Process;
static TEB Teb;
static union { ETHREAD Thread; UCHAR Bytes[sizeof(ETHREAD) + 4096]; } New;
static ULONG Handles, ProcessReferences, UserModeEntries, Terminations, Readied, Held, Started;
static ULONG Made, Stacks, Ideal;
static KAFFINITY Affinity, ProcessAffinity, ConfineTo;
static NTSTATUS InsertStatus;
static HANDLE Written;
static CLIENT_ID ClientId;
static PVOID TebAddress, Page;
static PSP_CREATE_ATTRIBUTES Wanted;
static struct { KAFFINITY Affinity; ULONG Ideal; PVOID TebAddress; HANDLE Thread; } AtStart;

NTSTATUS NTAPI
ObCreateObject(KPROCESSOR_MODE ProbeMode, POBJECT_TYPE Type, POBJECT_ATTRIBUTES Attributes, KPROCESSOR_MODE Mode,
               PVOID Context, ULONG Size, ULONG Paged, ULONG NonPaged, PVOID *Object)
{
    HOST_CHECK(Size <= sizeof(New));
    Made++;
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
    HOST_CHECK_MSG(Started == 1, "the thread can be opened before it is started, which resets what is set on it");
    if (!NT_SUCCESS(InsertStatus))
        return InsertStatus;
    Handles++;
    *Handle = THREAD_HANDLE;
    return STATUS_SUCCESS;
}

NTSTATUS NTAPI
ObReferenceObjectByHandle(HANDLE Handle, ACCESS_MASK Access, POBJECT_TYPE Type, KPROCESSOR_MODE Mode, PVOID *Object,
                          POBJECT_HANDLE_INFORMATION Information)
{
    *Object = Handle == THREAD_HANDLE ? (PVOID)&New.Thread : (PVOID)&Process;
    ObfReferenceObject(*Object);
    return STATUS_SUCCESS;
}

NTSTATUS NTAPI
ObOpenObjectByPointer(PVOID Object, ULONG Attributes, PACCESS_STATE State, ACCESS_MASK Access, POBJECT_TYPE Type,
                      KPROCESSOR_MODE Mode, PHANDLE Handle)
{
    *Handle = TARGET_HANDLE;
    return STATUS_SUCCESS;
}

static NTSTATUS
CloseHandle(HANDLE Handle)
{
    if (Handle == TARGET_HANDLE)
        return STATUS_SUCCESS;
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
PspAllocateUserStack(HANDLE Target, ULONG_PTR ZeroBits, SIZE_T Reserve, SIZE_T Commit, SIZE_T Guard, PINITIAL_TEB InitialTeb)
{
    memset(InitialTeb, 0, sizeof(*InitialTeb));
    Stacks++;
    return STATUS_SUCCESS;
}

NTSTATUS NTAPI
ZwFreeVirtualMemory(HANDLE Target, PVOID *Base, PSIZE_T Size, ULONG Type)
{
    Stacks--;
    return STATUS_SUCCESS;
}

VOID NTAPI
PsArchInitializeUserThreadContext(PCONTEXT Context, PVOID ThreadStart, PVOID StartRoutine, PVOID Argument, PVOID StackBase)
{
}

NTSTATUS NTAPI
PspCaptureAttributes(PPS_ATTRIBUTE_LIST List, KPROCESSOR_MODE Mode, PPSP_CREATE_ATTRIBUTES Attributes)
{
    *Attributes = Wanted;
    return STATUS_SUCCESS;
}

USHORT NTAPI KeQueryActiveGroupCount(VOID) { return 1; }
KAFFINITY NTAPI KeQueryGroupAffinity(USHORT Group) { return Group == 0 ? ALL_PROCESSORS : 0; }
KAFFINITY NTAPI KeQueryGroupAffinityProcess(PKPROCESS Target, USHORT Group) { return Group == 0 ? ProcessAffinity : 0; }

ULONG NTAPI
KeGetProcessorIndexFromNumber(PPROCESSOR_NUMBER Number)
{
    return Number->Group == 0 && Number->Number < PROCESSORS ? Number->Number : INVALID_PROCESSOR_INDEX;
}

VOID NTAPI
KeSetGroupAffinityThread(PKTHREAD Thread, USHORT Group, KAFFINITY Mask)
{
    HOST_CHECK(Thread == &New.Thread.Tcb && Started == 1 && Group == 0);
    Affinity = Mask;
}

NTSTATUS NTAPI
KeSetIdealProcessorThreadEx(PKTHREAD Thread, PPROCESSOR_NUMBER Number, PPROCESSOR_NUMBER Previous)
{
    ULONG Index = KeGetProcessorIndexFromNumber(Number);

    HOST_CHECK(Thread == &New.Thread.Tcb && Started == 1);
    if (Index == INVALID_PROCESSOR_INDEX)
        return STATUS_INVALID_PARAMETER;
    Ideal = Index;
    return STATUS_SUCCESS;
}

/* A page the caller takes away after it was probed */
NTSTATUS NTAPI
PspInsertThread(PETHREAD Thread, PEPROCESS Target, BOOLEAN FirstThread)
{
    if (mprotect(Page, PAGE_SIZE, PROT_NONE) != 0)
        HostFail("mprotect");
    if (ConfineTo != 0)
        ProcessAffinity = ConfineTo;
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
    Affinity = ProcessAffinity;
    Ideal = NO_PROCESSOR;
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

#include "thread_attributes.h"
#include "thread_outputs.h"

/* A suspended thread stops before its first look at anything, so only one that is not held gets to its start-up */
VOID NTAPI
KeReadyThread(PKTHREAD Thread)
{
    HOST_CHECK(Thread == &New.Thread.Tcb && Started == 1 && Readied == 0);
    Readied++;
    AtStart.Affinity = Affinity;
    AtStart.Ideal = Ideal;
    AtStart.TebAddress = TebAddress;
    AtStart.Thread = Written;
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
Create(PHANDLE Handle, BOOLEAN Suspended, NTSTATUS Insert)
{
    memset(&Process, 0, sizeof(Process));
    memset(&AtStart, 0, sizeof(AtStart));
    if (mprotect(Page, PAGE_SIZE, PROT_READ | PROT_WRITE) != 0)
        HostFail("mprotect");
    Process.UniqueProcessId = PROCESS_ID;
    Process.CreateReported = TRUE;
    ProcessAffinity = 0x7;
    Handles = ProcessReferences = UserModeEntries = Terminations = Readied = Held = Started = Made = Stacks = 0;
    InsertStatus = Insert;
    Written = TebAddress = ClientId.UniqueProcess = ClientId.UniqueThread = NULL;
    return NtCreateThreadEx(Handle, THREAD_ALL_ACCESS, NULL, NtCurrentProcess(), (PVOID)(ULONG_PTR)0x401000, NULL,
                            Suspended ? THREAD_CREATE_FLAGS_CREATE_SUSPENDED : 0, 0, 0, 0, NULL);
}

static void
Want(PCLIENT_ID Client, PVOID *Teb)
{
    memset(&Wanted, 0, sizeof(Wanted));
    Wanted.ClientId = Client;
    Wanted.TebAddress = Teb;
}

static void
WantAffinity(USHORT Group, KAFFINITY Mask)
{
    Want(&ClientId, &TebAddress);
    Wanted.HasGroupAffinity = TRUE;
    Wanted.GroupAffinity.Group = Group;
    Wanted.GroupAffinity.Mask = Mask;
}

static void
WantIdeal(USHORT Group, UCHAR Number)
{
    Want(&ClientId, &TebAddress);
    Wanted.HasIdealProcessor = TRUE;
    Wanted.IdealProcessor.Group = Group;
    Wanted.IdealProcessor.Number = Number;
}

static void
Works(const char *What, BOOLEAN Suspended, KAFFINITY Mask, ULONG Number)
{
    NTSTATUS Status = Create(&Written, Suspended, STATUS_SUCCESS);

    HOST_CHECK_MSG(Status == STATUS_SUCCESS, "%s: %#x", What, (unsigned)Status);
    HOST_CHECK(Written == THREAD_HANDLE && Handles == 1 && Stacks == 1 && Made == 1);
    HOST_CHECK(Wanted.ClientId == NULL || (ClientId.UniqueProcess == PROCESS_ID && ClientId.UniqueThread == THREAD_ID));
    HOST_CHECK(Wanted.TebAddress == NULL || TebAddress == &Teb);
    HOST_CHECK(Readied == 1 && Held == Suspended && UserModeEntries == !Suspended && Terminations == 0);
    HOST_CHECK(ProcessReferences == 1);
    HOST_CHECK_MSG(AtStart.Affinity == Mask && AtStart.Ideal == Number, "%s: readied with affinity %#zx and processor %d",
                   What, (size_t)AtStart.Affinity, (int)AtStart.Ideal);
    HOST_CHECK_MSG(AtStart.Thread == Written && AtStart.TebAddress == TebAddress,
                   "%s: readied when its creator has handle %p and block %p", What, AtStart.Thread, AtStart.TebAddress);
}

/* Attributes that make no sense are found before there is a thread; an address that fails ends the thread made for it */
static void
Fails(const char *What, PHANDLE Handle, BOOLEAN Suspended, NTSTATUS Insert, NTSTATUS Expected, BOOLEAN Thread)
{
    NTSTATUS Status = Create(Handle, Suspended, Insert);
    const char *State = Suspended ? ", suspended" : "";

    HOST_CHECK_MSG(Written == NULL, "%s%s: handle %p is returned", What, State, Written);
    HOST_CHECK_MSG(Status == Expected, "%s%s: %#x, not %#x", What, State, (unsigned)Status, (unsigned)Expected);
    HOST_CHECK_MSG(Handles == 0, "%s%s: the handle stays open", What, State);
    HOST_CHECK_MSG(UserModeEntries == 0, "%s%s: the thread runs in user mode", What, State);
    HOST_CHECK_MSG(Made == Thread && Readied == Thread && Held == 0 && Terminations == Thread,
                   "%s%s: made %u, readied %u, held %u, ended %u", What, State, (unsigned)Made, (unsigned)Readied,
                   (unsigned)Held, (unsigned)Terminations);
    HOST_CHECK_MSG(Stacks == 0, "%s%s: the user stack stays", What, State);
    HOST_CHECK_MSG(ProcessReferences == Thread, "%s%s: %u process references", What, State, (unsigned)ProcessReferences);
}

int
main(void)
{
    ULONG Suspended, Mode;

    Page = mmap(NULL, PAGE_SIZE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (Page == MAP_FAILED)
        HostFail("mmap");
    Creator.Tcb.ApcState.Process = &Process.Pcb;
    __writegsqword(FIELD_OFFSET(KIPCR, Prcb.CurrentThread), (ULONG64)&Creator);

    for (Suspended = 0; Suspended < 2; Suspended++)
    {
        for (Mode = KernelMode; Mode <= UserMode; Mode++)
        {
            HostPreviousMode = (KPROCESSOR_MODE)Mode;
            Want(NULL, NULL);
            Works("no attributes", (BOOLEAN)Suspended, 0x7, NO_PROCESSOR);
            Want(&ClientId, &TebAddress);
            Works("client ID and block", (BOOLEAN)Suspended, 0x7, NO_PROCESSOR);
            WantAffinity(0, 0x6);
            Works("affinity", (BOOLEAN)Suspended, 0x6, NO_PROCESSOR);
            WantIdeal(0, 2);
            Works("ideal processor", (BOOLEAN)Suspended, 0x7, 2);
            WantAffinity(0, 0x3);
            Wanted.HasIdealProcessor = TRUE;
            Wanted.IdealProcessor.Number = 1;
            Works("both", (BOOLEAN)Suspended, 0x3, 1);
            WantAffinity(0, 0x6);
            ConfineTo = 0x1;
            Works("affinity, process confined meanwhile", (BOOLEAN)Suspended, 0x1, NO_PROCESSOR);
            ConfineTo = 0;

            WantAffinity(1, 0x1);
            Fails("affinity, no such group", &Written, (BOOLEAN)Suspended, STATUS_SUCCESS, STATUS_INVALID_PARAMETER, FALSE);
            WantAffinity(0, 0);
            Fails("empty affinity", &Written, (BOOLEAN)Suspended, STATUS_SUCCESS, STATUS_INVALID_PARAMETER, FALSE);
            WantAffinity(0, 0x9);
            Fails("affinity outside the process", &Written, (BOOLEAN)Suspended, STATUS_SUCCESS, STATUS_INVALID_PARAMETER,
                  FALSE);
            WantIdeal(0, PROCESSORS);
            Fails("no such ideal processor", &Written, (BOOLEAN)Suspended, STATUS_SUCCESS, STATUS_INVALID_PARAMETER, FALSE);
            WantIdeal(1, 0);
            Fails("ideal processor, no such group", &Written, (BOOLEAN)Suspended, STATUS_SUCCESS, STATUS_INVALID_PARAMETER,
                  FALSE);
            Want(&ClientId, &TebAddress);
            Fails("insertion", &Written, (BOOLEAN)Suspended, STATUS_ACCESS_DENIED, STATUS_ACCESS_DENIED, TRUE);
        }

        Want(Page, NULL);
        Fails("client ID", &Written, (BOOLEAN)Suspended, STATUS_SUCCESS, STATUS_ACCESS_VIOLATION, TRUE);
        Want(&ClientId, Page);
        Fails("block address", &Written, (BOOLEAN)Suspended, STATUS_SUCCESS, STATUS_ACCESS_VIOLATION, TRUE);
        Want(&ClientId, &TebAddress);
        Fails("handle", Page, (BOOLEAN)Suspended, STATUS_SUCCESS, STATUS_ACCESS_VIOLATION, TRUE);
        Want(Page, Page);
        Fails("all three", Page, (BOOLEAN)Suspended, STATUS_SUCCESS, STATUS_ACCESS_VIOLATION, TRUE);
    }
    return HOST_CHECK_DONE();
}
