# Browser tools reuse the CLI entry points, phases and generated device data.
# Each invocation owns its own module and virtual filesystem.
set_target_properties(fit1502 PROPERTIES OUTPUT_NAME "fit150x")
foreach(_tool IN ITEMS cupl csim fit1502)
    set_target_properties(${_tool} PROPERTIES SUFFIX ".mjs")
    target_link_options(${_tool} PRIVATE
        "-sMODULARIZE=1"
        "-sEXPORT_ES6=1"
        "-sENVIRONMENT=web,worker,node"
        "-sINVOKE_RUN=0"
        "-sEXIT_RUNTIME=1"
        "-sALLOW_MEMORY_GROWTH=1"
        "-sSTACK_SIZE=8388608"
        "-sFORCE_FILESYSTEM=1"
        "-sEXPORTED_RUNTIME_METHODS=FS,ENV,callMain"
        "-sDYNAMIC_EXECUTION=0"
    )
endforeach()

# One fitter module serves all three devices through the existing -dev option.
foreach(_tool IN ITEMS cbld jedinspect jededit jedcompare jedsim backpin cfitr
        fit1504 fit1508)
    set_target_properties(${_tool} PROPERTIES EXCLUDE_FROM_ALL TRUE)
endforeach()

set(_wasm_runtime "${CMAKE_CURRENT_SOURCE_DIR}/src/webcupl/wasm")
configure_file("${EMSCRIPTEN_ROOT_PATH}/LICENSE"
    "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/Emscripten-LICENSE.txt" COPYONLY)
configure_file("${CMAKE_SOURCE_DIR}/LICENSE"
    "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/LICENSE" COPYONLY)
configure_file("${CMAKE_SOURCE_DIR}/third_party/espresso/COPYRIGHT"
    "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/Espresso-COPYRIGHT.txt" COPYONLY)
add_custom_target(webcupl_wasm ALL
    COMMAND "${CMAKE_COMMAND}" -E copy_if_different
        "${LINCUPL_MERGED_DL}" "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/lincupl.dl"
    COMMAND "${CMAKE_COMMAND}" -E copy_if_different
        "${_wasm_runtime}/run.mjs" "${_wasm_runtime}/worker.mjs"
        "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}"
    DEPENDS cupl csim fit1502 lincupl_dl
    COMMENT "Staging the WebAssembly tools and device library"
    VERBATIM
)

set(LINCUPL_NATIVE_BIN_DIR "" CACHE PATH "Native tools for WebAssembly parity tests")
if(LINCUPL_NATIVE_BIN_DIR)
    find_program(LINCUPL_NODE_EXECUTABLE NAMES node REQUIRED)
    enable_testing()
    add_test(NAME wasm_parity COMMAND "${LINCUPL_NODE_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/wasm_parity.mjs"
        "${LINCUPL_NATIVE_BIN_DIR}" "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}")
    set_tests_properties(wasm_parity PROPERTIES TIMEOUT 120)
    add_test(NAME webcupl_offline COMMAND "${LINCUPL_NODE_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/webcupl_offline.mjs")
    add_test(NAME webcupl_site COMMAND "${Python3_EXECUTABLE}"
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/webcupl_site.py")
    add_test(NAME webcupl_directory_storage COMMAND "${LINCUPL_NODE_EXECUTABLE}"
        --experimental-strip-types "${CMAKE_CURRENT_SOURCE_DIR}/tests/webcupl_directory_storage.ts")
    set_tests_properties(webcupl_offline webcupl_site webcupl_directory_storage
        PROPERTIES TIMEOUT 60)
endif()

install(FILES
    "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/cupl.mjs"
    "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/cupl.wasm"
    "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/csim.mjs"
    "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/csim.wasm"
    "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/fit150x.mjs"
    "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/fit150x.wasm"
    "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/Emscripten-LICENSE.txt"
    "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/Espresso-COPYRIGHT.txt"
    "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/LICENSE"
    "${_wasm_runtime}/run.mjs" "${_wasm_runtime}/worker.mjs"
    "${LINCUPL_MERGED_DL}"
    DESTINATION "${CMAKE_INSTALL_DATADIR}/lincupl/wasm")

option(LINCUPL_BUILD_WEB_STATIC "Build the static WebCUPL application" OFF)
if(LINCUPL_BUILD_WEB_STATIC)
    find_program(WEB_CUPL_NPM npm REQUIRED)
    set(_frontend "${CMAKE_SOURCE_DIR}/src/webcupl/frontend")
    set(_site "${CMAKE_BINARY_DIR}/site")
    add_custom_command(OUTPUT "${_frontend}/node_modules/.webcupl-installed"
        COMMAND "${WEB_CUPL_NPM}" ci --no-audit --no-fund
        COMMAND "${CMAKE_COMMAND}" -E touch "${_frontend}/node_modules/.webcupl-installed"
        WORKING_DIRECTORY "${_frontend}"
        DEPENDS "${_frontend}/package.json" "${_frontend}/package-lock.json"
        VERBATIM)
    add_custom_target(webcupl_static ALL
        COMMAND "${WEB_CUPL_NPM}" run build -- --mode browser --outDir "${_site}"
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tools/webcupl_assets.py"
            --tools "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}" "${_site}/wasm"
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tools/webcupl_assets.py"
            "${LINCUPL_MERGED_DL}" "${_site}"
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/src/webcupl/resources.py"
            "${_site}" "${CMAKE_SOURCE_DIR}/doc/help/examples" -
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_SOURCE_DIR}/tools/webcupl_assets.py"
            --offline "${_site}"
        DEPENDS webcupl_wasm "${_frontend}/node_modules/.webcupl-installed"
        WORKING_DIRECTORY "${_frontend}"
        COMMENT "Building the static WebCUPL application"
        VERBATIM)
    install(DIRECTORY "${_site}/" DESTINATION "${CMAKE_INSTALL_DATADIR}/lincupl/web")
endif()
