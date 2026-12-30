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

set(lxcore_defines _WIN32_WINNT=0xA00 WINVER=0xA00)
set(lxcore_files_sources ${lxcore_dir}/process.c ${lxcore_dir}/cred.c ${lxcore_dir}/ns.c ${lxcore_dir}/drvfs.c ${lxcore_dir}/file.c ${lxcore_dir}/fs.c)
host_c_test(NAME lxcore.lock_order SOURCE t_lock_order.c INCLUDES "${lxcore_dir}/amd64" DEFINES ${lxcore_defines}
    SOURCES ${lxcore_dir}/process.c ${lxcore_dir}/cred.c ${lxcore_dir}/ns.c ${lxcore_dir}/file.c ${lxcore_dir}/sys.c)
host_c_test(NAME lxcore.lookup SOURCE t_lookup.c INCLUDES "${lxcore_dir}/amd64" DEFINES ${lxcore_defines} SOURCES ${lxcore_files_sources})
host_c_test(NAME lxcore.search SOURCE t_search.c INCLUDES "${lxcore_dir}/amd64" DEFINES ${lxcore_defines} SOURCES ${lxcore_files_sources})
host_c_test(NAME lxcore.key_namespace SOURCE t_key_namespace.c INCLUDES "${lxcore_dir}/amd64" DEFINES ${lxcore_defines}
    SOURCES ${lxcore_dir}/process.c ${lxcore_dir}/cred.c ${lxcore_dir}/file.c)
host_c_test(NAME lxcore.unix_bind SOURCE t_unix_bind.c INCLUDES "${lxcore_dir}/amd64" DEFINES ${lxcore_defines}
    SOURCES ${lxcore_dir}/process.c ${lxcore_dir}/cred.c ${lxcore_dir}/ns.c ${lxcore_dir}/file.c ${lxcore_dir}/poll.c LIBS pthread)
host_c_test(NAME lxcore.unix_receive SOURCE t_unix_receive.c INCLUDES "${lxcore_dir}/amd64" DEFINES ${lxcore_defines}
    OPTIONS -fsanitize=address -fno-omit-frame-pointer -ftrivial-auto-var-init=pattern LIBS -fsanitize=address pthread
    SOURCES ${lxcore_dir}/process.c ${lxcore_dir}/cred.c ${lxcore_dir}/ns.c ${lxcore_dir}/file.c ${lxcore_dir}/poll.c)
host_c_test(NAME lxcore.unix_limits SOURCE t_unix_limits.c INCLUDES "${lxcore_dir}/amd64" DEFINES ${lxcore_defines}
    OPTIONS -fsanitize=address -fno-omit-frame-pointer -ftrivial-auto-var-init=pattern LIBS -fsanitize=address pthread
    SOURCES ${lxcore_dir}/process.c ${lxcore_dir}/cred.c ${lxcore_dir}/ns.c ${lxcore_dir}/file.c ${lxcore_dir}/poll.c)
host_c_test(NAME lxcore.inet_limits SOURCE t_inet_limits.c INCLUDES "${lxcore_dir}/amd64" DEFINES ${lxcore_defines}
    OPTIONS "SHELL:-include ${CMAKE_CURRENT_SOURCE_DIR}/hostsockets.h" -fsanitize=address -fno-omit-frame-pointer -ftrivial-auto-var-init=pattern LIBS -fsanitize=address pthread
    SOURCES ${lxcore_dir}/process.c ${lxcore_dir}/cred.c ${lxcore_dir}/ns.c ${lxcore_dir}/file.c ${lxcore_dir}/poll.c
            ${lxcore_dir}/fs.c ${lxcore_dir}/socket.c ${lxcore_dir}/netlink.c)
