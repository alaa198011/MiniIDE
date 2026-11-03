#include "report.hpp"

#include <sstream>

#include "geometry.h"

std::string describe_triangle(double a, double b) {
    std::ostringstream out;
    out << "right triangle " << a << " x " << b << ": hypotenuse " << hypotenuse(a, b);
    return out.str();
}
