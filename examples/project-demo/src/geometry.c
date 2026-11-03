#include "geometry.h"

#include <math.h>

double circle_area(double radius) {
    return 3.14159265358979323846 * radius * radius;
}

double hypotenuse(double a, double b) {
    return sqrt(a * a + b * b);
}
