# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Redirected drive buffering subsystem host regression tests
# COPYRIGHT:   Copyright 2026 LiberNT

find_package(Python3 QUIET COMPONENTS Interpreter)
if(Python3_Interpreter_FOUND)
    foreach(RDBSS_CASE dispatch_pool spin_up read)
        add_test(NAME rdbss.${RDBSS_CASE}
            COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/rdbss-test.py
                --root ${REACTOS_HOST_SOURCE_ROOT} --cc ${CMAKE_C_COMPILER} --case ${RDBSS_CASE})
    endforeach()
endif()
