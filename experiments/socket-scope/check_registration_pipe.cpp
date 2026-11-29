#include "../../src/NetworkProtocol.h"
#include <atomic>
#include <cstdio>
#include <thread>
#include <vector>

int main() {
    wchar_t name[128];
    swprintf_s(name, L"\\\\.\\pipe\\RegionLauncher.probe.%lu", GetCurrentProcessId());
    HANDLE server = CreateNamedPipeW(name, PIPE_ACCESS_DUPLEX, PIPE_TYPE_BYTE | PIPE_WAIT,
        1, 128, 128, 0, nullptr);
    if (server == INVALID_HANDLE_VALUE) return 1;
    constexpr int count = 32;
    HANDLE start = CreateEventW(nullptr, TRUE, FALSE, nullptr);
    std::atomic<int> received{0};
    std::vector<std::thread> clients;
    for (int i = 0; i < count; ++i) clients.emplace_back([&] {
        WaitForSingleObject(start, INFINITE);
        HANDLE client = OpenNetworkPipe(name);
        if (client == INVALID_HANDLE_VALUE) return;
        BYTE data = 0;
        if (PipeIO(client, &data, 1, false) && data == 42) ++received;
        CloseHandle(client);
    });
    SetEvent(start);
    for (int i = 0; i < count; ++i) {
        if (!ConnectNamedPipe(server, nullptr) && GetLastError() != ERROR_PIPE_CONNECTED) break;
        BYTE data = 42;
        DWORD size = 0;
        WriteFile(server, &data, 1, &size, nullptr);
        FlushFileBuffers(server);
        DisconnectNamedPipe(server);
    }
    for (auto& t : clients) t.join();
    CloseHandle(start);
    CloseHandle(server);
    printf("%d/%d concurrent clients received their reply\n", received.load(), count);
    return received == count ? 0 : 1;
}
