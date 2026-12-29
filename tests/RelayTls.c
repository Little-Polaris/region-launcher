// One loopback client per test process. Exercise the production relay without
// starting WinDivert, changing services or connecting to the supplied target IP.
#include "../vendor/proxybridge/pb_internal.h"

int main(int argc, char **argv)
{
    WSADATA wsa;
    if (argc != 4 || WSAStartup(MAKEWORD(2, 2), &wsa)) return 1;
    UINT32 proxy = ProxyBridge_AddProxyConfig(PROXY_TYPE_SOCKS5, "127.0.0.1",
        (UINT16)atoi(argv[1]), "", "", FALSE);
    if (!proxy || (atoi(argv[3]) && !ProxyBridge_SetDnsResolver("127.0.0.153"))) return 2;

    SOCKET listener = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    struct sockaddr_in addr = {0};
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    int size = sizeof(addr);
    if (bind(listener, (struct sockaddr *)&addr, size) || listen(listener, 1) ||
        getsockname(listener, (struct sockaddr *)&addr, &size)) return 3;
    printf("%u\n", (unsigned)ntohs(addr.sin_port));
    fflush(stdout);
    CONNECTION_CONFIG *cfg = calloc(1, sizeof(*cfg));
    if (!cfg) return 4;
    cfg->client_socket = accept(listener, NULL, NULL);
    closesocket(listener);
    if (cfg->client_socket == INVALID_SOCKET) return 5;
    cfg->proxy_config_id = proxy;
    cfg->orig_dest_ip = inet_addr("192.0.2.7");
    cfg->orig_dest_port = (UINT16)atoi(argv[2]);
    running = TRUE;
    InterlockedIncrement(&g_handler_threads);
    return (int)connection_handler(cfg);
}
