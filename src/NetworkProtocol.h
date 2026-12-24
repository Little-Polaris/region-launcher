#pragma once
#include <windows.h>
#include <stdint.h>

constexpr WCHAR ServiceName[] = L"RegionLauncherNetwork";
constexpr WCHAR PipeName[] = L"\\\\.\\pipe\\RegionLauncher.Network.v1";
#ifdef REGION_VERIFY_SOCKET_GUARD
// This worker relies on the launching session registering suspended processes.
// Reject packet-mode clients before acknowledging their worker request.
constexpr DWORD ProtocolVersion = 0x53470002;
#else
constexpr DWORD ProtocolVersion = 1;
#endif
struct NetworkRequest {
    DWORD version = ProtocolVersion;
    DWORD port = 0;
    uint64_t job = 0, ready = 0, stop = 0;
    DWORD proxyLoopback = 0;
    DWORD dns = 0; // Network-byte-order IPv4, zero disables the fixture's DNS relay.
};
#ifdef REGION_VERIFY_SOCKET_GUARD
// Separate request layout discriminator. port carries the candidate process ID.
constexpr DWORD SocketGuardRequestVersion = 0x53470001;
#endif
struct NetworkReply { DWORD error = 0, version = ProtocolVersion; uint64_t worker = 0; };
static_assert(sizeof(NetworkRequest) == 40 && sizeof(NetworkReply) == 16);

// Bounded I/O also handles partial or stalled clients without blocking service shutdown.
inline bool PipeIO(HANDLE pipe, void* data, DWORD size, bool write, HANDLE stop = nullptr) {
    OVERLAPPED ov = {}; ov.hEvent = CreateEventW(nullptr, TRUE, FALSE, nullptr);
    if (!ov.hEvent) return false;
    DWORD done = 0;
    BOOL ok = write ? WriteFile(pipe, data, size, &done, &ov) : ReadFile(pipe, data, size, &done, &ov);
    DWORD err = ok ? ERROR_SUCCESS : GetLastError();
    if (!ok && err == ERROR_IO_PENDING) {
        HANDLE waits[] = {ov.hEvent, stop};
        if (WaitForMultipleObjects(stop ? 2 : 1, waits, FALSE, 5000) == WAIT_OBJECT_0) {
            ok = GetOverlappedResult(pipe, &ov, &done, FALSE); err = ok ? ERROR_SUCCESS : GetLastError();
        } else {
            CancelIoEx(pipe, &ov); GetOverlappedResult(pipe, &ov, &done, TRUE); err = ERROR_TIMEOUT;
        }
    }
    CloseHandle(ov.hEvent);
    if (!ok || done != size) { SetLastError(err ? err : ERROR_INVALID_DATA); return false; }
    return true;
}

inline HANDLE OpenNetworkPipe(const wchar_t* name) {
    const ULONGLONG deadline = GetTickCount64() + 5000;
    for (;;) {
        HANDLE pipe = CreateFileW(name, GENERIC_READ | GENERIC_WRITE, 0, nullptr, OPEN_EXISTING,
            FILE_FLAG_OVERLAPPED | SECURITY_SQOS_PRESENT | SECURITY_IMPERSONATION, nullptr);
        if (pipe != INVALID_HANDLE_VALUE || GetLastError() != ERROR_PIPE_BUSY) return pipe;
        const ULONGLONG now = GetTickCount64();
        if (now >= deadline) { SetLastError(ERROR_TIMEOUT); return INVALID_HANDLE_VALUE; }
        // Another child can win the instance after WaitNamedPipe returns.
        if (!WaitNamedPipeW(name, static_cast<DWORD>(deadline - now))) return INVALID_HANDLE_VALUE;
    }
}

inline bool exchangeNetwork(NetworkRequest wire, NetworkReply& reply) {
    HANDLE pipe = OpenNetworkPipe(PipeName);
    if (pipe == INVALID_HANDLE_VALUE) return false;
    // Verify the pipe belongs to the installed service, before sending process handles.
    SC_HANDLE manager = OpenSCManagerW(nullptr, nullptr, SC_MANAGER_CONNECT);
    SC_HANDLE service = manager ? OpenServiceW(manager, ServiceName, SERVICE_QUERY_STATUS) : nullptr;
    SERVICE_STATUS_PROCESS status = {}; DWORD bytes = 0; ULONG server = 0;
    bool trusted = service && QueryServiceStatusEx(service, SC_STATUS_PROCESS_INFO, (BYTE*)&status, sizeof(status), &bytes) &&
        status.dwCurrentState == SERVICE_RUNNING && GetNamedPipeServerProcessId(pipe, &server) && server == status.dwProcessId;
    if (service) CloseServiceHandle(service); if (manager) CloseServiceHandle(manager);
    bool ok = trusted && PipeIO(pipe, &wire, sizeof(wire), true) && PipeIO(pipe, &reply, sizeof(reply), false);
    DWORD err = trusted ? GetLastError() : ERROR_ACCESS_DENIED;
    BYTE ack = 1;
    if (ok) PipeIO(pipe, &ack, 1, true);
    CloseHandle(pipe);
    if (!ok) { SetLastError(err); return false; }
    return true;
}

#ifdef REGION_VERIFY_SOCKET_GUARD
inline bool RegisterSocketGuard(DWORD pid, bool discovered = false) {
    NetworkRequest request;
    request.version = SocketGuardRequestVersion;
    request.port = pid;
    // Guard registration only: a job notification may precede the synchronous
    // child registration. A later synchronous request must tighten the guard.
    request.job = discovered ? 1 : 0;
    NetworkReply reply;
    if (!exchangeNetwork(request, reply)) return false;
    if (reply.version == ProtocolVersion && !reply.error) return true;
    SetLastError(reply.error ? reply.error : ERROR_INVALID_DATA);
    return false;
}
#endif
