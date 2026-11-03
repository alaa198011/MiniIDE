/* Try Build & Run, then type your name into the "stdin" box under the console. */
#include <stdio.h>

int main(void) {
    char name[64];
    printf("What is your name? ");
    if (scanf("%63s", name) == 1) {
        printf("Nice to meet you, %s!\n", name);
    }
    return 0;
}
