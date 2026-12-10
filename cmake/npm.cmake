# SPDX-License-Identifier: BSD-2-Clause
# Windows Node installations also contain an extensionless POSIX npm script.
# Use a separate cache entry to avoid reusing that selection in existing builds.
if(CMAKE_HOST_WIN32)
    find_program(WEB_CUPL_NPM_CMD NAMES npm.cmd REQUIRED)
    set(WEB_CUPL_NPM "${WEB_CUPL_NPM_CMD}")
else()
    find_program(WEB_CUPL_NPM NAMES npm REQUIRED)
endif()
