# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Linux subsystem device list tests
# COPYRIGHT:   Copyright 2026 LiberNT

set(PciFunctions ${CMAKE_CURRENT_BINARY_DIR}/pci_functions.inc)
host_extract(${PciFunctions} SOURCE ${LIBERNT_HOST_SOURCE_ROOT}/subsystems/linux/lxcore/sysdev.c
    FUNCTIONS LxSysDevCollectPciFunctions)
host_c_test(NAME lxcore.pci_functions SOURCE t_pci_functions.c SOURCES ${PciFunctions} INCLUDES ${CMAKE_CURRENT_BINARY_DIR})

set(lxcore_dir "${LIBERNT_HOST_SOURCE_ROOT}/subsystems/linux/lxcore")
host_extract("${CMAKE_CURRENT_BINARY_DIR}/sync_open.h" SOURCE "${lxcore_dir}/vfs.c"
    FUNCTIONS LxOpenFileFlags? LxNtOpenAs LxNtOpenHandle LxNtCreateById LxNtReopenById LxVfsOpenNode)
host_extract("${CMAKE_CURRENT_BINARY_DIR}/sync_client.h" SOURCE "${lxcore_dir}/drvfs.c"
    FUNCTIONS LxClientCapture LxClientReference LxClientRelease LxCurrentClient LxClientEnter LxClientLeave LxNtCreate LxNtQueryAttributes LxNtReopenFile LxNtCheckExecute LxNtSetName)
host_extract("${CMAKE_CURRENT_BINARY_DIR}/sync_flush.h" SOURCE "${lxcore_dir}/fs.c"
    BLOCKS "LX_SYSCALL(LxSysFsync)" "}")
host_extract("${CMAKE_CURRENT_BINARY_DIR}/sync_error.h" SOURCE "${lxcore_dir}/process.c" FUNCTIONS LxStatusToErrno)
host_c_test(NAME lxcore.sync SOURCE t_sync.c INCLUDES "${CMAKE_CURRENT_BINARY_DIR}" "${lxcore_dir}/amd64"
    SOURCES "${CMAKE_CURRENT_BINARY_DIR}/sync_client.h" "${CMAKE_CURRENT_BINARY_DIR}/sync_open.h" "${CMAKE_CURRENT_BINARY_DIR}/sync_flush.h"
            "${CMAKE_CURRENT_BINARY_DIR}/sync_error.h")

host_extract("${CMAKE_CURRENT_BINARY_DIR}/interop_owner.h" SOURCE "${lxcore_dir}/interop.c"
    BLOCKS "typedef struct _LX_ENDPOINT LX_ENDPOINT" "} LX_RELAY" "struct _LX_ENDPOINT" "}"
    FUNCTIONS LxSameOwner LxFindBrokerLocked)
host_extract("${CMAKE_CURRENT_BINARY_DIR}/interop_env.h" SOURCE "${lxcore_dir}/driver.c"
    FUNCTIONS LxCaptureStringList LxCaptureEnvironment)
host_extract("${CMAKE_CURRENT_BINARY_DIR}/interop_mount.h" SOURCE "${lxcore_dir}/vfs.c"
    BLOCKS "#define LX_MOUNT_NESTING" "}"
    FUNCTIONS LxMountIsBelow LxMountTargetLength LxPathBelow LxMountCovered LxMountFindLocked)
host_c_test(NAME lxcore.interop SOURCE t_interop.c INCLUDES "${CMAKE_CURRENT_BINARY_DIR}" "${lxcore_dir}/amd64"
    SOURCES "${CMAKE_CURRENT_BINARY_DIR}/interop_owner.h" "${CMAKE_CURRENT_BINARY_DIR}/interop_mount.h"
            "${CMAKE_CURRENT_BINARY_DIR}/interop_env.h")

host_extract("${CMAKE_CURRENT_BINARY_DIR}/lock_order_ns.h" SOURCE "${lxcore_dir}/ns.c"
    FUNCTIONS LxPidNsAt LxPidNsContains LxPidNrIn LxPidNsMatch LxGlobalToNrIn LxGlobalToNr)
host_extract("${CMAKE_CURRENT_BINARY_DIR}/lock_order_process.h" SOURCE "${lxcore_dir}/process.c" FUNCTIONS LxProcessLookup)
host_extract("${CMAKE_CURRENT_BINARY_DIR}/lock_order_procfs.h" SOURCE "${lxcore_dir}/procfs.c"
    BLOCKS "typedef struct _LX_TEXT" "} LX_TEXT" "typedef enum _LX_SYNTH_ID" "} LX_SYNTH_ID" "typedef struct _LX_SYNTH" "} LX_SYNTH"
    FUNCTIONS LxProcPidNs LxTextAppend LxTextPrintf LxGenTaskChildren)
host_extract("${CMAKE_CURRENT_BINARY_DIR}/lock_order_ptrace.h" SOURCE "${lxcore_dir}/ptrace.c"
    BLOCKS "#define LX_PTW_DEAD" "#define LX_PTW_DEAD"
    FUNCTIONS LxPtraceReference LxPtraceDereference LxPtraceLinkLocked LxPtraceThreadListed LxPtraceAttach LxPtraceSetMessage
              LxPtraceWaitFind)
host_c_test(NAME lxcore.lock_order SOURCE t_lock_order.c INCLUDES "${CMAKE_CURRENT_BINARY_DIR}" "${lxcore_dir}/amd64"
    SOURCES "${CMAKE_CURRENT_BINARY_DIR}/lock_order_ns.h" "${CMAKE_CURRENT_BINARY_DIR}/lock_order_process.h"
            "${CMAKE_CURRENT_BINARY_DIR}/lock_order_procfs.h" "${CMAKE_CURRENT_BINARY_DIR}/lock_order_ptrace.h")

host_extract("${CMAKE_CURRENT_BINARY_DIR}/lookup_walk.h" SOURCE "${lxcore_dir}/vfs.c"
    BLOCKS "#define LX_MAGIC_BPF" "#define LX_MAGIC_BPF"
    FUNCTIONS LxPathNormalize LxPathJoin LxLookupWalk)
host_c_test(NAME lxcore.lookup SOURCE t_lookup.c INCLUDES "${CMAKE_CURRENT_BINARY_DIR}" "${lxcore_dir}/amd64"
    SOURCES "${CMAKE_CURRENT_BINARY_DIR}/lookup_walk.h")

host_extract("${CMAKE_CURRENT_BINARY_DIR}/search_walk.h" SOURCE "${lxcore_dir}/vfs.c"
    BLOCKS "#define LX_VCACHE_BUCKETS" "static volatile LONG64 LxVcacheStatGeneration = 1"
    FUNCTIONS LxVcacheInitialize LxVcacheInvalidate LxVcacheHash LxVcacheFreeEntry LxVcacheFind LxVcachePut LxPathJoin
              LxLookupSearchJoin? LxLookupSearchKey LxLookupSearchNode LxLookupMaySearch)
host_c_test(NAME lxcore.search SOURCE t_search.c INCLUDES "${CMAKE_CURRENT_BINARY_DIR}" "${lxcore_dir}/amd64"
    SOURCES "${CMAKE_CURRENT_BINARY_DIR}/search_walk.h")

host_extract("${CMAKE_CURRENT_BINARY_DIR}/key_namespace_ns.h" SOURCE "${lxcore_dir}/ns.c" FUNCTIONS LxNsDereference)
host_c_test(NAME lxcore.key_namespace SOURCE t_key_namespace.c INCLUDES "${CMAKE_CURRENT_BINARY_DIR}" "${lxcore_dir}/amd64"
    SOURCES "${CMAKE_CURRENT_BINARY_DIR}/key_namespace_ns.h")

host_extract("${CMAKE_CURRENT_BINARY_DIR}/unix_bind_types.h" SOURCE "${lxcore_dir}/socket.c"
    BLOCKS "#define LX_UNIX_DEFAULT_BUFFER" "#define LX_UNIX_DEFAULT_BUFFER"
           "typedef struct _LX_UNIX_MSG" "} LX_UNIX_MSG" "typedef struct _LX_UNIX_SOCKET LX_UNIX_SOCKET" "typedef struct _LX_UNIX_SOCKET LX_UNIX_SOCKET"
           "struct _LX_UNIX_SOCKET" "}" "static LIST_ENTRY LxUnixBound" "static volatile LONG64 LxSocketInode"
           "typedef struct _LX_UNIX_ADDRESS" "} LX_UNIX_ADDRESS")
host_extract("${CMAKE_CURRENT_BINARY_DIR}/unix_bind.h" SOURCE "${lxcore_dir}/socket.c"
    FUNCTIONS LxUnixLock LxUnixUnlock LxUnixFreeMessage LxUnixReference LxUnixUnlist LxUnixDereference LxUnixCreate
              LxUnixParseAddress LxUnixBindAddress)
host_extract("${CMAKE_CURRENT_BINARY_DIR}/unix_bind_call.h" SOURCE "${lxcore_dir}/socket.c" BLOCKS "LX_SYSCALL(LxSysBind)" "}")
host_c_test(NAME lxcore.unix_bind SOURCE t_unix_bind.c INCLUDES "${CMAKE_CURRENT_BINARY_DIR}" "${lxcore_dir}/amd64"
    SOURCES "${CMAKE_CURRENT_BINARY_DIR}/unix_bind_types.h" "${CMAKE_CURRENT_BINARY_DIR}/unix_bind.h"
            "${CMAKE_CURRENT_BINARY_DIR}/unix_bind_call.h" LIBS pthread)
