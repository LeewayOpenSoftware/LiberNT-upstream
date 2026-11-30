# Disk image support roadmap

What is still open for ISO, VHD and VHDX images after the virtdisk, vhdmp and shell work.
Every item closes only with a test in `modules/rostests/apitests/virtdisk` (or the component's own test) that
passes on LiberNT and matches Windows 11 check by check, run on the full Windows 11 desktop rig. Windows PE
is not a valid reference for virtdisk: its handle semantics differ from the desktop.

Done so far: ISO, VHD and VHDX create, open, parent chains, attach and detach, all information queries,
dependency information, VHDX log replay, shell Mount and Eject. Suites: IsoMount, ShellMount, ShellVhdMount,
VhdMount, VhdForeign, VhdLog (1152 checks, all matching Windows 11).

Last full LiberNT arm64 run against the Windows 11 tables: UdfMount 5287/0, VirtDiskApi 784/0, VirtDiskHost
128/0 (4 skipped, no EFS), VdiskDiskpart 96/0, DiskImageWmi 266/0, IsoScsi 1899/0, IsoMount 284/0, ShellMount
24/0, ShellVhdMount 58/0, VhdMount 688/0, VhdLog 24/0, VhdScsi 1243/0, VirtDiskLetters 256/0; ShellImageEvents
271/11, every failure one of the open items of section 5 (burn verb, delivery from session 0, removal latency).

## 1. UDF file system (`drivers/filesystems/udfs`)

Windows 10 and 11 install images and most DVD images carry only a UDF file system behind an ISO 9660 stub.
`udfs.sys` is a read-only clean-room driver written from ECMA-167 3rd edition and OSTA UDF 2.60; `fs_rec`
loads it through `Services\Udfs` and it registers `\UdfsCdRom` and `\UdfsDisk`.

- [x] Volume recognition: volume recognition sequence (BEA01, NSR02, NSR03, TEA01), anchor at sector 256,
      N - 1 and N - 257, main and reserve volume descriptor sequences, pointers between sequences.
- [x] Partition maps: type 1 and the type 2 metadata partition of UDF 2.50 and 2.60 (main file, mirror on
      failure).
- [x] File set descriptor, root ICB, file entries and extended file entries, short, long, extended and
      embedded allocation descriptors, allocation extent descriptor chains (bounded).
- [x] Directories: file identifier descriptors, OSTA CS0 names (8 and 16 bit), hidden, deleted and parent
      entries, case-insensitive lookup, `.` and `..` outside the root as Windows 11 lists them.
- [x] Reads: cached, non-cached and paging; unrecorded extents read as zero; embedded data; the volume.
- [x] As Windows 11 reports them: label from the file set descriptor, serial number from the four byte-wise
      sums of the file set descriptor, file IDs (partition reference and ICB block), read-only attributes,
      times (FE creation time is the modification time), the UDF name translation for short names (CRC-16 of
      the UTF-16BE name in base 41), volume flags (named streams from UDF 2.00), write attempts denied.
- [ ] Strategy 4096 ICB hierarchies, virtual (VAT) and sparable partitions of write-once and rewritable media.
- [ ] Named streams (UDF 2.00 stream directories), which the volume flags announce.
- [x] Names a Windows path cannot hold go through the UDF translation Windows 11 applies: control and
      reserved characters become one `_` per run and `#` plus the CRC in hex is added before an extension of
      up to five characters; short names are made from the identifier on disc.
- [x] Test `UdfMount`: UDF 1.02 with an ISO 9660 bridge, UDF 2.01, UDF 2.50 with a metadata partition,
      Unicode, long, hidden, deleted, sparse, fragmented, embedded and empty files, short-name cases, and
      hostile images (bad descriptor checksum, extent out of range, FID length overflow, AED loop, no anchor,
      directory loop), measured on Windows 11 `udfs.sys`: 1717 pinned values, `UdfMountData.h` generated from
      the Windows run.
- [x] Windows 11 hangs ejecting the directory-loop image (the test runs it last) and hangs right after mounting
      the allocation-extent-loop image, so that image runs on LiberNT only (`LNT_UDF_UNMEASURED`), where the
      bounded chain fails the root and the test checks that nothing hangs.
- [x] Fixed on the way: device reads issued from paging I/O completed through an APC that a faulting thread
      cannot take; the driver now completes its own read IRPs (found live in the kernel debugger).

## 2. Virtual DVD drive and virtual disk command coverage (`scsi.c`)

The SCSI targets, the pass-through and the storage properties live in `scsi.c`; every answer was measured on
the full Windows 11 desktop through `IOCTL_SCSI_PASS_THROUGH_DIRECT` and is pinned byte by byte.

- [x] Measure the Windows 11 virtual DVD-ROM and virtual disk: INQUIRY and VPD pages, GET CONFIGURATION, READ
      DISC and TRACK INFORMATION, READ TOC formats 0 to 5, MODE SENSE pages and page controls, GET EVENT STATUS
      NOTIFICATION, READ DVD STRUCTURE, READ CAPACITY 10/16, GET LBA STATUS, UNMAP, WRITE SAME, unsupported
      commands, eject and load.
- [x] Implement the same responses, the stored sense of each target (the DVD keeps it across successful
      commands until REQUEST SENSE or TEST UNIT READY; the disk drops it on any success) and the media states.
- [x] Pass-through as Windows 11 validates it: structure revision, CDB length, time-out range (1 s to 30 h),
      sense and data ranges, any direction other than out reads, returned byte counts, `_EX` refused.
- [x] `\Device\ScsiPortN`, `\\.\ScsiN:`, `IOCTL_SCSI_GET_INQUIRY_DATA`, `IOCTL_SCSI_GET_CAPABILITIES` and
      adapter pass-through (claimed LUN refused, missing LUN `ERROR_NO_SUCH_DEVICE`) on the virtual adapter;
      the same adapter IOCTLs for storport adapters (`adapter.c`).
- [x] The `cdrom.sys` and `disk.sys` IOCTLs built on them: configuration, media types, TOC, DVD structure, DVD
      session, geometry, check verify, hotplug, read capacity (no padding leak), write cache (page control
      encoded as the 2-bit field it is).
- [x] Tests `IsoScsi` and `VhdScsi`: 3142 checks, the table in `IsoScsiData.h` generated from the Windows 11
      run of the same binary.
- [ ] The attach and detach race of `IsoScsi` timed out twice in ten boots on LiberNT (an attach waits 30 s for
      the CD-ROM interface of a LUN whose previous device was just removed). The same timeout became
      systematic after a failed mount of the non-PnP ISO disk (fixed: NTFS answered `STATUS_INVALID_PARAMETER`
      and the ReactOS CDFS-on-disk addition, now removed, `STATUS_INVALID_DEVICE_REQUEST`); not seen in the
      four boots since. The catcher stays armed until the cause is proven.

## 3. Mount front ends

- [x] `diskpart` (`vdisk.c`): `select vdisk file=`, `attach vdisk [readonly]`, `detach vdisk`, `detail vdisk`,
      `create vdisk file= maximum= [type=fixed|expandable] [parent=] [source=]`, `noerr`; failures end the
      script with `E_INVALIDARG` as on Windows 11; ISO files are refused as Windows 11 refuses them.
- [x] Test `VdiskDiskpart` runs scripts with `diskpart /s` and checks exit codes, effects and the
      `detail vdisk` lines.
- [x] Storage WMI: `MSFT_DiskImage` in `root\Microsoft\Windows\Storage` (`wbemprox/diskimage.c`): the
      properties, keys `ImagePath` and `StorageType`, `Mount(Access, NoDriveLetter)` and `Dismount` with
      `ReturnValue` and the `DiskImage` object; test `DiskImageWmi`. LiberNT has no PowerShell host, so the
      cmdlets themselves stay out.
- [x] `MSFT_DiskImage` failures, measured: they come back as the `ExecMethod` result, not as a `ReturnValue`:
      missing image `WBEM_E_NOT_FOUND`, an `Access` other than 2 or 3 `WBEM_E_INVALID_PARAMETER`, a read-write
      ISO `WBEM_E_ACCESS_DENIED`, a wrong `StorageType` or a read-write mount of a VHDX attached read-only
      `WBEM_E_FAILED`, all without an out object. A second Mount of an attached image succeeds and takes a
      second attach (`AttachVirtualDisk` on another handle counts attaches, one detach each; the same handle
      gives 32); Dismount of an image that is not attached returns `S_OK` without an out object. `GetObject`
      of a missing image or a wrong type succeeds with every property NULL but the keys. LiberNT's WMI
      records also took no `uint16` or boolean method parameter (Wine's type check), fixed in `class.c`.
- [x] `diskpart` virtual disk messages are string resources (`vdiskres.h`, `lang/vdisk-en-US.rc`); other
      languages fall back to English until they are translated.
- [ ] Burn disc image: Windows 11 registers `Windows.IsoFile\shell\burn` (measured, `ShellImageEvents`, the
      one check of that suite LiberNT fails). LiberNT has no IMAPI2 and no `isoburn.exe` to burn with, and
      neither rig has an optical recorder; registering the verb without them would offer a command that cannot
      run.

## 4. API gaps

Measured on the full Windows 11 desktop by the `VirtDiskApi`, `VirtDiskLetters` and `VirtDiskHost` tests
(`VirtDiskApiData.h` is generated from that run).

- [x] Open: flags, access masks and parameter versions per type (ISO takes no flag and only a read-only V2/V3;
      V3 refuses a snapshot; V4 and later refuse), `BLANK_FILE` (every query fails with 1, attach with 38, the
      file goes when the handle closes), `IGNORE_RELATIVE_PARENT_LOCATOR`.
- [x] Create: versions 1 to 4 (V1 needs an access mask, a missing `SourceLimitPath` gives its error, a
      `DataAlignment` is refused: 50 on VHD, 87 on VHDX), ISO refused with 87.
- [x] Attach: flags up to `NON_PNP`, version 2 without a restricted range.
- [x] `NON_PNP`: `\\.\VhdHardDisk{guid}`, reads and writes, length and geometry, listed among the attached images.
- [x] Attach security descriptor: an explicit one secures the VHD volumes and is checked when the virtual DVD is
      opened; without one the volumes get the image file's DACL, owner Administrators, group SYSTEM;
      `NO_SECURITY_DESCRIPTOR` leaves the system default.
- [x] `GetAllAttachedVirtualDiskPhysicalPaths` sizes for every buffer size.
- [x] Default security of disk-type devices (I/O manager) and the disk class security applied to the stack (PnP).
- [x] `NO_DRIVE_LETTER` on ISO and VHDX.
- [x] After a `NO_DRIVE_LETTER` attach, a later attach without the flag got no letter. Windows 11 keeps no
      state for the flag (no `#` entry in `MountedDevices`, GPT attributes 0, measured). vhdmp now deletes the
      no-drive-letter entry the ReactOS mount manager records when it removes the letter, for disks and for
      CD-ROMs, whose unique ID is the long interface name.
- [x] The CD-ROM device security, measured: every CD-ROM, a real USB one included, carries
      `O:BAG:SYD:(A;;FX;;;WD)(A;;FA;;;SY)(A;;FA;;;BA)(A;;FX;;;RC)(A;;0x13019f;;;IU)`; `cdrom.sys` assigns it
      (WDK code, `__REACTOS__` block). A virtual DVD's PDO carries the attach descriptor, by default the image
      file's DACL with owner Administrators and group SYSTEM, with `NO_SECURITY_DESCRIPTOR` the CD-ROM one;
      Windows 11 applies it to the whole stack a moment after the attach, LiberNT before the attach returns.
- [x] Opens into a mounted volume need traverse access in the volume device's descriptor, even for a caller
      with `SeChangeNotifyPrivilege` (measured with a restricted token: the image file's DACL refuses it, the
      CD-ROM one grants it, `C:` grants it); the I/O manager checks it now (`ioparse.c`). The device lock there
      is also taken with kernel APCs disabled, as everywhere else.
- [x] Class registry properties (`setupapi/classprop.c`, replacing the ReactOS functions; cfgmgr32 tells a
      missing value from a missing class): missing property 13, unknown class `ERROR_KEY_DOES_NOT_EXIST`, bad
      property `ERROR_INVALID_REG_PROPERTY`, small buffer 122 with the size, reserved argument 87.
- [x] `SDDL` alias `UD` (user-mode drivers) in sechost, which Windows 11 prints in the disk class security.
- [ ] Host sector sizes and `IsRemote` for images on a share: neither rig has an SMB share to test with.
- [x] Windows 11 hangs closing an ISO handle opened with `VIRTUAL_DISK_ACCESS_METAOPS`; the tests leave it out.

## 5. Shell and host-file details

- [x] Sparse and compressed VHD/VHDX files: `ERROR_VIRTUAL_DISK_LIMITATION` unless the open passes
      `SUPPORT_SPARSE_FILES_ANY_FS` or `SUPPORT_COMPRESSED_VOLUMES`; information-only opens are not refused; ISO
      files may be sparse or compressed.
- [x] Encrypted files: `ERROR_FILE_ENCRYPTED` unless `SUPPORT_ENCRYPTED_FILES` (ISO always).
- [ ] LiberNT has no encrypting file system: `EncryptFileW` now fails with `ERROR_NOT_SUPPORTED` instead of
      claiming success (`advapi32/misc/encryption.c`), and the encrypted-image checks are skipped where it is
      missing. Windows 11 encrypts on NTFS and FAT.
- [x] Measured: a Windows 11 mount broadcasts one `DBT_DEVICEARRIVAL` with `DBT_DEVTYP_VOLUME`, the new
      letter alone and flags 0, and the shell sends `SHCNE_DRIVEADD` on the drive root; an eject broadcasts one
      `DBT_DEVICEREMOVECOMPLETE` the same way and the shell sends `SHCNE_MEDIAREMOVED` on the root, for ISO and
      VHDX alike (one VHDX eject in six also sent `SHCNE_DRIVEREMOVED`); nothing on This PC.
- [x] Volume broadcasts in the user's session: the desktop registers for volume interface events, and a worker
      thread rescans the drive letters on each one (rechecking for 10 s, as letters follow the interface) and
      broadcasts the letters gained and lost; the desktop maps them to the shell events
      (`shell32/shelldesktop/volumes.cpp`). A broadcast from the Plug and Play service cannot do it: the service
      runs in session 0, `BSM_ALLDESKTOPS` stays in the caller's session as on Windows, and LiberNT has no
      terminal services behind `WinStationBroadcastSystemMessage` (a stub in `winsta.dll`).
- [x] win32k sent every broadcast without `BSF_QUERY` or `BSF_POSTMESSAGE` as a send-notify, which refuses
      pointer messages such as `WM_DEVICECHANGE` arrivals, and ignored `BSF_NOTIMEOUTIFNOTHUNG`; the delivery
      is a LiberNT implementation now (`win32k/user/ntuser/broadcast.c`), sending as the documentation
      describes. Tests pin cross-thread broadcast delivery, the wake of `MsgWaitForMultipleObjects` by a message
      sent from another thread or process, and the volume interface notifications of a registered window.
- [ ] On LiberNT the removal broadcast reaches a window about 8 s after the eject when that window's thread
      sits in one long `MsgWaitForMultipleObjects` (it arrives within 250 ms when the thread pumps in short
      slices); Windows 11 delivers it within the test's 8 s. The broadcast is synchronous, window by window, and
      8 s is what a send costs on a window whose thread stops reading until it is judged hung; which window holds
      it is not found yet. The six eject checks of `ShellImageEvents` fail until then.
- [ ] Windows 11 delivers the Plug and Play service's `DBT_DEVNODES_CHANGED` broadcast to the windows of the user's
      session, and a registered window gets the volume interface arrival even while its thread is blocked in the
      attach (measured, `ShellImageEvents`). On LiberNT the service's broadcast stays in session 0 and its
      notification to a registered window is dropped after the 2 s it waits (`DEVICE_EVENT_TIMEOUT` in the
      ReactOS umpnpmgr, and win32k removes a timed-out sent message). Both need a way from session 0 into the
      user sessions, which Windows takes through terminal services; LiberNT has none yet.
- [ ] File type icons: LiberNT has no `imageres.dll`; the types use shell32 drive icons, which follow the
      Fluent icon rule.
- [x] Test `ShellImageEvents` (also pins which mount and burn verbs Windows 11 registers).
- [x] Host file system: `FileStorageInfo` reported the partition alignment unknown; `FsRtlGetSectorSizeInformation`
      now works it out from the partition offset and the device alignment, which Windows 11 matches on `C:` and
      on a VHDX-backed FAT volume (test `VirtDiskHost`).

## 6. Mount manager

- [ ] Replace the ReactOS `mountmgr.sys` with a LiberNT mount manager. Two workarounds in LiberNT code exist
      only because of it and go with it: vhdmp deletes the no-drive-letter entry its
      `IOCTL_MOUNTMGR_DELETE_POINTS` records (Windows 11 keeps no state for the flag), and the desktop rechecks
      the drive letters for 10 s after a volume event, because the mount manager does not advance its change
      notification when it assigns or removes a letter on its own.
