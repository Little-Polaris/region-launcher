#pragma once
#include "CodexEntry.h"
#include "JobProcess.h"
#include <tlhelp32.h>
#include <winevt.h>
#include <cstdio>
#include <algorithm>
#include <vector>
#pragma comment(lib, "advapi32.lib")
#pragma comment(lib, "wevtapi.lib")

namespace codex_bridge {
struct Event {
    EVT_HANDLE handle;
    ~Event() { if (handle) EvtClose(handle); }
};

// Only act on AppModel's report of an incompatible container for this launch.
// Missing log access, unknown schemas or another activation all fail closed.
inline std::wstring lastContainer(const std::wstring& filter) {
    Event query{EvtQuery(nullptr, L"Microsoft-Windows-AppModel-Runtime/Admin",
        filter.c_str(), EvtQueryChannelPath | EvtQueryReverseDirection)};
    Event record{};
    DWORD count = 0, bytes = 0;
    if (!query.handle || !EvtNext(query.handle, 1, &record.handle, 100, 0, &count)) return {};
    WCHAR xml[4096];
    if (!EvtRender(nullptr, record.handle, EvtRenderEventXml, sizeof(xml), xml, &bytes, &count)) return {};
    std::wstring data(xml);
    const std::wstring key = L"<Data Name='ContainerId'>";
    auto pos = data.find(key);
    if (pos == std::wstring::npos) return {};
    auto id = data.substr(pos + key.size(), 36);
    return id.size() == 36 && id.find_first_not_of(L"0123456789abcdefABCDEF-") == std::wstring::npos
        ? id : std::wstring{};
}

inline bool sameUser(HANDLE process) {
    auto user = [](HANDLE p, BYTE* buffer) {
        HANDLE token = nullptr;
        DWORD size = 0;
        if (!OpenProcessToken(p, TOKEN_QUERY, &token)) return false;
        BOOL ok = GetTokenInformation(token, TokenUser, buffer, sizeof(TOKEN_USER) + SECURITY_MAX_SID_SIZE, &size);
        CloseHandle(token);
        return ok != FALSE;
    };
    alignas(TOKEN_USER) BYTE a[sizeof(TOKEN_USER) + SECURITY_MAX_SID_SIZE], b[sizeof(TOKEN_USER) + SECURITY_MAX_SID_SIZE];
    return user(GetCurrentProcess(), a) && user(process, b) &&
        EqualSid(reinterpret_cast<TOKEN_USER*>(a)->User.Sid, reinterpret_cast<TOKEN_USER*>(b)->User.Sid);
}

inline bool disconnect(const CodexEntry& entry, const SYSTEMTIME& since, const std::vector<DWORD>& allowedPids) {
    WCHAR stamp[64];
    swprintf_s(stamp, L"%04u-%02u-%02uT%02u:%02u:%02u.%03uZ", since.wYear, since.wMonth,
        since.wDay, since.wHour, since.wMinute, since.wSecond, since.wMilliseconds);
    const auto package = L"Data[@Name='PackageName']='" + entry.package + L"'";
    std::wstring failure;
    for (int attempt = 0; attempt < 21 && failure.empty(); ++attempt) {
        if (attempt) Sleep(100);
        failure = lastContainer(std::wstring(L"*[System[EventID=212 and TimeCreated[@SystemTime>='") +
            stamp + L"']] and EventData[" + package + L" and Data[@Name='ErrorCode']=2147942405]]");
    }
    if (failure.empty()) {
        wprintf(L"[launch] no fresh AppModel container rejection; leaving browser bridges alone\n");
        return false;
    }

    DWORD session = 0;
    if (!ProcessIdToSessionId(GetCurrentProcessId(), &session)) return false;
    HANDLE snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snapshot == INVALID_HANDLE_VALUE) return false;
    PROCESSENTRY32W pe{sizeof(pe)};
    // Retain the verified handles through cleanup so PID reuse cannot redirect it.
    std::vector<HANDLE> bridges;
    bool blocked = false;
    for (BOOL more = Process32FirstW(snapshot, &pe); more; more = Process32NextW(snapshot, &pe)) {
        DWORD sid = 0;
        if (_wcsicmp(pe.szExeFile, L"ChatGPT.exe") && _wcsicmp(pe.szExeFile, L"extension-host.exe")) continue;
        if (!ProcessIdToSessionId(pe.th32ProcessID, &sid) || sid != session) continue;
        if (!_wcsicmp(pe.szExeFile, L"ChatGPT.exe")) { blocked = true; break; }
        if (!allowedPids.empty() && std::find(allowedPids.begin(), allowedPids.end(), pe.th32ProcessID) == allowedPids.end()) continue;
        HANDLE p = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE | SYNCHRONIZE,
            FALSE, pe.th32ProcessID);
        if (!p) continue;
        WCHAR full[PACKAGE_FULL_NAME_MAX_LENGTH + 1], app[APPLICATION_USER_MODEL_ID_MAX_LENGTH + 1];
        UINT32 n = _countof(full), m = _countof(app);
        if (GetPackageFullName(p, &n, full) || entry.package != full ||
            GetApplicationUserModelId(p, &m, app) || wcscmp(app, L"OpenAI.Codex_2p2nqsd0c76g0!CodexChromeNativeHost") ||
            !sameUser(p) || lastContainer(L"*[System[EventID=211] and EventData[" + package +
                L" and Data[@Name='ProcessID']=" + std::to_wstring(pe.th32ProcessID) + L"]]") != failure) {
            CloseHandle(p);
            continue;
        }
        bridges.push_back(p);
    }
    if (GetLastError() != ERROR_NO_MORE_FILES) blocked = true;
    CloseHandle(snapshot);
    if (blocked || bridges.empty()) {
        for (HANDLE bridge : bridges) CloseHandle(bridge);
        wprintf(L"[launch] %ls; leaving browser bridges alone\n",
            blocked ? L"ChatGPT already running or process scan incomplete" : L"no verified matching Codex Chrome bridge");
        return false;
    }

    // Signal the entire set before waiting. A browser can reconnect while we
    // wait, so never sweep again or touch a replacement bridge on a retry.
    for (HANDLE bridge : bridges) {
        if (WaitForSingleObject(bridge, 0) == WAIT_TIMEOUT && TerminateProcess(bridge, ERROR_CANCELLED))
            wprintf(L"[launch] AppModel conflict: disconnecting Codex Chrome bridge PID=%lu\n", GetProcessId(bridge));
    }
    const auto deadline = GetTickCount64() + 2000;
    bool stopped = true;
    for (HANDLE bridge : bridges) {
        auto now = GetTickCount64();
        DWORD remaining = now < deadline ? static_cast<DWORD>(deadline - now) : 0;
        if (WaitForSingleObject(bridge, remaining) != WAIT_OBJECT_0) stopped = false;
        CloseHandle(bridge);
    }
    wprintf(L"[launch] matched %zu Codex Chrome bridge(s); %ls\n", bridges.size(),
        stopped ? L"retrying activation" : L"could not release container");
    fflush(stdout);
    return stopped;
}

inline BOOL launch(HANDLE job, const CodexEntry& entry, const std::wstring& command,
    const WCHAR* directory, const STARTUPINFOW& startup, PROCESS_INFORMATION* process,
    bool newConsole, const std::vector<DWORD>& allowedPids = {}) {
    SYSTEMTIME since{};
    GetSystemTime(&since);
    for (int attempt = 0; ; ++attempt) {
        auto copy = command;
        if (CreatePackagedJobProcess(job, entry.alias.c_str(), copy.data(), directory, startup, process, newConsole))
            return TRUE;
        DWORD error = GetLastError();
        if (error != ERROR_ACCESS_DENIED || attempt >= 3 || (!attempt && !disconnect(entry, since, allowedPids))) {
            SetLastError(error);
            return FALSE;
        }
        Sleep(60u << attempt);
    }
}
}
