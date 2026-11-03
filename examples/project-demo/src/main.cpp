#include <cstdlib>
#include <iostream>

#include "geometry.h"
#include "report.hpp"

int main(int argc, char** argv) {
    // Program arguments come from "run.args" in project-demo.miniide.
    const double a = argc > 1 ? std::atof(argv[1]) : 3.0;
    const double b = argc > 2 ? std::atof(argv[2]) : 4.0;

    std::cout << describe_triangle(a, b) << "\n";
    std::cout << "circle of radius " << a << ": area " << circle_area(a) << "\n";
#ifdef NDEBUG
    std::cout << "(release build)\n";
#else
    std::cout << "(debug build)\n";
#endif
    return 0;
}
