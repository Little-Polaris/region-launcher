#include "../src/JobProcess.h"
#include "../src/CodexBridge.h"
#include <cstdio>
#include <string>
#include <stdexcept>

static void require(bool ok, const char* what) {
    if (!ok) throw std::runtime_error(std::string(what) + " (error " + std::to_string(GetLastError()) + ")");
}
struct Child {
    PROCESS_INFORMATION pi = {};
    ~Child() { if (pi.hProcess) { TerminateProcess(pi.hProcess, 0); WaitForSingleObject(pi.hProcess, 5000);
        CloseHandle(pi.hThread); CloseHandle(pi.hProcess); } }
};
static void start(Child& child, HANDLE job, const WCHAR* app, const std::wstring& args = L"") {
    std::wstring command = L"\"" + std::wstring(app) + L"\" " + args;
    STARTUPINFOW si = {sizeof(si)};
    CodexEntry entry;
    require(entry.resolve(app), "resolve package");
    printf("Starting %ls in job\n", std::filesystem::path(app).filename().c_str()); fflush(stdout);
    require(entry.package.empty()
        ? CreateSuspendedJobProcess(job, app, command.data(), nullptr, si, &child.pi)
        : CreatePackagedJobProcess(job, entry.alias.c_str(), command.data(), nullptr, si, &child.pi), "create in job");
    require(entry.verify(child.pi.hProcess, app), "package identity");
    if (!entry.package.empty()) {
        require(!entry.verify(child.pi.hProcess, L"wrong.exe"), "reject unexpected image");
        puts("PASS: Codex package, app ID and image verified before resume");
    }
    BOOL member = FALSE;
    require(IsProcessInJob(child.pi.hProcess, job, &member) && member, "enrolled before resume");
    require(WaitForSingleObject(child.pi.hProcess, 50) == WAIT_TIMEOUT, "suspended child remains alive");
}
static int run(int argc, WCHAR** argv) {
    if (argc == 3 && !wcscmp(argv[1], L"--child")) {
        HANDLE event = OpenEventW(EVENT_MODIFY_STATE, FALSE, argv[2]);
        if (!event) return 2;
        SetEvent(event); CloseHandle(event); Sleep(60000); return 0;
    }
    CodexEntry packagedEntry, ordinary;
    require(packagedEntry.resolve(L"C:\\Program Files\\WindowsApps\\OpenAI.Codex_26.1215.5372.0_x64__2p2nqsd0c76g0\\app\\ChatGPT.exe")
        && !packagedEntry.alias.empty(), "recognize Codex desktop entry");
    require(ordinary.resolve(L"C:\\Tools\\app\\ChatGPT.exe") && ordinary.alias.empty(), "leave unrelated images unchanged");
    WCHAR self[32768]; require(GetModuleFileNameW(nullptr, self, _countof(self)), "self path");
    // An unrelated process must survive both explicit job termination and closing its last handle.
    Child outside; STARTUPINFOW si = {sizeof(si)};
    std::wstring outsideCommand = L"\"" + std::wstring(self) + L"\"";
    require(CreateProcessW(self, outsideCommand.data(), nullptr, nullptr, FALSE, CREATE_SUSPENDED,
        nullptr, nullptr, &si, &outside.pi), "outside witness");
    if (argc == 3 && (!wcscmp(argv[2], L"--chrome-first") || !wcscmp(argv[2], L"--chrome-join"))) {
        CodexEntry entry;
        require(entry.resolve(argv[1]) && !entry.package.empty(), "expected installed Codex");
        auto alias = std::filesystem::path(entry.alias).parent_path() / L"codex-chrome-native-host.exe";
        const bool occupied = !wcscmp(argv[2], L"--chrome-join");
        Child bridges[2];
        std::vector<DWORD> ids;
        for (int i = 0; i < (occupied ? 2 : 1); ++i) {
            std::wstring cmd = L"\"" + alias.wstring() + L"\"";
            require(CreateProcessW(alias.c_str(), cmd.data(), nullptr, nullptr, FALSE, CREATE_SUSPENDED,
                nullptr, nullptr, &si, &bridges[i].pi), "create independent Chrome native host");
            ids.push_back(bridges[i].pi.dwProcessId);
        }
        HANDLE job = CreateJobObjectW(nullptr, nullptr);
        require(job != nullptr, "separate job");
        SYSTEMTIME now{};
        GetSystemTime(&now);
        require(!codex_bridge::disconnect(entry, now, ids), "ignore old conflicts");
        for (size_t i = 0; i < ids.size(); ++i)
            require(WaitForSingleObject(bridges[i].pi.hProcess, 0) == WAIT_TIMEOUT, "healthy bridge survived");
        Child held; if (occupied) start(held, job, self);
        Child packaged;
        std::wstring target = L"\"" + std::wstring(argv[1]) + L"\"";
        require(codex_bridge::launch(job, entry, target, nullptr, si, &packaged.pi, false,
            ids), "recover from Chrome container conflict");
        for (size_t i = 0; i < ids.size(); ++i)
            require(WaitForSingleObject(bridges[i].pi.hProcess, 0) == WAIT_OBJECT_0, "bridge disconnected");
        require(entry.verify(packaged.pi.hProcess, argv[1]), "MSIX identity after retry");
        BOOL member = FALSE;
        require(IsProcessInJob(packaged.pi.hProcess, job, &member) && member, "retry enrolled");
        Child probe; start(probe, job, self);
        require(WaitForSingleObject(outside.pi.hProcess, 0) == WAIT_TIMEOUT, "outside survived");
        puts("PASS: Chrome-first recovery, package identity, enrollment, subsequent join");
        CloseHandle(job);
        return 0;
    }
    for (int occupied = 0; occupied < 2; ++occupied) {
        HANDLE job = CreateJobObjectW(nullptr, nullptr); require(job != nullptr, "job");
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits = {};
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        require(SetInformationJobObject(job, JobObjectExtendedLimitInformation, &limits, sizeof(limits)), "job limits");
        printf("Existing member: %d\n", occupied);
        Child hold; if (occupied) start(hold, job, self);
        // A network probe and then a browser must be able to join after Codex.
        Child packaged; if (argc == 2) {
            start(packaged, job, argv[1]);
            JOBOBJECT_BASIC_ACCOUNTING_INFORMATION info = {};
            require(QueryInformationJobObject(job, JobObjectBasicAccountingInformation, &info, sizeof(info), nullptr)
                && info.ActiveProcesses == 1u + occupied, "temporary host was released");
            Child probe; start(probe, job, self);
        }
        std::wstring name = L"Local\\RegionLauncher.Test.JobProcess." + std::to_wstring(GetCurrentProcessId()) + std::to_wstring(occupied);
        HANDLE event = CreateEventW(nullptr, TRUE, FALSE, name.c_str()); require(event != nullptr, "event");
        Child target; start(target, job, self, L"--child " + name);
        require(WaitForSingleObject(event, 50) == WAIT_TIMEOUT, "application code did not run before resume");
        require(ResumeThread(target.pi.hThread) == 1, "primary thread was suspended");
        require(WaitForSingleObject(event, 5000) == WAIT_OBJECT_0, "application runs after resume");
        // A real packaged target is optional; never resume it in this regression fixture.

        if (!occupied) require(TerminateJobObject(job, 0), "terminate test group");
        CloseHandle(job);
        require(WaitForSingleObject(target.pi.hProcess, 5000) == WAIT_OBJECT_0, "target terminated with group");
        if (occupied) require(WaitForSingleObject(hold.pi.hProcess, 5000) == WAIT_OBJECT_0, "existing target terminated with group");
        if (argc == 2) require(WaitForSingleObject(packaged.pi.hProcess, 5000) == WAIT_OBJECT_0, "packaged target terminated with group");
        require(WaitForSingleObject(outside.pi.hProcess, 0) == WAIT_TIMEOUT, "outside process survived");
        CloseHandle(event);
    }
    // A caller without assignment rights must fail closed and create no runnable target.
    HANDLE job = CreateJobObjectW(nullptr, nullptr), queryOnly = nullptr;
    require(DuplicateHandle(GetCurrentProcess(), job, GetCurrentProcess(), &queryOnly, JOB_OBJECT_QUERY, FALSE, 0), "query-only handle");
    Child rejected; std::wstring command = L"\"" + std::wstring(self) + L"\"";
    require(!CreateSuspendedJobProcess(queryOnly, self, command.data(), nullptr, si, &rejected.pi), "reject unauthorized job");
    require(!rejected.pi.hProcess, "failed creation leaves no process");
    CloseHandle(queryOnly); CloseHandle(job);
    puts("PASS: atomic enrollment, empty/populated groups, suspended execution, job termination, outside survivor, denied assignment");
    return 0;
}
int wmain(int argc, WCHAR** argv) {
    try { return run(argc, argv); }
    catch (const std::exception& e) { fprintf(stderr, "FAIL: %s\n", e.what()); return 1; }
}
