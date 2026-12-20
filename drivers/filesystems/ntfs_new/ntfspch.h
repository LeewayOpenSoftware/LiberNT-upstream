/*
 * PROJECT:     LiberNT NTFS File System Driver
 * LICENSE:     MIT (https://spdx.org/licenses/MIT)
 * PURPOSE:     Common header of the NTFS driver
 * COPYRIGHT:   Copyright 2024 Justin Miller <justin.miller@reactos.org>
 *              Copyright 2024 Carl J. Bialorucki <carl.bialorucki@reactos.org>
 *              Copyright 2026 LiberNT
 */

#ifndef _NTFSPROCS_
#define _NTFSPROCS_

#include <ntifs.h>
#include <ndk/exfuncs.h>
#include <ntddscsi.h>
#include <scsi.h>
#include <ntddcdrm.h>
#include <ntdddisk.h>
#include <ntddstor.h>
#include <ntintsafe.h>
#include <pseh/pseh2.h>
#include <ntstrsafe.h>
#include <debug.h>

#include <ntfslib_new.h>
#include <ntfs_km.h>
#include "include/dispatch.h"
#include "include/ctxblks.h"
#include "include/dismount.h"

#ifndef TAG_NTFS
#define TAG_NTFS 'NTFS'
#endif

extern PDEVICE_OBJECT NtfsDiskFileSystemDeviceObject;
extern PDRIVER_OBJECT NtfsDriverObject;
extern FAST_IO_DISPATCH FastIoDispatch;
extern BOOLEAN gShowVersionInfo;

FORCEINLINE
PVOID
GetUserBuffer(_In_ PIRP Irp)
{
    if (!Irp->MdlAddress)
        return Irp->UserBuffer;
    return MmGetSystemAddressForMdlSafe(Irp->MdlAddress,
                                        (Irp->Flags & IRP_PAGING_IO) ? HighPagePriority : NormalPagePriority);
}

FORCEINLINE
PVOID
GetBuffer(_In_ PIRP Irp)
{
    return Irp->AssociatedIrp.SystemBuffer ? Irp->AssociatedIrp.SystemBuffer : GetUserBuffer(Irp);
}

VOID
NtfsReadFileSystemSettings(VOID);

#endif
