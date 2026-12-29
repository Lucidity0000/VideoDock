// Optional x64 Windows entry point for the pinned llama.cpp b11457 server.
// Windows otherwise resolves cuBLAS beside llama-server.exe before the toolkit.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>

typedef int (*server_main)(int, char **);

static HMODULE load_cuda(const wchar_t *directory, const wchar_t *name) {
    wchar_t path[32768];
    int length = swprintf(path, 32768, L"%ls\\%ls", directory, name);
    if (length < 0 || length >= 32768)
        return NULL;
    return LoadLibraryExW(path, NULL, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
}

int main(int argc, char **argv) {
    const wchar_t *cuda = _wgetenv(L"VIDEODOCK_CUDA_DIR");
    if (!cuda || !load_cuda(cuda, L"cudart64_13.dll") ||
        !load_cuda(cuda, L"cublasLt64_13.dll") || !load_cuda(cuda, L"cublas64_13.dll")) {
        fputs("Cannot load the system CUDA runtime.\n", stderr);
        return 78;
    }

    // Same main function as llama-server.exe. A different ABI needs the stock executable.
    HMODULE impl = LoadLibraryExW(L"llama-server-impl.dll", NULL,
                                LOAD_LIBRARY_SEARCH_APPLICATION_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32);
    server_main server = impl ? (server_main)GetProcAddress(impl, "?llama_server@@YAHHPEAPEAD@Z") : NULL;
    if (!server) {
        fputs("Incompatible llama-server-impl.dll.\n", stderr);
        return 78;
    }
    return server(argc, argv);
}
