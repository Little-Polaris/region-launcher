#pragma once
#include <windows.h>
#include <map>
#include <vector>

// Observe the entire job, including descendants created through a system broker.
// This supplements, never replaces, synchronous registration before resume.
class JobGuard {
    HANDLE job = nullptr, queue = nullptr;
    std::map<DWORD, HANDLE> seen;
    ULONGLONG nextScan = 0;
    bool (*protect)(DWORD);

    void reap() {
        for (auto it = seen.begin(); it != seen.end();) {
            if (WaitForSingleObject(it->second, 0) == WAIT_TIMEOUT) { ++it; continue; }
            CloseHandle(it->second);
            it = seen.erase(it);
        }
    }
    bool observe(DWORD pid) {
        auto old = seen.find(pid);
        if (old != seen.end()) {
            if (WaitForSingleObject(old->second, 0) == WAIT_TIMEOUT) return true;
            CloseHandle(old->second);
            seen.erase(old);
        }
        HANDLE p = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, FALSE, pid);
        // The service independently checks membership and can query restricted children.
        if (!p) return GetLastError() == ERROR_INVALID_PARAMETER || protect(pid);
        BOOL inside = FALSE;
        if (WaitForSingleObject(p, 0) == WAIT_OBJECT_0 || (IsProcessInJob(p, job, &inside) && !inside)) {
            CloseHandle(p);
            return true;
        }
        if (!protect(pid)) {
            const DWORD error = GetLastError();
            bool gone = WaitForSingleObject(p, 0) == WAIT_OBJECT_0;
            CloseHandle(p);
            SetLastError(error);
            return gone;
        }
        seen.emplace(pid, p);
        return true;
    }
public:
    explicit JobGuard(bool (*registerPid)(DWORD)) : protect(registerPid) {}
    JobGuard(const JobGuard&) = delete;
    JobGuard& operator=(const JobGuard&) = delete;
    ~JobGuard() {
        for (auto& entry : seen) CloseHandle(entry.second);
        if (queue) CloseHandle(queue);
    }
    bool start(HANDLE scope) {
        job = scope;
        queue = CreateIoCompletionPort(INVALID_HANDLE_VALUE, nullptr, 0, 1);
        JOBOBJECT_ASSOCIATE_COMPLETION_PORT association = {this, queue};
        return queue && SetInformationJobObject(job, JobObjectAssociateCompletionPortInformation,
                                                &association, sizeof(association));
    }
    // Job notifications can be lost. Periodically reconcile against this job alone.
    bool reconcile() {
        reap();
        for (size_t capacity = 64; capacity <= 65536; capacity *= 2) {
            std::vector<ULONG_PTR> storage(capacity + 2);
            auto list = reinterpret_cast<JOBOBJECT_BASIC_PROCESS_ID_LIST*>(storage.data());
            if (!QueryInformationJobObject(job, JobObjectBasicProcessIdList, list,
                                           static_cast<DWORD>(storage.size() * sizeof(ULONG_PTR)), nullptr)) {
                if (GetLastError() == ERROR_MORE_DATA) continue;
                return false;
            }
            for (DWORD i = 0; i < list->NumberOfProcessIdsInList; ++i)
                if (!observe(static_cast<DWORD>(list->ProcessIdList[i]))) return false;
            nextScan = GetTickCount64() + 2000;
            return true;
        }
        SetLastError(ERROR_MORE_DATA);
        return false;
    }
    bool pump(DWORD timeout) {
        DWORD event = 0;
        ULONG_PTR key = 0;
        OVERLAPPED* data = nullptr;
        if (GetQueuedCompletionStatus(queue, &event, &key, &data, timeout)) {
            if (key == reinterpret_cast<ULONG_PTR>(this) && event == JOB_OBJECT_MSG_NEW_PROCESS &&
                !observe(static_cast<DWORD>(reinterpret_cast<ULONG_PTR>(data)))) return false;
        } else if (GetLastError() != WAIT_TIMEOUT) return false;
        return GetTickCount64() < nextScan || reconcile();
    }
};
