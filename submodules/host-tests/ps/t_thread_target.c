/*
 * PROJECT:     LiberNT host-native tests
 * LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
 * PURPOSE:     A thread is made in the process its caller may make threads in, with flags a caller may pass, and nothing is
 *              allocated in any other
 * COPYRIGHT:   Copyright 2026 LiberNT
 */

#include <ntoskrnl.h>
#include "ntos/ps/pspriv.h"
#include <hostrt.h>

#undef ExGetPreviousMode
#define ExGetPreviousMode() HostPreviousMode

#define USER_HANDLE   ((HANDLE)(ULONG_PTR)0x40)
#define EVENT_HANDLE  ((HANDLE)(ULONG_PTR)0x44)
#define SYSTEM_HANDLE ((HANDLE)(LONG_PTR)(LONG)0x80000004)
#define TARGET_HANDLE ((HANDLE)(LONG_PTR)(LONG)0x80000100)
#define THREAD_HANDLE ((HANDLE)(ULONG_PTR)0x80)
#define LARGE_RESERVE ((SIZE_T)1 << 46)
#define NEVER         MAXULONG

typedef struct _TEST_HANDLE
{
    HANDLE Value;
    PVOID Object;
    POBJECT_TYPE Type;
    ACCESS_MASK Access;
    BOOLEAN Kernel;
} TEST_HANDLE;

typedef struct _TEST_REGION
{
    PEPROCESS Process;
    ULONG_PTR Base;
    BOOLEAN Live;
} TEST_REGION;

KPROCESSOR_MODE HostPreviousMode = UserMode;
POBJECT_TYPE PsProcessType, PsThreadType;
PVOID PspRtlUserThreadStart = (PVOID)(ULONG_PTR)0x7FF800001000;

static OBJECT_TYPE ProcessType, ThreadType, EventType;
static EPROCESS First, Second, System;
static EWOW64PROCESS Wow64;
static ETHREAD Thread;
static KEVENT Event;
static TEST_HANDLE Handles[5];
static TEST_REGION Regions[8];
static ULONG RegionCount, Lookups, SwapAfter, ProcessReferences, Threads;
static PEPROCESS ThreadProcess, CpuAreaProcess;
static NTSTATUS CreateStatus, CpuAreaStatus;
static ULONG ThreadFlags;

static TEST_HANDLE *
FindHandle(HANDLE Value, KPROCESSOR_MODE Mode)
{
    ULONG i;

    if (Lookups++ == SwapAfter)
    {
        Handles[0].Object = &Second;
        Handles[0].Access = PROCESS_QUERY_LIMITED_INFORMATION;
    }
    for (i = 0; i < RTL_NUMBER_OF(Handles); i++)
    {
        if (Handles[i].Value == Value && Value != NULL && (Mode == KernelMode || !Handles[i].Kernel))
            return &Handles[i];
    }
    return NULL;
}

static PEPROCESS
KernelLookup(HANDLE Value)
{
    TEST_HANDLE *Handle = FindHandle(Value, KernelMode);

    return Handle != NULL && Handle->Type == PsProcessType ? Handle->Object : NULL;
}

NTSTATUS NTAPI
ObReferenceObjectByHandle(HANDLE Value, ACCESS_MASK Access, POBJECT_TYPE Type, KPROCESSOR_MODE Mode, PVOID *Object,
                          POBJECT_HANDLE_INFORMATION Information)
{
    TEST_HANDLE *Handle = FindHandle(Value, Mode);

    *Object = NULL;
    if (Handle == NULL)
        return STATUS_INVALID_HANDLE;
    if (Handle->Type != Type)
        return STATUS_OBJECT_TYPE_MISMATCH;
    if (Mode != KernelMode && (Access & ~Handle->Access) != 0)
        return STATUS_ACCESS_DENIED;
    *Object = Handle->Object;
    ProcessReferences += Type == PsProcessType;
    return STATUS_SUCCESS;
}

LONG_PTR FASTCALL
ObfDereferenceObject(PVOID Object)
{
    ProcessReferences -= Object == &First || Object == &Second || Object == &System;
    return 1;
}

NTSTATUS NTAPI
ObOpenObjectByPointer(PVOID Object, ULONG Attributes, PACCESS_STATE State, ACCESS_MASK Access, POBJECT_TYPE Type,
                      KPROCESSOR_MODE Mode, PHANDLE Handle)
{
    HOST_CHECK((Attributes & OBJ_KERNEL_HANDLE) != 0 && Mode == KernelMode && Handles[4].Value == NULL);
    Handles[4] = (TEST_HANDLE){ TARGET_HANDLE, Object, Type, Access, TRUE };
    *Handle = TARGET_HANDLE;
    return STATUS_SUCCESS;
}

static NTSTATUS
CloseHandle(HANDLE Handle)
{
    if (Handle == THREAD_HANDLE)
        return STATUS_SUCCESS;
    HOST_CHECK(Handle == TARGET_HANDLE && Handles[4].Value == TARGET_HANDLE);
    Handles[4].Value = NULL;
    return STATUS_SUCCESS;
}

NTSTATUS NTAPI ZwClose(HANDLE Handle) { return CloseHandle(Handle); }
NTSTATUS NTAPI ObCloseHandle(HANDLE Handle, KPROCESSOR_MODE Mode) { return CloseHandle(Handle); }

NTSTATUS NTAPI
ZwAllocateVirtualMemory(HANDLE Handle, PVOID *Base, ULONG_PTR ZeroBits, PSIZE_T Size, ULONG Type, ULONG Protect)
{
    PEPROCESS Process = KernelLookup(Handle);

    if (Process == NULL)
        return STATUS_INVALID_HANDLE;
    if ((Type & MEM_RESERVE) == 0)
        return STATUS_SUCCESS;
    if (*Size >= LARGE_RESERVE)
        return STATUS_NO_MEMORY;
    if (RegionCount == RTL_NUMBER_OF(Regions))
        HostFail("too many reservations");
    Regions[RegionCount].Process = Process;
    Regions[RegionCount].Base = (ULONG_PTR)(RegionCount + 1) << 24;
    Regions[RegionCount].Live = TRUE;
    *Base = (PVOID)Regions[RegionCount++].Base;
    return STATUS_SUCCESS;
}

NTSTATUS NTAPI
ZwAllocateVirtualMemoryEx(HANDLE Handle, PVOID *Base, PSIZE_T Size, ULONG Type, ULONG Protect,
                          PMEM_EXTENDED_PARAMETER Parameters, ULONG Count)
{
    return ZwAllocateVirtualMemory(Handle, Base, 0, Size, Type, Protect);
}

NTSTATUS NTAPI
ZwFreeVirtualMemory(HANDLE Handle, PVOID *Base, PSIZE_T Size, ULONG Type)
{
    PEPROCESS Process = KernelLookup(Handle);
    ULONG i;

    for (i = 0; i < RegionCount; i++)
    {
        if (Regions[i].Live && Regions[i].Base == (ULONG_PTR)*Base)
        {
            HOST_CHECK_MSG(Regions[i].Process == Process, "a stack is freed in another process than it was made in");
            if (Regions[i].Process == Process)
                Regions[i].Live = FALSE;
            return STATUS_SUCCESS;
        }
    }
    HOST_CHECK_MSG(FALSE, "%p is freed but was not reserved", *Base);
    return STATUS_MEMORY_NOT_ALLOCATED;
}

BOOLEAN NTAPI
MmGetUserStackRange(PEPROCESS Process, PULONG64 Lowest, PULONG64 Highest)
{
    *Lowest = 0x10000;
    *Highest = 0x7FFFFFFF;
    return TRUE;
}

NTSTATUS NTAPI
PspCaptureAttributes(PPS_ATTRIBUTE_LIST List, KPROCESSOR_MODE Mode, PPSP_CREATE_ATTRIBUTES Attributes)
{
    RtlZeroMemory(Attributes, sizeof(*Attributes));
    return STATUS_SUCCESS;
}

NTSTATUS NTAPI
PspApplyThreadAttributes(PETHREAD Object, PPSP_CREATE_ATTRIBUTES Attributes)
{
    return STATUS_SUCCESS;
}

VOID NTAPI
PsArchInitializeUserThreadContext(PCONTEXT Context, PVOID ThreadStart, PVOID StartRoutine, PVOID Argument, PVOID StackBase)
{
}

NTSTATUS NTAPI
PsGetWow64SystemDll(PEPROCESS Process, PVOID *Base, PULONG ThreadStart)
{
    *ThreadStart = 0x77001000;
    return STATUS_SUCCESS;
}

NTSTATUS NTAPI
PspCreateWow64CpuArea(HANDLE Handle, PINITIAL_TEB InitialTeb, ULONG Eip, ULONG Eax, ULONG Ebx, ULONG Esp)
{
    CpuAreaProcess = KernelLookup(Handle);
    return CpuAreaStatus;
}

NTSTATUS NTAPI
PspCreateThread(PHANDLE ThreadHandle, ACCESS_MASK DesiredAccess, POBJECT_ATTRIBUTES ObjectAttributes, HANDLE ProcessHandle,
                PEPROCESS TargetProcess, PCLIENT_ID ClientId, PCONTEXT ThreadContext, PINITIAL_TEB InitialTeb,
                PINITIAL_TEB Wow64InitialTeb, ULONG CreateFlags, PKSTART_ROUTINE StartRoutine, PVOID StartContext,
                PVOID Win32StartAddress, PCPSP_PROCESS_SOURCE ProcessSource)
{
    NTSTATUS Status;

    if (TargetProcess == NULL)
    {
        Status = ObReferenceObjectByHandle(ProcessHandle, PROCESS_CREATE_THREAD, PsProcessType, HostPreviousMode,
                                           (PVOID *)&TargetProcess, NULL);
        if (!NT_SUCCESS(Status))
            return Status;
        ObfDereferenceObject(TargetProcess);
    }
    if (!NT_SUCCESS(CreateStatus))
        return CreateStatus;
    Threads++;
    ThreadFlags = CreateFlags;
    ThreadProcess = TargetProcess;
    *ThreadHandle = THREAD_HANDLE;
    return STATUS_SUCCESS;
}

#include "thread_stack.h"
#include "thread_create.h"

static void
Reset(ACCESS_MASK Access)
{
    Handles[0] = (TEST_HANDLE){ USER_HANDLE, &First, PsProcessType, Access, FALSE };
    Handles[1] = (TEST_HANDLE){ EVENT_HANDLE, &Event, &EventType, EVENT_ALL_ACCESS, FALSE };
    Handles[2] = (TEST_HANDLE){ SYSTEM_HANDLE, &System, PsProcessType, PROCESS_ALL_ACCESS, TRUE };
    Handles[3] = (TEST_HANDLE){ THREAD_HANDLE, &Thread, PsThreadType, THREAD_ALL_ACCESS, FALSE };
    Handles[4].Value = NULL;
    RegionCount = Lookups = ProcessReferences = Threads = 0;
    SwapAfter = NEVER;
    ThreadProcess = CpuAreaProcess = NULL;
    CreateStatus = CpuAreaStatus = STATUS_SUCCESS;
    First.WoW64Process = NULL;
}

static ULONG
LiveRegions(PEPROCESS Process)
{
    ULONG i, Count = 0;

    for (i = 0; i < RegionCount; i++)
        Count += Regions[i].Live && Regions[i].Process == Process;
    return Count;
}

static NTSTATUS
Create(HANDLE Process, SIZE_T Reserve)
{
    HANDLE Handle = NULL;
    NTSTATUS Status = NtCreateThreadEx(&Handle, THREAD_ALL_ACCESS, NULL, Process, (PVOID)(ULONG_PTR)0x401000, NULL, 0, 0, 0,
                                       Reserve, NULL);

    HOST_CHECK((Handle != NULL) == NT_SUCCESS(Status) && Threads == NT_SUCCESS(Status));
    HOST_CHECK_MSG(ProcessReferences == 0 && Handles[4].Value == NULL, "%u references and handle %p are left",
                   (unsigned)ProcessReferences, Handles[4].Value);
    return Status;
}

static NTSTATUS
CreateFromContext(HANDLE Process)
{
    HANDLE Handle = NULL;
    INITIAL_TEB InitialTeb = {0};
    CLIENT_ID ClientId;
    NTSTATUS Status = PspCreateWow64ThreadFromContext(&Handle, THREAD_ALL_ACCESS, NULL, Process, HostPreviousMode, &ClientId,
                                                      0x77001000, 0x401000, 0, 0x30000, &InitialTeb, 0);

    HOST_CHECK((Handle != NULL) == NT_SUCCESS(Status) && Threads == NT_SUCCESS(Status));
    HOST_CHECK(ProcessReferences == 0 && Handles[4].Value == NULL);
    return Status;
}

static void
Refused(HANDLE Process, SIZE_T Reserve, NTSTATUS Expected)
{
    NTSTATUS Status;

    Reset(PROCESS_QUERY_LIMITED_INFORMATION);
    Status = Create(Process, Reserve);
    HOST_CHECK_MSG(Status == Expected, "handle %p with a reserve of %#zx gives %#x, not %#x", Process, (size_t)Reserve,
                   (unsigned)Status, (unsigned)Expected);
    HOST_CHECK_MSG(RegionCount == 0, "handle %p has %u stacks made before it is refused", Process, (unsigned)RegionCount);
}

static void
CheckFlags(void)
{
    static const ULONG Valid[] = { 0x01, 0x02, 0x04, 0x10, 0x20, 0x40, 0x77 };
    static const ULONG Invalid[] = { 0x80, 0x81, 0xFF, 0x100, 0x10000, 0x80000000, 0xFFFFFF80, 0xFFFFFFFF };
    HANDLE Handle;
    NTSTATUS Status;
    ULONG i, Mode;

    for (Mode = KernelMode; Mode <= UserMode; Mode++)
    {
        HostPreviousMode = (KPROCESSOR_MODE)Mode;
        for (i = 0; i < RTL_NUMBER_OF(Valid); i++)
        {
            Reset(PROCESS_CREATE_THREAD);
            Handle = NULL;
            Status = NtCreateThreadEx(&Handle, THREAD_ALL_ACCESS, NULL, USER_HANDLE, (PVOID)(ULONG_PTR)0x401000, NULL,
                                      Valid[i], 0, 0, 0, NULL);
            HOST_CHECK_MSG(Status == STATUS_SUCCESS && Handle == THREAD_HANDLE && Threads == 1 && ThreadFlags == Valid[i],
                           "mode %u, flags %#x: %#x, flags %#x reach the thread", (unsigned)Mode, (unsigned)Valid[i],
                           (unsigned)Status, (unsigned)ThreadFlags);
        }
        for (i = 0; i < RTL_NUMBER_OF(Invalid); i++)
        {
            Reset(PROCESS_CREATE_THREAD);
            Handle = NULL;
            Status = NtCreateThreadEx(&Handle, THREAD_ALL_ACCESS, NULL, USER_HANDLE, (PVOID)(ULONG_PTR)0x401000, NULL,
                                      Invalid[i], 0, 0, 0, NULL);
            HOST_CHECK_MSG(Status == STATUS_INVALID_PARAMETER_7, "mode %u, flags %#x: %#x", (unsigned)Mode,
                           (unsigned)Invalid[i], (unsigned)Status);
            HOST_CHECK_MSG(Handle == NULL && Threads == 0 && RegionCount == 0 && Lookups == 0,
                           "mode %u, flags %#x: %u threads, %u stacks", (unsigned)Mode, (unsigned)Invalid[i],
                           (unsigned)Threads, (unsigned)RegionCount);
        }
    }

    HostPreviousMode = UserMode;
    Reset(PROCESS_QUERY_LIMITED_INFORMATION);
    HOST_CHECK(NtCreateThreadEx((PHANDLE)1, THREAD_ALL_ACCESS, NULL, NULL, NULL, NULL, 0x80, 0, 0, 0, NULL) ==
               STATUS_INVALID_PARAMETER_7);
}

int
main(void)
{
    ULONG Swap, Wow, Total;

    PsProcessType = &ProcessType;
    PsThreadType = &ThreadType;

    Refused(USER_HANDLE, 0, STATUS_ACCESS_DENIED);
    Refused(USER_HANDLE, LARGE_RESERVE, STATUS_ACCESS_DENIED);
    Refused(SYSTEM_HANDLE, 0, STATUS_INVALID_HANDLE);
    Refused(SYSTEM_HANDLE, LARGE_RESERVE, STATUS_INVALID_HANDLE);
    Refused(EVENT_HANDLE, 0, STATUS_OBJECT_TYPE_MISMATCH);
    Refused(EVENT_HANDLE, LARGE_RESERVE, STATUS_OBJECT_TYPE_MISMATCH);
    Refused(NULL, 0, STATUS_INVALID_HANDLE);

    for (Wow = 0; Wow < 2; Wow++)
    {
        Reset(PROCESS_CREATE_THREAD);
        First.WoW64Process = Wow ? &Wow64 : NULL;
        HOST_CHECK(Create(USER_HANDLE, 0) == STATUS_SUCCESS);
        HOST_CHECK(ThreadProcess == &First && LiveRegions(&First) == 1 + Wow && CpuAreaProcess == (Wow ? &First : NULL));
        Total = Lookups;

        Reset(PROCESS_CREATE_THREAD);
        HOST_CHECK(Create(USER_HANDLE, LARGE_RESERVE) == STATUS_NO_MEMORY && RegionCount == 0);

        Reset(PROCESS_CREATE_THREAD);
        First.WoW64Process = Wow ? &Wow64 : NULL;
        CreateStatus = STATUS_PROCESS_IS_TERMINATING;
        HOST_CHECK(Create(USER_HANDLE, 0) == STATUS_PROCESS_IS_TERMINATING);
        HOST_CHECK(RegionCount == 1 + Wow && LiveRegions(&First) == 0);

        for (Swap = 1; Swap < Total; Swap++)
        {
            Reset(PROCESS_CREATE_THREAD);
            First.WoW64Process = Wow ? &Wow64 : NULL;
            SwapAfter = Swap;
            Create(USER_HANDLE, 0);
            HOST_CHECK_MSG(ThreadProcess == &First && LiveRegions(&First) == 1 + Wow,
                           "handle changed after %u lookups: %u stacks in the process, thread made: %u", (unsigned)Swap,
                           (unsigned)LiveRegions(&First), (unsigned)Threads);
            HOST_CHECK_MSG(LiveRegions(&Second) == 0 && CpuAreaProcess != &Second,
                           "handle changed after %u lookups: %u stacks in the other process", (unsigned)Swap,
                           (unsigned)LiveRegions(&Second));
        }
    }

    Reset(PROCESS_CREATE_THREAD);
    First.WoW64Process = &Wow64;
    CpuAreaStatus = STATUS_ACCESS_VIOLATION;
    HOST_CHECK(Create(USER_HANDLE, 0) == STATUS_ACCESS_VIOLATION && RegionCount == 2 && LiveRegions(&First) == 0);

    Reset(PROCESS_QUERY_LIMITED_INFORMATION);
    First.WoW64Process = &Wow64;
    HOST_CHECK(CreateFromContext(USER_HANDLE) == STATUS_ACCESS_DENIED && RegionCount == 0);
    Reset(PROCESS_CREATE_THREAD);
    HOST_CHECK(CreateFromContext(USER_HANDLE) == STATUS_INVALID_PARAMETER && RegionCount == 0);
    Reset(PROCESS_CREATE_THREAD);
    First.WoW64Process = &Wow64;
    HOST_CHECK(CreateFromContext(USER_HANDLE) == STATUS_SUCCESS && ThreadProcess == &First && LiveRegions(&First) == 1);
    Total = Lookups;
    Reset(PROCESS_CREATE_THREAD);
    First.WoW64Process = &Wow64;
    CreateStatus = STATUS_PROCESS_IS_TERMINATING;
    HOST_CHECK(CreateFromContext(USER_HANDLE) == STATUS_PROCESS_IS_TERMINATING && LiveRegions(&First) == 0);
    for (Swap = 1; Swap < Total; Swap++)
    {
        Reset(PROCESS_CREATE_THREAD);
        First.WoW64Process = &Wow64;
        SwapAfter = Swap;
        CreateFromContext(USER_HANDLE);
        HOST_CHECK_MSG(ThreadProcess == &First && LiveRegions(&First) == 1 && LiveRegions(&Second) == 0,
                       "32-bit state, handle changed after %u lookups: %u and %u stacks, thread made: %u", (unsigned)Swap,
                       (unsigned)LiveRegions(&First), (unsigned)LiveRegions(&Second), (unsigned)Threads);
    }
    CheckFlags();
    return HOST_CHECK_DONE();
}
