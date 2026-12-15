#
#  CMakeLists.txt
#  snicholls-tooling test fixture
#
#  Copyright 2010-2026 Saxon Herschel Nicholls
#
#  A minimal library in the family's shape, for testing snicholls-tooling: one version of itself in a build, the
#  options the gate sets, the header check and the repository checks from tooling's CMake module, tests, demos and
#  benchmarks as CTests.

cmake_minimum_required(VERSION 3.20)
project(snicholls_fixture VERSION 1.2.3 LANGUAGES CXX)

set(SNICHOLLS_TOOLING_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/third_party/tooling" CACHE PATH "snicholls-tooling's checkout")
include(${SNICHOLLS_TOOLING_ROOT}/cmake/SnichollsTooling.cmake)

# One version in the build: a second copy of the fixture, reached through another library, stops here
snicholls_library_begin(snicholls_fixture ${PROJECT_VERSION} snicholls::fixture)

option(SNICHOLLS_FIXTURE_BUILD_TESTS "Build the tests, demos and checks" ${PROJECT_IS_TOP_LEVEL})
option(SNICHOLLS_FIXTURE_WERROR "Warnings are errors" OFF)
option(SNICHOLLS_FIXTURE_BUILD_DOCS "Build the documentation" OFF)
option(SNICHOLLS_FIXTURE_BUILD_BENCHMARKS "Build the benchmarks" OFF)
option(SNICHOLLS_FIXTURE_VCPKG_CHECK "check.vcpkg: the port installs from this tree and a consumer builds" OFF)
option(SNICHOLLS_FIXTURE_IN_DERIVED_IMAGE "This build runs in the fixture's own image (docker/ci)" OFF)
set(SNICHOLLS_FIXTURE_SANITIZE "" CACHE STRING "Sanitizers, e.g. address,undefined")

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
include(GNUInstallDirs)
include(CMakePackageConfigHelpers)

add_library(snicholls_fixture INTERFACE)
add_library(snicholls::fixture ALIAS snicholls_fixture)
target_include_directories(snicholls_fixture INTERFACE $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
                                                     $<INSTALL_INTERFACE:${CMAKE_INSTALL_INCLUDEDIR}>)
set_target_properties(snicholls_fixture PROPERTIES EXPORT_NAME fixture)

# Install and export: find_package(snicholls_fixture) gives snicholls::fixture, as vcpkg's port installs it
install(DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}/include/ DESTINATION ${CMAKE_INSTALL_INCLUDEDIR}
        FILES_MATCHING PATTERN "*.hpp")
install(TARGETS snicholls_fixture EXPORT snicholls_fixtureTargets)
install(EXPORT snicholls_fixtureTargets NAMESPACE snicholls::
        DESTINATION ${CMAKE_INSTALL_LIBDIR}/cmake/snicholls_fixture)
configure_package_config_file(cmake/snicholls_fixtureConfig.cmake.in
    ${CMAKE_CURRENT_BINARY_DIR}/snicholls_fixtureConfig.cmake
    INSTALL_DESTINATION ${CMAKE_INSTALL_LIBDIR}/cmake/snicholls_fixture)
write_basic_package_version_file(${CMAKE_CURRENT_BINARY_DIR}/snicholls_fixtureConfigVersion.cmake
    COMPATIBILITY SameMajorVersion ARCH_INDEPENDENT)
install(FILES ${CMAKE_CURRENT_BINARY_DIR}/snicholls_fixtureConfig.cmake
              ${CMAKE_CURRENT_BINARY_DIR}/snicholls_fixtureConfigVersion.cmake
        DESTINATION ${CMAKE_INSTALL_LIBDIR}/cmake/snicholls_fixture)

function(snicholls_fixture_options target)
    if(MSVC)
        target_compile_options(${target} PRIVATE /W4 /permissive-)
        if(SNICHOLLS_FIXTURE_WERROR)
            target_compile_options(${target} PRIVATE /WX)
        endif()
        return()
    endif()
    target_compile_options(${target} PRIVATE -Wall -Wextra -Wpedantic)
    if(SNICHOLLS_FIXTURE_WERROR)
        target_compile_options(${target} PRIVATE -Werror)
    endif()
    if(SNICHOLLS_FIXTURE_SANITIZE)
        target_compile_options(${target} PRIVATE -fsanitize=${SNICHOLLS_FIXTURE_SANITIZE} -fno-omit-frame-pointer)
        target_link_options(${target} PRIVATE -fsanitize=${SNICHOLLS_FIXTURE_SANITIZE})
    endif()
endfunction()

if(SNICHOLLS_FIXTURE_BUILD_TESTS)
    enable_testing()
    snicholls_header_check(snicholls_fixture_header_check LINK snicholls::fixture)
    snicholls_fixture_options(snicholls_fixture_header_check)
    snicholls_single_include_check(snicholls_fixture_single_include)
    snicholls_fixture_options(snicholls_fixture_single_include)
    snicholls_tooling_add_checks()
    if(SNICHOLLS_FIXTURE_VCPKG_CHECK)
        snicholls_tooling_add_checks(VCPKG)
    endif()

    if(SNICHOLLS_FIXTURE_IN_DERIVED_IMAGE)
        add_test(NAME image.derived COMMAND ${CMAKE_COMMAND} -E cat /etc/snicholls-fixture-image)
        set_tests_properties(image.derived PROPERTIES LABELS boundary)
    endif()

    add_subdirectory(tests)
    add_subdirectory(demos)
    if(SNICHOLLS_FIXTURE_BUILD_BENCHMARKS)
        add_subdirectory(benchmarks)
    endif()
endif()
if(SNICHOLLS_FIXTURE_BUILD_DOCS)
    find_package(Doxygen REQUIRED)
    configure_file(docs/Doxyfile.in ${CMAKE_CURRENT_BINARY_DIR}/Doxyfile @ONLY)
    add_custom_target(docs ALL COMMAND Doxygen::doxygen ${CMAKE_CURRENT_BINARY_DIR}/Doxyfile
                      WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR} VERBATIM)
endif()

# The last line of a top-level project: every library it reached, at one version each
if(CMAKE_SOURCE_DIR STREQUAL PROJECT_SOURCE_DIR)
    snicholls_assert_single_versions()
endif()
