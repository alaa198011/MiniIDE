"""Static knowledge about C, C++ and Python used by highlighting and code completion (no Qt)."""
from __future__ import annotations

from typing import NamedTuple

# ---------------------------------------------------------------------- keywords (also used for highlighting)
C_KEYWORDS = frozenset("""
auto break case const continue default do else enum extern for goto if inline register
restrict return sizeof static struct switch typedef union volatile while _Alignas _Alignof
_Atomic _Generic _Noreturn _Static_assert _Thread_local
""".split())
C_TYPES = frozenset("""
void char short int long float double signed unsigned bool _Bool _Complex size_t ssize_t
ptrdiff_t int8_t int16_t int32_t int64_t uint8_t uint16_t uint32_t uint64_t intptr_t
uintptr_t FILE NULL true false EOF
""".split())
CPP_KEYWORDS = C_KEYWORDS | frozenset("""
alignas alignof and and_eq asm bitand bitor catch class compl concept consteval constexpr
constinit const_cast co_await co_return co_yield decltype delete dynamic_cast explicit export
final friend mutable namespace new noexcept not not_eq nullptr operator or or_eq override
private protected public reinterpret_cast requires static_assert static_cast template this
thread_local throw try typeid typename using virtual xor xor_eq
""".split())
CPP_TYPES = C_TYPES | frozenset("""
wchar_t char8_t char16_t char32_t string wstring vector map set unordered_map unordered_set
list deque array pair tuple optional variant unique_ptr shared_ptr weak_ptr
""".split())
PY_KEYWORDS = frozenset("""
False None True and as assert async await break class continue def del elif else except
finally for from global if import in is lambda nonlocal not or pass raise return try while
with yield match case
""".split())
PY_BUILTINS = frozenset("""
abs all any bin bool bytes callable chr dict dir divmod enumerate eval filter float format
frozenset getattr hasattr hash hex id input int isinstance issubclass iter len list map max
min next object oct open ord pow print range repr reversed round set setattr slice sorted
str sum super tuple type vars zip self cls
""".split())

# ---------------------------------------------------------------------- library names for completion
# name -> signature / short description (shown as the tooltip of the completion entry)
C_FUNCTIONS: dict[str, str] = {
    # <stdio.h>
    "printf": "int printf(const char *format, ...)", "scanf": "int scanf(const char *format, ...)",
    "fprintf": "int fprintf(FILE *stream, const char *format, ...)", "sprintf": "int sprintf(char *buf, const char *format, ...)",
    "snprintf": "int snprintf(char *buf, size_t size, const char *format, ...)",
    "sscanf": "int sscanf(const char *str, const char *format, ...)", "fscanf": "int fscanf(FILE *stream, const char *format, ...)",
    "puts": "int puts(const char *s)", "putchar": "int putchar(int c)", "getchar": "int getchar(void)",
    "fgets": "char *fgets(char *s, int size, FILE *stream)", "fputs": "int fputs(const char *s, FILE *stream)",
    "fgetc": "int fgetc(FILE *stream)", "fputc": "int fputc(int c, FILE *stream)",
    "fopen": "FILE *fopen(const char *path, const char *mode)", "fclose": "int fclose(FILE *stream)",
    "fread": "size_t fread(void *ptr, size_t size, size_t n, FILE *stream)",
    "fwrite": "size_t fwrite(const void *ptr, size_t size, size_t n, FILE *stream)",
    "fseek": "int fseek(FILE *stream, long offset, int whence)", "ftell": "long ftell(FILE *stream)",
    "rewind": "void rewind(FILE *stream)", "fflush": "int fflush(FILE *stream)", "feof": "int feof(FILE *stream)",
    "perror": "void perror(const char *s)", "remove": "int remove(const char *path)",
    "rename": "int rename(const char *old, const char *new)",
    # <stdlib.h>
    "malloc": "void *malloc(size_t size)", "calloc": "void *calloc(size_t n, size_t size)",
    "realloc": "void *realloc(void *ptr, size_t size)", "free": "void free(void *ptr)",
    "exit": "void exit(int status)", "abort": "void abort(void)", "atoi": "int atoi(const char *s)",
    "atof": "double atof(const char *s)", "atol": "long atol(const char *s)",
    "strtol": "long strtol(const char *s, char **end, int base)", "strtod": "double strtod(const char *s, char **end)",
    "rand": "int rand(void)", "srand": "void srand(unsigned int seed)",
    "qsort": "void qsort(void *base, size_t n, size_t size, int (*cmp)(const void *, const void *))",
    "bsearch": "void *bsearch(const void *key, const void *base, size_t n, size_t size, int (*cmp)(const void *, const void *))",
    "abs": "int abs(int x)", "labs": "long labs(long x)", "getenv": "char *getenv(const char *name)",
    "system": "int system(const char *command)",
    # <string.h>
    "strlen": "size_t strlen(const char *s)", "strcpy": "char *strcpy(char *dst, const char *src)",
    "strncpy": "char *strncpy(char *dst, const char *src, size_t n)", "strcat": "char *strcat(char *dst, const char *src)",
    "strncat": "char *strncat(char *dst, const char *src, size_t n)", "strcmp": "int strcmp(const char *a, const char *b)",
    "strncmp": "int strncmp(const char *a, const char *b, size_t n)", "strchr": "char *strchr(const char *s, int c)",
    "strrchr": "char *strrchr(const char *s, int c)", "strstr": "char *strstr(const char *haystack, const char *needle)",
    "strtok": "char *strtok(char *s, const char *delim)", "strdup": "char *strdup(const char *s)",
    "memcpy": "void *memcpy(void *dst, const void *src, size_t n)", "memmove": "void *memmove(void *dst, const void *src, size_t n)",
    "memset": "void *memset(void *s, int c, size_t n)", "memcmp": "int memcmp(const void *a, const void *b, size_t n)",
    # <math.h>
    "sqrt": "double sqrt(double x)", "pow": "double pow(double x, double y)", "sin": "double sin(double x)",
    "cos": "double cos(double x)", "tan": "double tan(double x)", "atan2": "double atan2(double y, double x)",
    "exp": "double exp(double x)", "log": "double log(double x)", "log10": "double log10(double x)",
    "floor": "double floor(double x)", "ceil": "double ceil(double x)", "fabs": "double fabs(double x)",
    "fmod": "double fmod(double x, double y)", "round": "double round(double x)",
    # <ctype.h> <time.h>
    "isalpha": "int isalpha(int c)", "isdigit": "int isdigit(int c)", "isalnum": "int isalnum(int c)",
    "isspace": "int isspace(int c)", "isupper": "int isupper(int c)", "islower": "int islower(int c)",
    "toupper": "int toupper(int c)", "tolower": "int tolower(int c)",
    "time": "time_t time(time_t *t)", "clock": "clock_t clock(void)", "difftime": "double difftime(time_t end, time_t begin)",
    "assert": "void assert(scalar expression)",
}
C_CONSTANTS: dict[str, str] = {
    "NULL": "null pointer constant", "EOF": "end-of-file marker (negative int)", "stdin": "standard input stream",
    "stdout": "standard output stream", "stderr": "standard error stream", "EXIT_SUCCESS": "exit status 0",
    "EXIT_FAILURE": "exit status 1", "RAND_MAX": "largest value rand() returns", "INT_MAX": "largest int",
    "INT_MIN": "smallest int", "UINT_MAX": "largest unsigned int", "LONG_MAX": "largest long", "CHAR_BIT": "bits in a char",
    "BUFSIZ": "default stdio buffer size", "SEEK_SET": "fseek origin: start", "SEEK_CUR": "fseek origin: current",
    "SEEK_END": "fseek origin: end", "M_PI": "the constant pi (POSIX / GNU)", "CLOCKS_PER_SEC": "clock() ticks per second",
}
# names that live in namespace std (offered after "std::" and, for the common ones, without it)
CPP_STD: dict[str, str] = {
    "cout": "std::ostream cout - standard output", "cin": "std::istream cin - standard input",
    "cerr": "std::ostream cerr - standard error", "endl": "write '\\n' and flush", "string": "std::string",
    "vector": "std::vector<T> - dynamic array", "map": "std::map<K, V> - sorted dictionary",
    "unordered_map": "std::unordered_map<K, V> - hash map", "set": "std::set<T>", "unordered_set": "std::unordered_set<T>",
    "list": "std::list<T>", "deque": "std::deque<T>", "array": "std::array<T, N>", "pair": "std::pair<A, B>",
    "make_pair": "std::make_pair(a, b)", "tuple": "std::tuple<...>", "optional": "std::optional<T>", "variant": "std::variant<...>",
    "unique_ptr": "std::unique_ptr<T>", "shared_ptr": "std::shared_ptr<T>", "make_unique": "std::make_unique<T>(args...)",
    "make_shared": "std::make_shared<T>(args...)", "sort": "std::sort(first, last[, cmp])", "find": "std::find(first, last, value)",
    "min": "std::min(a, b)", "max": "std::max(a, b)", "swap": "std::swap(a, b)", "move": "std::move(x)",
    "begin": "std::begin(container)", "end": "std::end(container)", "size": "std::size(container)",
    "push_back": "container.push_back(value)", "emplace_back": "container.emplace_back(args...)",
    "getline": "std::getline(stream, string)", "stoi": "std::stoi(string)", "stod": "std::stod(string)",
    "to_string": "std::to_string(number)", "ifstream": "std::ifstream - read a file", "ofstream": "std::ofstream - write a file",
    "stringstream": "std::stringstream", "ostringstream": "std::ostringstream", "istringstream": "std::istringstream",
    "thread": "std::thread", "mutex": "std::mutex", "lock_guard": "std::lock_guard<std::mutex>", "chrono": "std::chrono - time",
    "function": "std::function<R(Args...)>", "for_each": "std::for_each(first, last, fn)", "accumulate": "std::accumulate(first, last, init)",
    "reverse": "std::reverse(first, last)", "transform": "std::transform(first, last, out, fn)", "numeric_limits": "std::numeric_limits<T>",
    "runtime_error": "std::runtime_error(message)", "exception": "std::exception", "setw": "std::setw(width)",
    "setprecision": "std::setprecision(digits)", "fixed": "std::fixed", "nullopt": "std::nullopt", "iota": "std::iota(first, last, value)",
}
PY_MODULES: tuple[str, ...] = (
    "argparse", "array", "ast", "asyncio", "base64", "bisect", "collections", "contextlib", "copy", "csv", "ctypes",
    "dataclasses", "datetime", "decimal", "enum", "fnmatch", "fractions", "functools", "glob", "hashlib", "heapq", "http",
    "importlib", "inspect", "io", "itertools", "json", "logging", "math", "multiprocessing", "operator", "os", "pathlib",
    "pickle", "platform", "pprint", "queue", "random", "re", "shlex", "shutil", "signal", "socket", "sqlite3", "statistics",
    "string", "struct", "subprocess", "sys", "tempfile", "textwrap", "threading", "time", "timeit", "traceback", "typing",
    "unittest", "urllib", "uuid", "warnings", "weakref", "xml", "zipfile",
)
PY_BUILTIN_DOC: dict[str, str] = {
    "print": "print(*objects, sep=' ', end='\\n')", "len": "len(obj) -> int", "range": "range([start,] stop[, step])",
    "input": "input([prompt]) -> str", "open": "open(file, mode='r', encoding=None)", "int": "int(x=0, base=10)",
    "float": "float(x=0.0)", "str": "str(object='')", "list": "list(iterable=())", "dict": "dict(**kwargs)",
    "set": "set(iterable=())", "tuple": "tuple(iterable=())", "sorted": "sorted(iterable, *, key=None, reverse=False)",
    "enumerate": "enumerate(iterable, start=0)", "zip": "zip(*iterables)", "map": "map(function, *iterables)",
    "filter": "filter(function, iterable)", "sum": "sum(iterable, start=0)", "min": "min(iterable) / min(a, b, ...)",
    "max": "max(iterable) / max(a, b, ...)", "abs": "abs(x)", "round": "round(number, ndigits=None)",
    "isinstance": "isinstance(obj, classinfo)", "type": "type(object)", "super": "super()", "reversed": "reversed(seq)",
}

# ---------------------------------------------------------------------- headers and directives
C_HEADERS: tuple[str, ...] = (
    "assert.h", "ctype.h", "errno.h", "float.h", "limits.h", "locale.h", "math.h", "setjmp.h", "signal.h", "stdarg.h",
    "stdbool.h", "stddef.h", "stdint.h", "stdio.h", "stdlib.h", "string.h", "time.h", "unistd.h", "pthread.h",
)
CPP_HEADERS: tuple[str, ...] = (
    "algorithm", "array", "bitset", "chrono", "cmath", "cstdint", "cstdio", "cstdlib", "cstring", "ctime", "deque",
    "exception", "filesystem", "fstream", "functional", "iomanip", "iostream", "limits", "list", "map", "memory", "mutex",
    "numeric", "optional", "queue", "random", "regex", "set", "sstream", "stack", "stdexcept", "string", "thread", "tuple",
    "unordered_map", "unordered_set", "utility", "variant", "vector",
)
DIRECTIVES: tuple[str, ...] = (
    "include", "define", "undef", "if", "ifdef", "ifndef", "elif", "else", "endif", "pragma", "error", "warning", "line",
)


# ---------------------------------------------------------------------- snippets
class Snippet(NamedTuple):
    key: str          # what the user types
    label: str        # shown in the popup
    body: str         # text to insert; "$0" marks where the caret goes; "\n" starts an indented new line
    detail: str       # tooltip


C_SNIPPETS: tuple[Snippet, ...] = (
    Snippet("main", "main - program skeleton", "int main(void) {\n    $0\n    return 0;\n}", "int main(void) { ... }"),
    Snippet("for", "for - counting loop", "for (int i = 0; i < $0; i++) {\n    \n}", "for (int i = 0; i < n; i++) { ... }"),
    Snippet("while", "while - loop", "while ($0) {\n    \n}", "while (condition) { ... }"),
    Snippet("do", "do - loop", "do {\n    $0\n} while ();", "do { ... } while (condition);"),
    Snippet("if", "if - condition", "if ($0) {\n    \n}", "if (condition) { ... }"),
    Snippet("ifelse", "if / else", "if ($0) {\n    \n} else {\n    \n}", "if (condition) { ... } else { ... }"),
    Snippet("switch", "switch statement", "switch ($0) {\ncase 0:\n    break;\ndefault:\n    break;\n}", "switch (value) { case ...: }"),
    Snippet("struct", "struct definition", "struct $0 {\n    \n};", "struct name { ... };"),
    Snippet("typedef", "typedef struct", "typedef struct {\n    $0\n} Name;", "typedef struct { ... } Name;"),
    Snippet("inc", "#include <...>", "#include <$0>", "#include <header>"),
    Snippet("incl", "#include \"...\"", "#include \"$0\"", "#include \"header\""),
    Snippet("guard", "include guard", "#ifndef HEADER_H\n#define HEADER_H\n\n$0\n\n#endif", "#ifndef HEADER_H / #define HEADER_H / ... / #endif (rename HEADER_H)"),
)
CPP_SNIPPETS: tuple[Snippet, ...] = tuple(
    Snippet("main", "main - program skeleton", "int main() {\n    $0\n    return 0;\n}", "int main() { ... }") if s.key == "main" else s
    for s in C_SNIPPETS if s.key not in ("typedef", "guard")
) + (
    Snippet("class", "class definition", "class $0 {\npublic:\n    \nprivate:\n    \n};", "class Name { ... };"),
    Snippet("forr", "range-based for", "for (const auto& x : $0) {\n    \n}", "for (const auto& x : container) { ... }"),
    Snippet("try", "try / catch", "try {\n    $0\n} catch (const std::exception& e) {\n    \n}", "try { ... } catch (const std::exception& e) { ... }"),
    Snippet("namespace", "namespace", "namespace $0 {\n\n}", "namespace name { ... }"),
    Snippet("pragma", "#pragma once", "#pragma once", "#pragma once"),
    Snippet("guard", "include guard", "#ifndef HEADER_H\n#define HEADER_H\n\n$0\n\n#endif", "#ifndef HEADER_H / #define HEADER_H / ... / #endif (rename HEADER_H)"),
)
PY_SNIPPETS: tuple[Snippet, ...] = (
    Snippet("def", "def - function", "def $0():\n    pass", "def name(args): ..."),
    Snippet("class", "class definition", "class $0:\n    def __init__(self):\n        pass", "class Name: ..."),
    Snippet("main", "if __name__ == \"__main__\"", "if __name__ == \"__main__\":\n    $0", "run only when executed directly"),
    Snippet("for", "for - loop", "for $0 in range():\n    pass", "for item in iterable: ..."),
    Snippet("while", "while - loop", "while $0:\n    pass", "while condition: ..."),
    Snippet("if", "if - condition", "if $0:\n    pass", "if condition: ..."),
    Snippet("ifelse", "if / else", "if $0:\n    pass\nelse:\n    pass", "if condition: ... else: ..."),
    Snippet("try", "try / except", "try:\n    $0\nexcept Exception as e:\n    pass", "try: ... except Exception as e: ..."),
    Snippet("with", "with - context manager", "with open($0) as f:\n    pass", "with open(path) as f: ..."),
    Snippet("lambda", "lambda", "lambda $0: ", "lambda args: expression"),
)
