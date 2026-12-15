# Header-only. In the repository the port builds the working tree (check.vcpkg); in a registry the same file
# builds the release tag, with the archive's SHA512 filled in.
set(_tree "${CMAKE_CURRENT_LIST_DIR}/../../..")
if(EXISTS "${_tree}/include/snicholls/fixture/fixture.hpp")
    cmake_path(NORMAL_PATH _tree OUTPUT_VARIABLE SOURCE_PATH)
else()
    vcpkg_from_github(OUT_SOURCE_PATH SOURCE_PATH REPO example/snicholls-fixture REF "v${VERSION}" SHA512 0)
endif()

set(VCPKG_BUILD_TYPE release)
vcpkg_cmake_configure(SOURCE_PATH "${SOURCE_PATH}" OPTIONS -DSNICHOLLS_FIXTURE_BUILD_TESTS=OFF)
vcpkg_cmake_install()
vcpkg_cmake_config_fixup(PACKAGE_NAME snicholls_fixture CONFIG_PATH lib/cmake/snicholls_fixture)
file(REMOVE_RECURSE "${CURRENT_PACKAGES_DIR}/lib")
file(WRITE "${CURRENT_PACKAGES_DIR}/share/${PORT}/copyright" "MIT License\n\nCopyright 2010-2026 Saxon Herschel Nicholls\n")
