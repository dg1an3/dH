# Headless tests for RtModel.

add_executable(conv_smoke_test smoke_test.cpp)
add_test(NAME conv_smoke_test COMMAND conv_smoke_test)

add_executable(raster_test raster_test.cpp)
target_include_directories(raster_test PRIVATE ${PROJECT_SOURCE_DIR}/src/RtModel/include)
if(WIN32)
    target_link_libraries(raster_test PRIVATE gdi32)
endif()
add_test(NAME raster_test COMMAND raster_test)

# Tests that plan a phantom. RtModel looks for its energy kernels next to the
# executable, and on Windows the IPP DLLs have to be there too. One target
# copies them for both tests, so parallel builds do not race on the files.
file(GLOB _kernels CONFIGURE_DEPENDS "${PROJECT_SOURCE_DIR}/src/Brimstone/*kernel.dat")
set(_ipp_dlls "")
if(DH_IPP_FOUND AND IPP_BIN_DIR)
    file(GLOB _ipp_dlls "${IPP_BIN_DIR}/ipps*.dll" "${IPP_BIN_DIR}/ippcore*.dll")
endif()
add_custom_target(test_runtime_files
    # this can run before anything has been linked into the directory
    COMMAND ${CMAKE_COMMAND} -E make_directory $<TARGET_FILE_DIR:conv_smoke_test>
    COMMAND ${CMAKE_COMMAND} -E copy_if_different ${_kernels} ${_ipp_dlls}
        $<TARGET_FILE_DIR:conv_smoke_test>
    COMMENT "Deploying kernel files for the RtModel tests"
    VERBATIM
)

foreach(_test plan_optimize_test gradient_test histogram_region_test plan_export)
    add_executable(${_test} ${_test}.cpp phantom_plan.h)
    target_include_directories(${_test} PRIVATE ${PROJECT_SOURCE_DIR}/src/RtModel)
    target_link_libraries(${_test} PRIVATE RtModel)
    add_dependencies(${_test} test_runtime_files)
endforeach()

add_test(NAME plan_optimize_test COMMAND plan_optimize_test)
add_test(NAME plan_optimize_test_conj_grad COMMAND plan_optimize_test)
add_test(NAME gradient_test_kl COMMAND gradient_test)
add_test(NAME gradient_test_cross_entropy COMMAND gradient_test)
add_test(NAME histogram_region_test COMMAND histogram_region_test)
set_tests_properties(plan_optimize_test plan_optimize_test_conj_grad histogram_region_test gradient_test_kl gradient_test_cross_entropy
    PROPERTIES TIMEOUT 300)
set_tests_properties(plan_optimize_test_conj_grad PROPERTIES
    ENVIRONMENT "BRIMSTONE_PRESCRIPTION_ADAMSTEPS=0")
set_tests_properties(gradient_test_cross_entropy PROPERTIES
    ENVIRONMENT "BRIMSTONE_KLDIVTERM_TARGETCROSSENTROPY=1")

# structure masks (needs no kernel files)
add_executable(structure_region_test structure_region_test.cpp)
target_include_directories(structure_region_test PRIVATE ${PROJECT_SOURCE_DIR}/src/RtModel)
target_link_libraries(structure_region_test PRIVATE RtModel)
add_dependencies(structure_region_test test_runtime_files)
add_test(NAME structure_region_test COMMAND structure_region_test)

# save / load round trip on a synthetic plan (needs no kernel files)
add_executable(plan_file_test plan_file_test.cpp)
target_include_directories(plan_file_test PRIVATE ${PROJECT_SOURCE_DIR}/src/RtModel)
target_link_libraries(plan_file_test PRIVATE RtModel)
add_dependencies(plan_file_test test_runtime_files)
add_test(NAME plan_file_test COMMAND plan_file_test)
set_tests_properties(plan_file_test PROPERTIES TIMEOUT 300)

# plan_export is a tool, not a test: it writes a plan's optimization problem for
# python/pybrimstone/torch_opt.py. This checks that it runs.
add_test(NAME plan_export_test COMMAND plan_export --phantom
    ${CMAKE_CURRENT_BINARY_DIR}/plan_export_test)
set_tests_properties(plan_export_test PROPERTIES TIMEOUT 300)
