# Prefer the system package to avoid downloading during configure.
message(STATUS "Getting Pybind11...")

# set(PYBIND11_PYTHON_VERSION 3.6)
set(PYBIND11_PYTHON_VERSION ${PYTHON_VERSION_STRING})

find_package(pybind11 QUIET CONFIG)
if(pybind11_FOUND)
  message(STATUS "Using system provided pybind11.")
  if(TARGET pybind11::headers)
    get_target_property(PYBIND11_INCLUDE_DIR pybind11::headers INTERFACE_INCLUDE_DIRECTORIES)
  elseif(TARGET pybind11::pybind11_headers)
    get_target_property(PYBIND11_INCLUDE_DIR pybind11::pybind11_headers INTERFACE_INCLUDE_DIRECTORIES)
  elseif(DEFINED pybind11_INCLUDE_DIRS)
    set(PYBIND11_INCLUDE_DIR ${pybind11_INCLUDE_DIRS})
  else()
    set(PYBIND11_INCLUDE_DIR /usr/include)
  endif()
  include_directories(SYSTEM ${PYBIND11_INCLUDE_DIR})
else()
  configure_file(
    cmake/pybind11_download.cmake
    ${PROJECT_SOURCE_DIR}/externals/pybind11-download/CMakeLists.txt)

  execute_process(COMMAND ${CMAKE_COMMAND} -G "${CMAKE_GENERATOR}" .
    RESULT_VARIABLE result
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}/externals/pybind11-download
    OUTPUT_QUIET)
  if(result)
    message(FATAL_ERROR "Cmake Step for Pybind11 failed: ${result}")
  endif()

  execute_process(COMMAND ${CMAKE_COMMAND} --build .
    RESULT_VARIABLE result
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}/externals/pybind11-download
    OUTPUT_QUIET)
  if(result)
    message(FATAL_ERROR "Build step for pybind11 failed: ${result}")
  endif()

  message(STATUS "Pybind11 downloaded!")

  set(PYBIND11_INCLUDE_DIR ${PROJECT_SOURCE_DIR}/externals/pybind11-src/include)
  add_subdirectory(${PROJECT_SOURCE_DIR}/externals/pybind11-src
                   EXCLUDE_FROM_ALL)

  include_directories(SYSTEM "${PROJECT_SOURCE_DIR}/externals/pybind11-src/include")
endif()
