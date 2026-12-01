cmake_minimum_required(VERSION 3.22)
project(IntelSriovSystemMonitor VERSION 1.0 LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_AUTOMOC ON)
find_package(Qt6 REQUIRED COMPONENTS Core DBus)
find_package(KF6CoreAddons REQUIRED)
find_package(KSysGuard REQUIRED)
add_library(ksystemstats_plugin_intel_sriov MODULE IntelSriovPlugin.cpp)
target_link_libraries(ksystemstats_plugin_intel_sriov PRIVATE
    Qt6::Core Qt6::DBus KF6::CoreAddons KSysGuard::SystemStats)
install(TARGETS ksystemstats_plugin_intel_sriov
    DESTINATION qt6/plugins/ksystemstats)
