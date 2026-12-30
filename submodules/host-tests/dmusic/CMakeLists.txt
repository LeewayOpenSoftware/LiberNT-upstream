# PROJECT:     LiberNT host-native tests
# LICENSE:     GPL-2.0-or-later (https://spdx.org/licenses/GPL-2.0-or-later)
# PURPOSE:     Texts of DirectMusic files
# COPYRIGHT:   Copyright 2026 LiberNT

host_extract(${CMAKE_CURRENT_BINARY_DIR}/dmusic_chunk_code.h SOURCE ${LIBERNT_HOST_SOURCE_ROOT}/dll/directx/wine/dmusic/dmobject.c
    FUNCTIONS stream_chunk_get_wstr)
add_executable(dmusic_chunk_string t_chunk_string.c ${CMAKE_CURRENT_BINARY_DIR}/dmusic_chunk_code.h)
target_compile_definitions(dmusic_chunk_string PRIVATE __LIBERNT__)
target_compile_options(dmusic_chunk_string PRIVATE -std=gnu11 -g -O1 -Wall -fshort-wchar -fsanitize=address -fno-omit-frame-pointer)
target_link_options(dmusic_chunk_string PRIVATE -fsanitize=address)
target_include_directories(dmusic_chunk_string PRIVATE ${CMAKE_CURRENT_BINARY_DIR})
add_test(NAME dmusic.chunk_string COMMAND dmusic_chunk_string)

host_c_test(NAME dmusic.wave_file SOURCE t_wave_file.c
    SOURCES ${LIBERNT_HOST_SOURCE_ROOT}/dll/directx/wine/dmusic/dmobject.c
    DEFINES __WINESRC__ _WINSOCK2API_ _WINSOCKAPI_ WINE_NO_TRACE_MSGS WINE_NO_DEBUG_MSGS
    INCLUDES ${LIBERNT_HOST_SOURCE_ROOT}/dll/directx/wine/dmusic ${LIBERNT_HOST_SOURCE_ROOT}/sdk/include/wine
             ${LIBERNT_BINARY_DIR}/sdk/include/wine
    OPTIONS -ffunction-sections -fdata-sections LIBS -Wl,--gc-sections)
