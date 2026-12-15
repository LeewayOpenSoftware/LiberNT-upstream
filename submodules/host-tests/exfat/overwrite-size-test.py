# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     An overwrite open on exFAT does not undo a write that another handle made right after the truncate
# COPYRIGHT:   Copyright 2026 LiberNT
#
# ExFatCreate (create.c) and ExFatUpdateFcbFromInfo (misc.c) come from the driver. The file is open and cached
# through another handle that shares writes, and a cached write through that handle waits for the FCB's
# MainResource. It gets the resource as soon as the create releases it after truncating the file, and extends
# the file the way ExFatWrite does (rw.c, under MainResource exclusive, then CcSetFileSizes). The write runs
# either at once, or only once a later CcSetFileSizes of the create has read the sizes it applies. When both
# are done, the FCB and the cache map must show the size that write produced.
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

FIXTURE = r'''
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define TRUE 1
#define FALSE 0
#define FORCEINLINE static inline
#define VOID void
#define NT_ASSERT(x) ((void)0)
#define BooleanFlagOn(f, b) (((f) & (b)) != 0)
#define NT_SUCCESS(s) ((NTSTATUS)(s) >= 0)
#define RtlZeroMemory(p, n) memset((p), 0, (n))
#define RtlMoveMemory memmove
#define ExFreePoolWithTag(p, t) free(p)
#define STATUS_SUCCESS 0
#define STATUS_ACCESS_DENIED ((NTSTATUS)0xC0000022)
#define STATUS_DELETE_PENDING ((NTSTATUS)0xC0000056)
#define STATUS_FILE_IS_A_DIRECTORY ((NTSTATUS)0xC00000BA)
#define STATUS_INSUFFICIENT_RESOURCES ((NTSTATUS)0xC000009A)
#define STATUS_INVALID_PARAMETER ((NTSTATUS)0xC000000D)
#define STATUS_MEDIA_WRITE_PROTECTED ((NTSTATUS)0xC00000A2)
#define STATUS_NOT_A_DIRECTORY ((NTSTATUS)0xC0000103)
#define STATUS_OBJECT_NAME_COLLISION ((NTSTATUS)0xC0000035)
#define STATUS_OBJECT_NAME_NOT_FOUND ((NTSTATUS)0xC0000034)
#define STATUS_OBJECT_PATH_NOT_FOUND ((NTSTATUS)0xC000003A)
#define STATUS_USER_MAPPED_FILE ((NTSTATUS)0xC0000243)
#define STATUS_VOLUME_DISMOUNTED ((NTSTATUS)0xC000026E)
#define FILE_SUPERSEDE 0
#define FILE_OPEN 1
#define FILE_CREATE 2
#define FILE_OPEN_IF 3
#define FILE_OVERWRITE 4
#define FILE_OVERWRITE_IF 5
#define FILE_SUPERSEDED 0
#define FILE_OPENED 1
#define FILE_CREATED 2
#define FILE_OVERWRITTEN 3
#define FILE_EXISTS 4
#define FILE_DOES_NOT_EXIST 5
#define FILE_DIRECTORY_FILE 0x1
#define FILE_NON_DIRECTORY_FILE 0x40
#define FILE_NO_INTERMEDIATE_BUFFERING 0x8
#define FILE_DELETE_ON_CLOSE 0x1000
#define SL_OPEN_TARGET_DIRECTORY 0x4
#define FO_CACHE_SUPPORTED 0x4
#define FO_NO_INTERMEDIATE_BUFFERING 0x8
#define FILE_ATTRIBUTE_READONLY 0x1
#define FILE_ACTION_ADDED 1
#define FILE_ACTION_MODIFIED 3
#define FILE_NOTIFY_CHANGE_ATTRIBUTES 0x4
#define FILE_NOTIFY_CHANGE_SIZE 0x8
#define FILE_NOTIFY_CHANGE_LAST_WRITE 0x10
#define TAG_EXFAT_PATH 0
#define AM_DIR 0x10
#define AM_ARC 0x20
#define FA_READ 0x01
#define FA_WRITE 0x02
#define FA_OPEN_EXISTING 0x00
#define FA_CREATE_NEW 0x04
#define FA_CREATE_ALWAYS 0x08
#define FA_OPEN_ALWAYS 0x10
#define FR_OK 0
#define FR_NO_PATH 5
typedef int32_t NTSTATUS, LONG;
typedef uint32_t ULONG, ACCESS_MASK;
typedef uint64_t ULONGLONG;
typedef uint16_t USHORT, WCHAR, *PWCHAR, WORD;
typedef uint8_t BOOLEAN, BYTE, UCHAR;
typedef char TCHAR;
typedef int FRESULT;
typedef void *PVOID;
typedef union { int64_t QuadPart; } LARGE_INTEGER;
typedef struct { USHORT Length, MaximumLength; WCHAR *Buffer; } UNICODE_STRING, *PUNICODE_STRING;
typedef struct { NTSTATUS Status; ULONG Information; } IO_STATUS_BLOCK;
typedef struct { LARGE_INTEGER AllocationSize, FileSize, ValidDataLength; } CC_FILE_SIZES, *PCC_FILE_SIZES;
typedef struct { ULONG fsize; WORD fdate, ftime, crdate, crtime; BYTE fattrib; } FILINFO;
typedef struct { ULONG Size; } FIL;
typedef struct { int Unused; } DIR;
typedef struct { PVOID Owner; int Count; } ERESOURCE;
typedef struct { int Unused; } SHARE_ACCESS;
typedef struct { PVOID DataSectionObject, SharedCacheMap, ImageSectionObject; } SECTION_OBJECT_POINTERS;
typedef struct _FILE_OBJECT { UNICODE_STRING FileName; ULONG Flags; } FILE_OBJECT, *PFILE_OBJECT;
typedef struct { PVOID DeviceExtension; } DEVICE_OBJECT, *PDEVICE_OBJECT;
typedef struct { IO_STATUS_BLOCK IoStatus; } IRP, *PIRP;
typedef struct { ACCESS_MASK DesiredAccess; } IO_SECURITY_CONTEXT;
typedef struct {
    PFILE_OBJECT FileObject;
    UCHAR Flags;
    struct { struct { IO_SECURITY_CONTEXT *SecurityContext; ULONG Options; USHORT ShareAccess; } Create; } Parameters;
} IO_STACK_LOCATION, *PIO_STACK_LOCATION;
typedef struct _EXFAT_VCB {
    BOOLEAN Mounted, Locked, ReadOnly;
    PFILE_OBJECT LockOwner;
    ERESOURCE Resource;
    ULONG OpenHandleCount, NamespaceGeneration, BytesPerCluster;
} EXFAT_VCB, *PEXFAT_VCB;
typedef struct _EXFAT_FCB {
    struct { LARGE_INTEGER AllocationSize, FileSize, ValidDataLength; } Header;
    PEXFAT_VCB Vcb;
    BOOLEAN IsDirectory, DeletePending, FatFileOpen, FatFileWritable;
    ULONG FileAttributes, OpenHandleCount;
    LARGE_INTEGER CreationTime, LastWriteTime, LastAccessTime, ChangeTime;
    ERESOURCE MainResource, PagingIoResource;
    SECTION_OBJECT_POINTERS SectionObjectPointers;
    SHARE_ACCESS ShareAccess;
    FIL FatFile;
} EXFAT_FCB, *PEXFAT_FCB;
typedef struct _EXFAT_CCB { ACCESS_MASK DesiredAccess; DIR Directory; BOOLEAN HandleOpen, DeleteOnClose; } EXFAT_CCB, *PEXFAT_CCB;
static struct { PDEVICE_OBJECT DeviceObject; int CcbLookaside; } GlobalData, *ExFatGlobalData = &GlobalData;

static EXFAT_FCB TheFcb;
static int WriteWaiting, WriteRan, MainReleases, Schedule, WriteDeferred, InWrite;
static int64_t CacheFileSize;
static void WriteBody(void);
static ULONG FileOnDisk;

/* Resources: owner and recursion count, enough to see who holds what */
static int Self;
static BOOLEAN ExAcquireResourceExclusiveLite(ERESOURCE *Resource, BOOLEAN Wait) { Resource->Owner = &Self; Resource->Count++; return TRUE; }
static void Write(void);
static void ExReleaseResourceLite(ERESOURCE *Resource)
{
    if (--Resource->Count == 0)
        Resource->Owner = NULL;
    /* A write that waits for MainResource gets it as soon as it is free */
    if (Resource == &TheFcb.MainResource && Resource->Count == 0 && WriteWaiting)
    {
        WriteWaiting = 0;
        if (Schedule == 0)
            Write();
        else
        {
            ExAcquireResourceExclusiveLite(&TheFcb.MainResource, TRUE);
            WriteDeferred = 1;
        }
    }
}
static PIO_STACK_LOCATION TheStack;
static PIO_STACK_LOCATION IoGetCurrentIrpStackLocation(PIRP Irp) { return TheStack; }
static PVOID ExAllocateFromNPagedLookasideList(int *List) { return calloc(1, sizeof(EXFAT_CCB)); }
static void ExFreeToNPagedLookasideList(int *List, PVOID Entry) { free(Entry); }
static NTSTATUS ExFatBuildFullPath(PFILE_OBJECT FileObject, PUNICODE_STRING Path, WCHAR *Buffer, ULONG Size, ULONGLONG *Hash)
{
    *Path = FileObject->FileName;
    *Hash = 1;
    return STATUS_SUCCESS;
}
static NTSTATUS ExFatOpenVolume(PEXFAT_VCB Vcb, PFILE_OBJECT FileObject, PIO_STACK_LOCATION Stack, ACCESS_MASK Access) { return STATUS_INVALID_PARAMETER; }
static BOOLEAN ExFatIsRootPath(PUNICODE_STRING Path) { return FALSE; }
static BOOLEAN ExFatIsWriteAccess(ACCESS_MASK Access) { return (Access & 0x6) != 0; }
static BOOLEAN ExFatIsDataWriteAccess(ACCESS_MASK Access) { return (Access & 0x6) != 0; }
static void ExFatSplitPath(PUNICODE_STRING Path, PUNICODE_STRING Parent, PUNICODE_STRING Leaf) { *Parent = *Path; Parent->Length = 0; *Leaf = *Path; }
static PEXFAT_FCB ExFatFindFcb(PEXFAT_VCB Vcb, PUNICODE_STRING Path, ULONGLONG Hash) { return &TheFcb; }
static void ExFatDereferenceFcb(PEXFAT_FCB Fcb) { }
static PEXFAT_FCB ExFatCreateFcb(PEXFAT_VCB Vcb, PUNICODE_STRING Path, FILINFO *Info, BOOLEAN IsVolume) { return NULL; }
static NTSTATUS ExFatProbePath(PEXFAT_VCB Vcb, PUNICODE_STRING Path, ULONGLONG Hash, PVOID Unused, FILINFO *Info, FRESULT *Result) { *Result = FR_NO_PATH; return STATUS_SUCCESS; }
static ULONGLONG ExFatHashPath(PUNICODE_STRING Path) { return 1; }
static NTSTATUS ExFatSetShareAccess(PEXFAT_FCB Fcb, PEXFAT_CCB Ccb, PFILE_OBJECT FileObject, ACCESS_MASK Access, USHORT Share) { return STATUS_SUCCESS; }
static void IoRemoveShareAccess(PFILE_OBJECT FileObject, SHARE_ACCESS *Share) { }
static NTSTATUS ExFatEnsureFatPath(PEXFAT_VCB Vcb, PUNICODE_STRING Path, TCHAR **FatPath) { return STATUS_SUCCESS; }
static void ExFatAcquireFatFs(PEXFAT_VCB Vcb) { }
static void ExFatReleaseFatFs(PEXFAT_VCB Vcb) { }
static FRESULT ExFatCloseFcbFile(PEXFAT_FCB Fcb) { return FR_OK; }
static FRESULT f_open(FIL *File, const TCHAR *Path, BYTE Mode) { FileOnDisk = 0; File->Size = 0; return FR_OK; }
static FRESULT f_close(FIL *File) { return FR_OK; }
static FRESULT f_mkdir(const TCHAR *Path) { return FR_OK; }
static FRESULT f_opendir(DIR *Dir, const TCHAR *Path) { return FR_OK; }
static FRESULT f_closedir(DIR *Dir) { return FR_OK; }
static NTSTATUS ExFatMapResult(FRESULT Result) { return STATUS_INVALID_PARAMETER; }
static BOOLEAN MmCanFileBeTruncated(SECTION_OBJECT_POINTERS *Section, LARGE_INTEGER *Size) { return TRUE; }
static void CcFlushCache(SECTION_OBJECT_POINTERS *Section, PVOID Offset, ULONG Length, IO_STATUS_BLOCK *Io) { Io->Status = STATUS_SUCCESS; }
static BOOLEAN CcPurgeCacheSection(SECTION_OBJECT_POINTERS *Section, PVOID Offset, ULONG Length, BOOLEAN Uninitialize) { return TRUE; }
static void CcSetFileSizes(PFILE_OBJECT FileObject, PCC_FILE_SIZES Sizes)
{
    CC_FILE_SIZES Applied = *Sizes;

    /* A deferred write runs while this call is under way */
    if (!InWrite && WriteDeferred)
    {
        WriteDeferred = 0;
        WriteBody();
    }
    CacheFileSize = Applied.FileSize.QuadPart;
}
static void ExFatDirIndexUpdateFromFcb(PEXFAT_FCB Fcb) { }
static void ExFatDirIndexInsert(PEXFAT_VCB Vcb, PUNICODE_STRING Parent, PUNICODE_STRING Leaf, FILINFO *Info, PEXFAT_FCB Fcb) { }
static void ExFatAttachFileObject(PEXFAT_FCB Fcb, PEXFAT_CCB Ccb, PFILE_OBJECT FileObject) { }
static ULONG ExFatNameChangeFilter(BOOLEAN IsDirectory) { return 0; }
static void ExFatReportChange(PEXFAT_VCB Vcb, PUNICODE_STRING Path, ULONG Filter, ULONG Action) { }
static void ExFatFreeUnicodeString(PUNICODE_STRING String) { }
static void ExFatStampNewInfo(FILINFO *Info, BYTE Attributes) { Info->fattrib = Attributes; Info->fsize = 0; }
static ULONG ExFatFatAttributesToNt(BYTE Attributes) { return Attributes; }
static LARGE_INTEGER ExFatFatTimeToSystemTime(WORD Date, WORD Time) { LARGE_INTEGER T = { 0 }; return T; }
static ULONGLONG ExFatRoundUp(ULONGLONG Value, ULONG Alignment) { return (Value + Alignment - 1) / Alignment * Alignment; }

/* ExFatWrite's cached path extends the file under MainResource exclusive (rw.c) */
static void Write(void)
{
    ExAcquireResourceExclusiveLite(&TheFcb.MainResource, TRUE);
    WriteBody();
}

static void WriteBody(void)
{
    InWrite = 1;
    FileOnDisk = 3000;
    TheFcb.FatFile.Size = FileOnDisk;
    TheFcb.Header.FileSize.QuadPart = FileOnDisk;
    TheFcb.Header.AllocationSize.QuadPart = ExFatRoundUp(FileOnDisk, TheFcb.Vcb->BytesPerCluster);
    TheFcb.Header.ValidDataLength.QuadPart = FileOnDisk;
    CcSetFileSizes(NULL, (PCC_FILE_SIZES)&TheFcb.Header.AllocationSize);
    InWrite = 0;
    ExReleaseResourceLite(&TheFcb.MainResource);
    WriteRan = 1;
}
'''

HARNESS = r'''
static int Run(ULONG Disposition, int WithWrite, int When, LONG *FileSize, LONG *Allocation, LONG *Valid, LONG *Cache)
{
    static WCHAR Name[] = { '\\', 'a', '.', 't', 'x', 't' };
    static EXFAT_VCB Vcb;
    static DEVICE_OBJECT Device, Global;
    FILE_OBJECT FileObject;
    IO_SECURITY_CONTEXT Security = { 0x6 };
    IO_STACK_LOCATION Stack;
    IRP Irp;
    NTSTATUS Status;

    memset(&Vcb, 0, sizeof(Vcb));
    Vcb.Mounted = TRUE;
    Vcb.BytesPerCluster = 4096;
    Device.DeviceExtension = &Vcb;
    GlobalData.DeviceObject = &Global;
    memset(&TheFcb, 0, sizeof(TheFcb));
    TheFcb.Vcb = &Vcb;
    TheFcb.FatFileOpen = TRUE;
    TheFcb.OpenHandleCount = 1;
    TheFcb.Header.FileSize.QuadPart = 10000;
    TheFcb.Header.AllocationSize.QuadPart = 12288;
    TheFcb.Header.ValidDataLength.QuadPart = 10000;
    TheFcb.SectionObjectPointers.SharedCacheMap = &TheFcb;
    CacheFileSize = 10000;
    memset(&FileObject, 0, sizeof(FileObject));
    FileObject.FileName.Buffer = Name;
    FileObject.FileName.Length = FileObject.FileName.MaximumLength = sizeof(Name);
    memset(&Stack, 0, sizeof(Stack));
    Stack.FileObject = &FileObject;
    Stack.Parameters.Create.SecurityContext = &Security;
    Stack.Parameters.Create.Options = (Disposition << 24) | FILE_NON_DIRECTORY_FILE;
    Stack.Parameters.Create.ShareAccess = 7;
    TheStack = &Stack;
    WriteWaiting = WithWrite;
    WriteRan = 0;
    Schedule = When;
    WriteDeferred = 0;

    Status = ExFatCreate(&Device, &Irp);
    if (WriteDeferred)
    {
        WriteDeferred = 0;
        WriteBody();
    }
    *FileSize = (LONG)TheFcb.Header.FileSize.QuadPart;
    *Allocation = (LONG)TheFcb.Header.AllocationSize.QuadPart;
    *Valid = (LONG)TheFcb.Header.ValidDataLength.QuadPart;
    *Cache = (LONG)CacheFileSize;
    return Status == STATUS_SUCCESS && (!WithWrite || WriteRan);
}

int main(void)
{
    static const struct { ULONG Disposition; const char *Name; } Opens[] = {
        { FILE_OVERWRITE, "an overwrite" }, { FILE_SUPERSEDE, "a supersede" } };
    static const char *Whens[] = { "at once", "after the create's cache size update read the sizes" };
    LONG Size, Allocation, Valid, Cache;
    int Checks = 0, Failures = 0, Ok, Open, When;
    char What[200];

#define CHECK(c, w) do { Checks++; if (!(c)) Failures++; printf("%s %s (FCB %d/%d/%d, cache %d)\n", (c) ? "ok  " : "FAIL", w, Size, Allocation, Valid, Cache); } while (0)
    for (Open = 0; Open < 2; Open++)
    {
        for (When = 0; When < 2; When++)
        {
            Ok = Run(Opens[Open].Disposition, 1, When, &Size, &Allocation, &Valid, &Cache);
            snprintf(What, sizeof(What), "%s keeps in the FCB the size of a write that runs %s", Opens[Open].Name, Whens[When]);
            CHECK(Ok && Size == 3000 && Allocation == 4096 && Valid == 3000, What);
            snprintf(What, sizeof(What), "%s keeps in the cache map the size of a write that runs %s", Opens[Open].Name, Whens[When]);
            CHECK(Ok && Cache == 3000, What);
        }
    }
    Ok = Run(FILE_OVERWRITE, 0, 0, &Size, &Allocation, &Valid, &Cache);
    CHECK(Ok && Size == 0 && Allocation == 0 && Valid == 0 && Cache == 0, "an overwrite alone leaves an empty file");
    printf("checks: %d failures: %d\n", Checks, Failures);
    return Failures != 0;
}
'''


def function(source, returns, name):
    match = re.search(r'(?ms)^' + returns + r'\n' + name + r'\(.*?^\}\n', source)
    if not match:
        raise SystemExit('missing ' + name)
    return match.group(0)


parser = argparse.ArgumentParser()
parser.add_argument('--root', type=Path, required=True)
parser.add_argument('--cc', required=True)
options = parser.parse_args()
exfat = options.root / 'drivers/filesystems/exfat'
create = (exfat / 'create.c').read_text(errors='replace')
misc = (exfat / 'misc.c').read_text(errors='replace')
stack_chars = re.search(r'(?m)^#define EXFAT_STACK_PATH_CHARACTERS .*$', create).group(0)
code = '\n'.join([FIXTURE, stack_chars,
                  function(create, 'FORCEINLINE BOOLEAN', 'ExFatDispositionOverwrites'),
                  function(create, 'FORCEINLINE BOOLEAN', 'ExFatDispositionCreatesFile'),
                  function(misc, 'VOID', 'ExFatUpdateFcbFromInfo'),
                  function(create, 'NTSTATUS', 'ExFatCreate'),
                  HARNESS])
with tempfile.TemporaryDirectory() as temp:
    path, binary = Path(temp) / 'test.c', Path(temp) / 'test'
    path.write_text(code)
    subprocess.run([options.cc, '-std=gnu11', '-w', '-Werror=implicit-function-declaration',
                    '-o', str(binary), str(path)], check=True)
    raise SystemExit(subprocess.run([str(binary)]).returncode)
