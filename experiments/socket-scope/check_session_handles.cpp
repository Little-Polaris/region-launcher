// Run as an ordinary user. The parent imports only these three child-owned objects.
#include "../../src/SessionObjectSecurity.h"
#include <aclapi.h>
#include <cstdio>
#include <string>

int wmain(int argc, wchar_t** argv) {
    SessionObjectSecurity security;
    if (!security.initialize()) return 1;
    PSID user = nullptr;
    BOOL defaulted = FALSE;
    if (!GetSecurityDescriptorOwner(security.attributes.lpSecurityDescriptor, &user, &defaulted)) return 2;
    if (argc == 2 && !wcscmp(argv[1], L"--child")) {
        auto name = L"Local\\RegionLauncher.handle-test." + std::to_wstring(GetCurrentProcessId());
        HANDLE objects[] = {CreateJobObjectW(&security.attributes, name.c_str()),
            CreateEventW(&security.attributes, TRUE, FALSE, (name + L".ready").c_str()),
            CreateEventW(&security.attributes, TRUE, FALSE, (name + L".stop").c_str())};
        for (auto object : objects) if (!object) return 3;
        printf("%lu %llu %llu %llu\n", GetCurrentProcessId(), (unsigned long long)(uintptr_t)objects[0],
            (unsigned long long)(uintptr_t)objects[1], (unsigned long long)(uintptr_t)objects[2]);
        fflush(stdout);
        return WaitForSingleObject(objects[1], 10000) == WAIT_OBJECT_0 ? 0 : 4;
    }
    if (argc != 5) return 5;
    HANDLE source = OpenProcess(PROCESS_DUP_HANDLE | PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE,
        FALSE, wcstoul(argv[1], nullptr, 10));
    if (!source) return 6;
    DWORD rights[] = {JOB_OBJECT_QUERY | JOB_OBJECT_TERMINATE | READ_CONTROL,
        EVENT_MODIFY_STATE | READ_CONTROL, SYNCHRONIZE | READ_CONTROL};
    HANDLE objects[3]{};
    for (int i = 0; i < 3; ++i) {
        HANDLE original = (HANDLE)(uintptr_t)_wcstoui64(argv[2 + i], nullptr, 10);
        if (!DuplicateHandle(source, original, GetCurrentProcess(), &objects[i], rights[i], TRUE, 0)) return 7;
        PSID owner = nullptr;
        PSECURITY_DESCRIPTOR descriptor = nullptr;
        if (GetSecurityInfo(objects[i], SE_KERNEL_OBJECT, OWNER_SECURITY_INFORMATION, &owner, nullptr,
            nullptr, nullptr, &descriptor) != ERROR_SUCCESS || !owner || !EqualSid(user, owner)) return 8;
        LocalFree(descriptor);
    }
    return SetEvent(objects[1]) ? 0 : 9;
}
