#
#  CMakeLists.txt
#  snicholls-tooling test fixture
#
#  Copyright 2010-2026 Saxon Herschel Nicholls
#
#  check.vcpkg builds this against snicholls-fixture as vcpkg installed it from the working tree.

cmake_minimum_required(VERSION 3.20)
project(snicholls_fixture_vcpkg_consumer CXX)
set(CMAKE_CXX_STANDARD 20)
find_package(snicholls_fixture CONFIG REQUIRED)
add_executable(consumer main.cpp)
target_link_libraries(consumer PRIVATE snicholls::fixture)
