# Headless tests for RtModel.

add_executable(conv_smoke_test smoke_test.cpp)
add_test(NAME conv_smoke_test COMMAND conv_smoke_test)

add_executable(raster_test raster_test.cpp)
target_include_directories(raster_test PRIVATE ${PROJECT_SOURCE_DIR}/RtModel/include)
if(WIN32)
    target_link_libraries(raster_test PRIVATE gdi32)
endif()
add_test(NAME raster_test COMMAND raster_test)

# End-to-end plan optimization. Not yet tried against an MFC build of RtModel.
if(NOT WIN32)
    add_executable(plan_optimize_test plan_optimize_test.cpp)
    target_include_directories(plan_optimize_test PRIVATE ${PROJECT_SOURCE_DIR}/RtModel)
    target_link_libraries(plan_optimize_test PRIVATE RtModel)
    # the energy kernels are looked up next to the executable
    add_custom_command(TARGET plan_optimize_test POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            ${PROJECT_SOURCE_DIR}/Brimstone/2MV_kernel.dat
            ${PROJECT_SOURCE_DIR}/Brimstone/6MV_kernel.dat
            ${PROJECT_SOURCE_DIR}/Brimstone/15MV_kernel.dat
            $<TARGET_FILE_DIR:plan_optimize_test>
        VERBATIM
    )
    add_test(NAME plan_optimize_test COMMAND plan_optimize_test)
    set_tests_properties(plan_optimize_test PROPERTIES TIMEOUT 300)
endif()
