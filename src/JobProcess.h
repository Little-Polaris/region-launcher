#pragma once
#include <windows.h>
#include <vector>
#include <string>

// Enroll before Windows adds a packaged application's own job. Appending our
// populated job afterwards cannot form a valid nested hierarchy (error 5).
inline BOOL CreateSuspendedJobProcess(HANDLE job, const WCHAR* application,
    WCHAR* command, const WCHAR* directory, const STARTUPINFOW& startup,
    PROCESS_INFORMATION* process, bool newConsole = false, bool packagedDesktop = false) {
    const DWORD attributes = packagedDesktop ? 2 : 1;
    // Keep command children in the desktop app environment. This does not
    // change the launcher's job limits or the command sandbox policy.
    DWORD policy = PROCESS_CREATION_DESKTOP_APP_BREAKAWAY_DISABLE_PROCESS_TREE;
    SIZE_T size = 0;
    InitializeProcThreadAttributeList(nullptr, attributes, 0, &size);
    if (!size) return FALSE;
    std::vector<BYTE> storage(size);
    STARTUPINFOEXW extended = {};
    extended.StartupInfo = startup;
    extended.StartupInfo.cb = sizeof(extended);
    extended.lpAttributeList = reinterpret_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(storage.data());
    if (!InitializeProcThreadAttributeList(extended.lpAttributeList, attributes, 0, &size)) return FALSE;
    BOOL created = FALSE;
    if ((!packagedDesktop || UpdateProcThreadAttribute(extended.lpAttributeList, 0,
        PROC_THREAD_ATTRIBUTE_DESKTOP_APP_POLICY, &policy, sizeof(policy), nullptr, nullptr)) &&
        UpdateProcThreadAttribute(extended.lpAttributeList, 0,
        PROC_THREAD_ATTRIBUTE_JOB_LIST, &job, sizeof(job), nullptr, nullptr)) {
        created = CreateProcessW(application, command, nullptr, nullptr, !newConsole,
            (newConsole ? CREATE_NEW_CONSOLE : 0) | CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT | EXTENDED_STARTUPINFO_PRESENT,
            nullptr, directory, &extended.StartupInfo, process);
    }
    DWORD failure = GetLastError();
    DeleteProcThreadAttributeList(extended.lpAttributeList);
    SetLastError(failure);
    return created;
}

// With an empty outer job, the package runtime can establish an incompatible
// job hierarchy. Keep a suspended copy of the session host in the outer job
// only until the packaged target has been created. Its main thread never runs.
inline BOOL CreatePackagedJobProcess(HANDLE job, const WCHAR* alias, WCHAR* command,
    const WCHAR* directory, const STARTUPINFOW& startup, PROCESS_INFORMATION* process, bool newConsole = false) {
    JOBOBJECT_BASIC_ACCOUNTING_INFORMATION info = {};
    if (!QueryInformationJobObject(job, JobObjectBasicAccountingInformation, &info, sizeof(info), nullptr))
        return FALSE;
    struct SuspendedHost {
        PROCESS_INFORMATION pi = {};
        ~SuspendedHost() {
            if (!pi.hProcess) return;
            DWORD saved = GetLastError();
            TerminateProcess(pi.hProcess, 0);
            WaitForSingleObject(pi.hProcess, 5000);
            CloseHandle(pi.hThread);
            CloseHandle(pi.hProcess);
            SetLastError(saved);
        }
    } host;
    if (!info.ActiveProcesses) {
        WCHAR self[32768];
        DWORD length = GetModuleFileNameW(nullptr, self, _countof(self));
        if (!length || length >= _countof(self)) return FALSE;
        STARTUPINFOW si = {sizeof(si)};
        std::wstring cmd = L"\"" + std::wstring(self) + L"\"";
        if (!CreateSuspendedJobProcess(job, self, cmd.data(), nullptr, si, &host.pi)) return FALSE;
    }
    return CreateSuspendedJobProcess(job, alias, command, directory, startup, process, newConsole, true);
}
