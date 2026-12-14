# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     The explicit device access check unlocks the subject context it locked
# COPYRIGHT:   Copyright 2026 LiberNT

import argparse
from pathlib import Path
import re
import subprocess
import tempfile


parser = argparse.ArgumentParser()
parser.add_argument("--root", type=Path, required=True)
parser.add_argument("--cc", required=True)
args = parser.parse_args()
source = (args.root / "drivers/filesystems/fastfat/acchksup.c").read_text()
start = re.search(r"\nNTSTATUS\nFatExplicitDeviceAccessGranted \(\n", source).start() + 1
routine = source[start:source.index("\n}\n", start) + 3]

fixture = r"""
#include <stdint.h>
#include <stdio.h>

#define IN
typedef void VOID, *PVOID, *PACCESS_TOKEN;
typedef unsigned char BOOLEAN, KPROCESSOR_MODE;
typedef uint32_t ULONG, ACCESS_MASK;
typedef int32_t NTSTATUS;
typedef struct { int Dummy; } IRP_CONTEXT, *PIRP_CONTEXT;
typedef struct { PVOID SecurityDescriptor; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef struct { PACCESS_TOKEN ClientToken; int ImpersonationLevel; PACCESS_TOKEN PrimaryToken; PVOID ProcessAuditId; } SECURITY_SUBJECT_CONTEXT;
typedef struct { ACCESS_MASK PreviouslyGrantedAccess; ACCESS_MASK OriginalDesiredAccess; SECURITY_SUBJECT_CONTEXT SubjectSecurityContext; } ACCESS_STATE, *PACCESS_STATE;
typedef struct { int Dummy; } GENERIC_MAPPING;
#define TRUE 1
#define FALSE 0
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define STATUS_SUCCESS ((NTSTATUS)0)
#define STATUS_ACCESS_DENIED ((NTSTATUS)0xC0000022)
#define STATUS_INSUFFICIENT_RESOURCES ((NTSTATUS)0xC000009A)
#define SPECIFIC_RIGHTS_ALL 0xFFFF
#define FILE_TRAVERSE 0x20
#define ARGUMENT_PRESENT(p) ((p) != NULL)
#define PAGED_CODE() ((void)0)
#define UNREFERENCED_PARAMETER(p) ((void)(p))

static int Checks, Failures;
static const char *Case;
#define CHECK(x) do { Checks++; if (!(x)) { \
    Failures++; fprintf(stderr, "%s: line %d: %s\n", Case, __LINE__, #x); \
} } while (0)

static int Locks, Releases, Dereferences;
static NTSTATUS RestrictStatus;
static int RestrictedToken;
static GENERIC_MAPPING Mapping;
static BOOLEAN FatCheckManageVolumeAccess(PIRP_CONTEXT IrpContext, PACCESS_STATE AccessState, KPROCESSOR_MODE Mode)
{
    (void)IrpContext; (void)AccessState; (void)Mode;
    return FALSE;
}
static VOID SeLockSubjectContext(SECURITY_SUBJECT_CONTEXT *Context) { (void)Context; Locks++; }
static VOID SeUnlockSubjectContext(SECURITY_SUBJECT_CONTEXT *Context) { (void)Context; Locks--; }
static VOID SeReleaseSubjectContext(SECURITY_SUBJECT_CONTEXT *Context) { (void)Context; Releases++; }
static NTSTATUS FatCreateRestrictEveryoneToken(PACCESS_TOKEN Token, PACCESS_TOKEN *Restricted)
{
    (void)Token;
    if (!NT_SUCCESS(RestrictStatus))
        return RestrictStatus;
    *Restricted = &RestrictedToken;
    return STATUS_SUCCESS;
}
static GENERIC_MAPPING *IoGetFileObjectGenericMapping(VOID) { return &Mapping; }
static BOOLEAN SeAccessCheck(PVOID Descriptor, SECURITY_SUBJECT_CONTEXT *Context, BOOLEAN Locked, ACCESS_MASK Desired, ACCESS_MASK Previous,
                             PVOID Privileges, GENERIC_MAPPING *GenericMapping, KPROCESSOR_MODE Mode, ACCESS_MASK *Granted, NTSTATUS *Status)
{
    (void)Descriptor; (void)Context; (void)Locked; (void)Desired; (void)Previous; (void)Privileges; (void)GenericMapping; (void)Mode;
    *Granted = 0;
    *Status = STATUS_ACCESS_DENIED;
    return FALSE;
}
static VOID ObDereferenceObject(PVOID Object) { (void)Object; Dereferences++; }
""" + routine + r"""
int main(void)
{
    IRP_CONTEXT IrpContext;
    DEVICE_OBJECT Device = { NULL };
    static int Primary;
    ACCESS_STATE State = { 0, 1, { NULL, 0, &Primary, NULL } };

    Case = "restricted token cannot be made";
    RestrictStatus = STATUS_INSUFFICIENT_RESOURCES;
    CHECK(FatExplicitDeviceAccessGranted(&IrpContext, &Device, &State, 1) == STATUS_INSUFFICIENT_RESOURCES);
    CHECK(Locks == 0);
    CHECK(Releases == 0);

    Case = "access checked with the restricted token";
    RestrictStatus = STATUS_SUCCESS;
    CHECK(FatExplicitDeviceAccessGranted(&IrpContext, &Device, &State, 1) == STATUS_ACCESS_DENIED);
    CHECK(Dereferences == 1 && State.SubjectSecurityContext.PrimaryToken == &Primary);

    printf("fastfat explicit access: %d checks, %d failures\n", Checks, Failures);
    return Failures ? 1 : 0;
}
"""

with tempfile.TemporaryDirectory() as directory:
    path = Path(directory) / "test.c"
    program = Path(directory) / "test"
    path.write_text(fixture)
    subprocess.run([args.cc, "-std=c11", "-Wall", "-Wno-unused-function", "-o", str(program), str(path)], check=True)
    raise SystemExit(subprocess.run([str(program)]).returncode)
