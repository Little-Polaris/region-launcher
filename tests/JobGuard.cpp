#include "../src/JobGuard.h"
#include "../src/ChildEnvironment.h"
#include <cassert>
#include <cstdio>
#include <string>
#include <set>

static std::set<DWORD> registered;
static bool record(DWORD pid) {
    assert(pid != GetCurrentProcessId());
    assert(registered.insert(pid).second);
    return true;
}

int wmain(int argc, wchar_t** argv) {
    assert(argc == 4);
    HANDLE job = CreateJobObjectW(nullptr, nullptr);
    JobGuard guard(record);
    assert(job && guard.start(job) && guard.reconcile());
    for (auto& [key, value] : ChildEnvironment::proxy(argv[1]))
        assert(SetEnvironmentVariableW(key.c_str(), value.c_str()));
    std::wstring command = L"\"" + std::wstring(argv[2]) + L"\" -I \"" + argv[3] + L"\" parent";
    STARTUPINFOW si = {sizeof(si)};
    PROCESS_INFORMATION pi{};
    assert(CreateProcessW(argv[2], command.data(), nullptr, nullptr, FALSE,
                          CREATE_SUSPENDED, nullptr, nullptr, &si, &pi));
    assert(AssignProcessToJobObject(job, pi.hProcess));
    assert(ResumeThread(pi.hThread) != DWORD(-1));
    CloseHandle(pi.hThread);
    auto deadline = GetTickCount64() + 12000;
    while (WaitForSingleObject(pi.hProcess, 0) == WAIT_TIMEOUT) {
        assert(GetTickCount64() < deadline && guard.pump(50));
        assert(guard.reconcile());
    }
    DWORD code;
    assert(GetExitCodeProcess(pi.hProcess, &code) && !code);
    assert(registered.count(pi.dwProcessId) && registered.size() == 2);
    CloseHandle(pi.hProcess);
    CloseHandle(job);
    puts("PASS job parent + unhooked descendant; no duplicate or outside registration");
}
