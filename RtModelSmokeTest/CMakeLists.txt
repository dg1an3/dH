# Headless tests for RtModel.

add_executable(conv_smoke_test smoke_test.cpp)
add_test(NAME conv_smoke_test COMMAND conv_smoke_test)

add_executable(raster_test raster_test.cpp)
target_include_directories(raster_test PRIVATE ${PROJECT_SOURCE_DIR}/RtModel/include)
if(WIN32)
    target_link_libraries(raster_test PRIVATE gdi32)
endif()
add_test(NAME raster_test COMMAND raster_test)

# Tests that plan a phantom. Not yet tried against an MFC build of RtModel.
if(NOT WIN32)
    foreach(_test plan_optimize_test gradient_test)
        add_executable(${_test} ${_test}.cpp phantom_plan.h)
        target_include_directories(${_test} PRIVATE ${PROJECT_SOURCE_DIR}/RtModel)
        target_link_libraries(${_test} PRIVATE RtModel)
    endforeach()

    add_test(NAME plan_optimize_test COMMAND plan_optimize_test)
    add_test(NAME gradient_test_kl COMMAND gradient_test)
    add_test(NAME gradient_test_cross_entropy COMMAND gradient_test)
    set_tests_properties(plan_optimize_test gradient_test_kl gradient_test_cross_entropy
        PROPERTIES TIMEOUT 300
        ENVIRONMENT "BRIMSTONE_KERNEL_DIR=${PROJECT_SOURCE_DIR}/Brimstone")
    set_property(TEST gradient_test_cross_entropy APPEND PROPERTY
        ENVIRONMENT "BRIMSTONE_KLDIVTERM_TARGETCROSSENTROPY=1")
endif()
