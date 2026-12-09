# Browser tools reuse the CLI entry points, phases and generated device data.
# Each invocation owns its own module and virtual filesystem.
foreach(_tool IN ITEMS cupl csim)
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

# Only the compiler and simulator are packaged for browser use at this stage.
foreach(_tool IN ITEMS cbld jedinspect jededit jedcompare jedsim backpin cfitr
        fit150x_objects ${LINCUPL_FIT150X_PROGRAMS})
    set_target_properties(${_tool} PROPERTIES EXCLUDE_FROM_ALL TRUE)
endforeach()

set(_wasm_runtime "${CMAKE_CURRENT_SOURCE_DIR}/src/webcupl/wasm")
add_custom_target(webcupl_wasm ALL
    COMMAND "${CMAKE_COMMAND}" -E copy_if_different
        "${LINCUPL_MERGED_DL}" "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/lincupl.dl"
    COMMAND "${CMAKE_COMMAND}" -E copy_if_different
        "${_wasm_runtime}/run.mjs" "${_wasm_runtime}/worker.mjs"
        "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}"
    DEPENDS cupl csim lincupl_dl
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
endif()

install(FILES
    "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/cupl.mjs"
    "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/cupl.wasm"
    "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/csim.mjs"
    "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/csim.wasm"
    "${_wasm_runtime}/run.mjs" "${_wasm_runtime}/worker.mjs"
    "${LINCUPL_MERGED_DL}"
    DESTINATION "${CMAKE_INSTALL_DATADIR}/lincupl/wasm")
