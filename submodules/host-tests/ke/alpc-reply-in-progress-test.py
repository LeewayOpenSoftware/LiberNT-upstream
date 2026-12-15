# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Check that an ALPC message stays with its replier while the reply is written outside the port lock
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
import pathlib
import subprocess
import tempfile

PREFIX = r'''
#include <stddef.h>
#include <stdio.h>
#include <string.h>
typedef unsigned char BOOLEAN;
typedef short CSHORT;
typedef unsigned short USHORT;
typedef unsigned int ULONG, ACCESS_MASK;
typedef int NTSTATUS;
typedef void *PVOID, *HANDLE;
typedef char KPROCESSOR_MODE;
typedef union { long long QuadPart; } LARGE_INTEGER, *PLARGE_INTEGER;
#define VOID void
#define NTAPI
#define TRUE 1
#define FALSE 0
#define _In_
#define _In_opt_
#define _Out_
#define _Out_opt_
#define KernelMode 0
#define PAGED_CODE()
#define WrLpcReply 0
#define PORT_CONNECT 1
#define STATUS_SUCCESS ((NTSTATUS)0)
#define STATUS_TIMEOUT ((NTSTATUS)0x102)
#define STATUS_MESSAGE_RETRIEVED ((NTSTATUS)0x4000002E)
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xC000000D)
#define STATUS_PORT_DISCONNECTED ((NTSTATUS)0xC0000037)
#define STATUS_MESSAGE_NOT_FOUND ((NTSTATUS)0xC0000109)
#define STATUS_MESSAGE_LOST ((NTSTATUS)0xC0000701)
#define STATUS_REQUEST_CANCELED ((NTSTATUS)0xC0000703)
#define STATUS_CONTEXT_MISMATCH ((NTSTATUS)0xC0000719)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define LPC_CANCELED 12
#define LPC_CONTINUATION_REQUIRED 0x2000
#define ALPC_CANCELFLG_TRY_CANCEL 0x00000001
#define ALPC_CANCELFLG_NO_CONTEXT_CHECK 0x00000008
#define ALPC_PORT_TYPE_MASK 0x00000003
#define ALPC_PORT_TYPE_SERVER 0x00000002
#define ALPC_PORT_FLAG_WAITABLE 0x00000020
#define ALPC_MSG_STATE_QUEUED 0x00000001
#define ALPC_MSG_STATE_PENDING 0x00000002
#define ALPC_MSG_STATE_REPLIED 0x00000004
#define ALPC_MSG_STATE_CANCELED 0x00000008
#define ALPC_MSG_STATE_REFUSED 0x00000100
#define ALPC_MSG_STATE_ACCEPTED 0x00000200
#define ALPC_MSG_STATE_DISCONNECTED 0x00000400
#define ALPC_MSG_STATE_ACCEPT_IN_PROGRESS 0x00002000
#define ALPC_MSG_STATE_REPLY_IN_PROGRESS 0x00004000
#define ALPC_MSG_STATE_IMPERSONATING 0x00008000
#define ALPC_MSG_STATE_IN_CANCELED_QUEUE 0x00080000
#define UlongToPtr(u) ((PVOID)(size_t)(u))
#define CONTAINING_RECORD(a, T, f) ((T *)((char *)(a) - offsetof(T, f)))
#define _SEH2_TRY {
#define _SEH2_EXCEPT(x) } if (0) {
#define _SEH2_END }
#define _SEH2_YIELD(x) x
#define _SEH2_GetExceptionCode() 0

typedef struct _LIST_ENTRY { struct _LIST_ENTRY *Flink, *Blink; } LIST_ENTRY, *PLIST_ENTRY;
static void InitializeListHead(PLIST_ENTRY Head) { Head->Flink = Head->Blink = Head; }
static int IsListEmpty(PLIST_ENTRY Head) { return Head->Flink == Head; }
static void InsertTailList(PLIST_ENTRY Head, PLIST_ENTRY Entry)
{
    Entry->Flink = Head;
    Entry->Blink = Head->Blink;
    Head->Blink->Flink = Entry;
    Head->Blink = Entry;
}
static int RemoveEntryList(PLIST_ENTRY Entry)
{
    Entry->Blink->Flink = Entry->Flink;
    Entry->Flink->Blink = Entry->Blink;
    return Entry->Flink == Entry->Blink;
}

typedef struct { HANDLE UniqueProcess, UniqueThread; } CLIENT_ID, *PCLIENT_ID;
typedef struct
{
    union { struct { CSHORT DataLength; CSHORT TotalLength; } s1; ULONG Length; } u1;
    union { struct { CSHORT Type; CSHORT DataInfoOffset; } s2; ULONG ZeroInit; } u2;
    CLIENT_ID ClientId;
    ULONG MessageId;
    ULONG ClientViewSize;
    ULONG CallbackId;
} PORT_MESSAGE;
typedef struct { PVOID ClientContext, ServerContext, PortContext, CancelPortContext; } KALPC_MESSAGE_ATTRIBUTES;
typedef struct _ALPC_PORT_DOMAIN { int Lock; } ALPC_PORT_DOMAIN, *PALPC_PORT_DOMAIN;
typedef struct _ALPC_PORT
{
    ULONG Flags;
    PALPC_PORT_DOMAIN Domain;
    LIST_ENTRY MainQueue, PendingQueue, CanceledQueue;
    ULONG MainQueueLength, PendingQueueLength, CanceledQueueLength;
    int WaitEvent;
} ALPC_PORT, *PALPC_PORT;
typedef struct _ETHREAD { int AlpcWaitSemaphore; struct _KALPC_MESSAGE *AlpcMessage; } ETHREAD, *PETHREAD;
typedef struct _KALPC_MESSAGE
{
    LIST_ENTRY Entry, CanceledEntry;
    ULONG State;
    NTSTATUS CompletionStatus;
    PALPC_PORT QueuePort, CancelQueuePort;
    PETHREAD WaitingThread, ServerThread;
    struct _KALPC_MESSAGE *ActiveCallback, *CallbackParent;
    PALPC_PORT_DOMAIN Domain;
    KALPC_MESSAGE_ATTRIBUTES Attributes;
    PORT_MESSAGE PortMessage;
} KALPC_MESSAGE, *PKALPC_MESSAGE;
typedef struct { PVOID PortContext, MessageContext; ULONG Sequence, MessageId, CallbackId; } ALPC_CONTEXT_ATTR, *PALPC_CONTEXT_ATTR;
typedef struct { ULONG PortContext, MessageContext, Sequence, MessageId, CallbackId; } ALPC_CONTEXT_ATTR32;
#define AlpcpPortType(Port) ((Port)->Flags & ALPC_PORT_TYPE_MASK)

static ALPC_PORT_DOMAIN Domain;
static ALPC_PORT ServerPort;
static KALPC_MESSAGE Request, Parent, Clone;
static ETHREAD Waiter;
static NTSTATUS WaitResult;
static int RequestFrees, LockDepth;

static PETHREAD PsGetCurrentThread(void) { return &Waiter; }
static KPROCESSOR_MODE KeGetPreviousMode(void) { return KernelMode; }
static void ProbeForRead(const void *Address, size_t Length, ULONG Alignment) {}
static void KeClearEvent(int *Event) {}
static void ObDereferenceObject(PVOID Object) {}
static void AlpcpFreeMessage(PKALPC_MESSAGE Message) { if (Message == &Request) RequestFrees++; }
static void AlpcpSignalWaiter(PETHREAD Thread) {}
static void AlpcpReplaceThreadMessage(PETHREAD Thread, PKALPC_MESSAGE Old, PKALPC_MESSAGE New) {}
static void AlpcpAcquireDomainLock(PALPC_PORT_DOMAIN Domain) { LockDepth++; }
static void AlpcpReleaseDomainLock(PALPC_PORT_DOMAIN Domain) { LockDepth--; }
#define AlpcpAcquirePortLock(Port) AlpcpAcquireDomainLock((Port)->Domain)
#define AlpcpReleasePortLock(Port) AlpcpReleaseDomainLock((Port)->Domain)
static void AlpcpComputeTimeout(PLARGE_INTEGER Timeout, PLARGE_INTEGER Absolute, PLARGE_INTEGER *Effective) { *Effective = Timeout; }
static NTSTATUS KeWaitForSingleObject(PVOID Object, int Reason, KPROCESSOR_MODE Mode, BOOLEAN Alertable, PLARGE_INTEGER Timeout) { return WaitResult; }
static void AlpcpSetThreadMessage(PETHREAD Thread, PKALPC_MESSAGE Message) { Thread->AlpcMessage = Message; }
static PKALPC_MESSAGE AlpcpAllocateMessage(ULONG Length, PALPC_PORT Port)
{
    memset(&Clone, 0, sizeof(Clone));
    InitializeListHead(&Clone.Entry);
    InitializeListHead(&Clone.CanceledEntry);
    return &Clone;
}
static NTSTATUS AlpcpReferencePortByHandle(HANDLE Handle, ACCESS_MASK Access, KPROCESSOR_MODE Mode, PALPC_PORT *Port) { *Port = &ServerPort; return STATUS_SUCCESS; }
static PALPC_PORT AlpcpGetQueuePort(PALPC_PORT Port, PVOID *PortContext) { return NULL; }
static VOID NTAPI AlpcpDetachWaiter(PKALPC_MESSAGE Message);
static VOID NTAPI AlpcpCompleteWithStatus(PKALPC_MESSAGE Message, ULONG StateBits, NTSTATUS Status);
'''

MAIN = r'''
/* The server's request is pending, or its reply has taken it off the queue and is being written with the port lock dropped */
static void Setup(int ReplyInProgress)
{
    memset(&ServerPort, 0, sizeof(ServerPort));
    ServerPort.Flags = ALPC_PORT_TYPE_SERVER;
    ServerPort.Domain = &Domain;
    InitializeListHead(&ServerPort.MainQueue);
    InitializeListHead(&ServerPort.PendingQueue);
    InitializeListHead(&ServerPort.CanceledQueue);
    memset(&Request, 0, sizeof(Request));
    InitializeListHead(&Request.Entry);
    InitializeListHead(&Request.CanceledEntry);
    Request.Domain = &Domain;
    Request.QueuePort = &ServerPort;
    Request.PortMessage.MessageId = 0x40;
    Request.Attributes.ServerContext = (PVOID)0x1111;
    Request.WaitingThread = &Waiter;
    Waiter.AlpcMessage = &Request;
    if (ReplyInProgress)
    {
        Request.State = ALPC_MSG_STATE_REPLY_IN_PROGRESS;
    }
    else
    {
        Request.State = ALPC_MSG_STATE_PENDING;
        InsertTailList(&ServerPort.PendingQueue, &Request.Entry);
        ServerPort.PendingQueueLength = 1;
    }
    RequestFrees = 0;
}

/* What AlpcpReplyToMessage does once it holds the port lock again */
static void ReplierFinishes(void)
{
    Request.State &= ~ALPC_MSG_STATE_REPLY_IN_PROGRESS;
    if (Request.State & ALPC_MSG_STATE_CANCELED)
        AlpcpCompleteWithStatus(&Request, ALPC_MSG_STATE_CANCELED | ALPC_MSG_STATE_DISCONNECTED, STATUS_MESSAGE_LOST);
}

static NTSTATUS ClientGivesUp(void)
{
    WaitResult = STATUS_TIMEOUT;
    return AlpcpWaitForReply(&Request, KernelMode, FALSE, NULL, NULL);
}

static void ParentCompletes(int ReplyInProgress)
{
    Setup(ReplyInProgress);
    memset(&Parent, 0, sizeof(Parent));
    InitializeListHead(&Parent.Entry);
    InitializeListHead(&Parent.CanceledEntry);
    Parent.Domain = &Domain;
    Parent.ActiveCallback = &Request;
    Request.CallbackParent = &Parent;
    AlpcpCompleteWithStatus(&Parent, ALPC_MSG_STATE_CANCELED, STATUS_MESSAGE_LOST);
}

static NTSTATUS Cancel(void)
{
    ALPC_CONTEXT_ATTR Context = { 0 };

    Context.MessageId = 0x40;
    Context.MessageContext = (PVOID)0x2222;
    return NtAlpcCancelMessage(NULL, ALPC_CANCELFLG_NO_CONTEXT_CHECK, &Context);
}

int main(void)
{
    int Checks = 0, Failures = 0, During;
    NTSTATUS Status;

#define CHECK(Ok, What) do { Checks++; if (!(Ok)) { Failures++; printf("FAIL %s\n", What); } } while (0)
    Setup(0);
    Status = ClientGivesUp();
    AlpcpCompleteWithStatus(&Request, ALPC_MSG_STATE_CANCELED | ALPC_MSG_STATE_DISCONNECTED, STATUS_PORT_DISCONNECTED);
    CHECK(Status == STATUS_TIMEOUT && RequestFrees == 1 && IsListEmpty(&ServerPort.CanceledQueue) && LockDepth == 0,
          "the rundown of a pending request its client gave up on did not free it");

    Setup(1);
    Status = ClientGivesUp();
    AlpcpCompleteWithStatus(&Request, ALPC_MSG_STATE_CANCELED | ALPC_MSG_STATE_DISCONNECTED, STATUS_PORT_DISCONNECTED);
    During = RequestFrees;
    ReplierFinishes();
    CHECK(Status == STATUS_TIMEOUT && During == 0 && RequestFrees == 1 && IsListEmpty(&ServerPort.CanceledQueue),
          "the port rundown freed a request whose reply was being written, and the replier freed it again");

    ParentCompletes(0);
    WaitResult = STATUS_SUCCESS;
    Status = AlpcpWaitForReply(&Request, KernelMode, FALSE, NULL, NULL);
    CHECK(Status == STATUS_MESSAGE_LOST && RequestFrees == 1 && !Request.WaitingThread && !Waiter.AlpcMessage && LockDepth == 0,
          "the waiter of a callback canceled with its parent did not free it");

    ParentCompletes(1);
    WaitResult = STATUS_SUCCESS;
    Status = AlpcpWaitForReply(&Request, KernelMode, FALSE, NULL, NULL);
    During = RequestFrees;
    ReplierFinishes();
    CHECK(Status == STATUS_MESSAGE_LOST && During == 0 && RequestFrees == 1,
          "the waiter freed a callback whose reply was being written, and the replier freed it again");

    Setup(0);
    ClientGivesUp();
    Status = Cancel();
    CHECK(Status == STATUS_CONTEXT_MISMATCH && LockDepth == 0,
          "the cancel of a canceled request with another context did not report the mismatch");

    Setup(1);
    ClientGivesUp();
    Status = Cancel();
    CHECK(Status == STATUS_REQUEST_CANCELED && RequestFrees == 0 && LockDepth == 0,
          "the cancel of a request whose reply was being written was answered from the attributes the reply replaces");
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
root = pathlib.Path(options.root) / 'ntos/alpc'
init = (root / 'alpcinit.c').read_text(errors='replace').replace('\r\n', '\n')
send = (root / 'alpcsend.c').read_text(errors='replace').replace('\r\n', '\n')
code = PREFIX
for name in ('AlpcpFindPendingMessage', 'AlpcpFindCanceledMessage', 'AlpcpRemovePending', 'AlpcpWaitForReply',
             'AlpcpDetachWaiter', 'AlpcpCompleteWithStatus'):
    code += function(init, name)
code += function(send, 'NtAlpcCancelMessage') + MAIN
with tempfile.TemporaryDirectory() as temp:
    path, binary = pathlib.Path(temp) / 'test.c', pathlib.Path(temp) / 'test'
    path.write_text(code)
    subprocess.run([options.cc, '-std=gnu11', '-w', '-o', str(binary), str(path)], check=True)
    raise SystemExit(1 if subprocess.run([str(binary)]).returncode else 0)
