"""Shared fixtures-as-functions for the project tests: a small mixed C/C++ project on disk."""
import json
from pathlib import Path

from miniide.project import Project

COMMON_H = """#ifndef COMMON_H
#define COMMON_H
#ifdef __cplusplus
extern "C" {
#endif
int add(int a, int b);
#ifdef __cplusplus
}
#endif
#define MAGIC 42
#endif
"""
GREET_H = '#pragma once\n#include <string>\nstd::string greeting(const std::string& who);\n'
MAIN_CPP = """#include <cstdlib>
#include <iostream>
#include "common.h"
#include "greet.h"
int main(int argc, char** argv) {
    std::cout << greeting(argc > 1 ? argv[1] : "world") << " 2+3=" << add(2, 3) << std::endl;
    if (const char* e = std::getenv("DEMO_ENV")) std::cout << "env=" << e << std::endl;
    return 0;
}
"""
GREET_CPP = ('#include "greet.h"\n#include "common.h"\n'
             'std::string greeting(const std::string& who) { return "Hello, " + who + "! (" + std::to_string(MAGIC) + ")"; }\n')
UTIL_C = '#include "common.h"\nint add(int a, int b) { return a + b; }\n'


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def make_demo(root: Path, **overrides) -> Project:
    """A mixed C/C++ project: main.cpp + greet.cpp (C++) and util.c (C), with two headers."""
    write(root / "include" / "common.h", COMMON_H)
    write(root / "include" / "greet.h", GREET_H)
    write(root / "src" / "main.cpp", MAIN_CPP)
    write(root / "src" / "greet.cpp", GREET_CPP)
    write(root / "src" / "util.c", UTIL_C)
    data = {"name": "demo", "sources": ["src/**/*.cpp", "src/**/*.c"], "include_dirs": ["include"],
            "run": {"args": ["Ada"]}, "env": {"DEMO_ENV": "on"}}
    data.update(overrides)
    return Project.load(write(root / "demo.miniide", json.dumps(data)))
