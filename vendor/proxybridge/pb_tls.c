#include "pb_internal.h"

// Read only the plaintext ClientHello routing name. Keep all bytes on the
// socket for the existing relay, including TLS records split across TCP reads.
#define HELLO_LIMIT 32768
typedef struct { const unsigned char *p; size_t n; } TLS_BYTES;

static size_t u16(const unsigned char *p) { return ((size_t)p[0] << 8) | p[1]; }

static BOOL take_vector(TLS_BYTES *in, size_t width, TLS_BYTES *out)
{
    if (in->n < width) return FALSE;
    size_t n = width == 1 ? in->p[0] : u16(in->p);
    if (n > in->n - width) return FALSE;
    if (out) { out->p = in->p + width; out->n = n; }
    in->p += width + n;
    in->n -= width + n;
    return TRUE;
}

static BOOL copy_hostname(TLS_BYTES name, char out[256])
{
    if (!name.n || name.n > 253) return FALSE;
    size_t label = 0;
    BOOL has_dot = FALSE, has_letter = FALSE;
    for (size_t i = 0; i < name.n; i++) {
        unsigned char c = name.p[i];
        if (c == '.') {
            if (!label || name.p[i-1] == '-') return FALSE;
            has_dot = TRUE;
            label = 0;
            continue;
        }
        if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')) has_letter = TRUE;
        else if (!(c >= '0' && c <= '9') && !(c == '-' && label)) return FALSE;
        if (++label > 63) return FALSE;
    }
    if (!label || name.p[name.n-1] == '-' || !has_dot || !has_letter) return FALSE;
    memcpy(out, name.p, name.n);
    out[name.n] = 0;
    return TRUE;
}

static BOOL hello_hostname(const unsigned char *hello, size_t size, char out[256])
{
    // Handshake header, legacy_version and random.
    if (size < 38) return FALSE;
    TLS_BYTES body = { hello + 38, size - 38 }, extensions, name = {0};
    if (!take_vector(&body, 1, NULL) || !take_vector(&body, 2, NULL) ||
        !take_vector(&body, 1, NULL) || !take_vector(&body, 2, &extensions) || body.n) return FALSE;

    while (extensions.n) {
        if (extensions.n < 4) return FALSE;
        size_t type = u16(extensions.p);
        extensions.p += 2;
        extensions.n -= 2;
        TLS_BYTES ext, list;
        if (!take_vector(&extensions, 2, &ext)) return FALSE;
        if (type != 0) continue; // server_name
        if (name.p || !take_vector(&ext, 2, &list) || ext.n || !list.n || list.p[0] != 0) return FALSE;
        list.p++;
        list.n--;
        if (!take_vector(&list, 2, &name) || list.n) return FALSE;
    }
    return copy_hostname(name, out);
}

// Return 1 for a usable name, 0 for ordinary IP routing, -1 for incomplete input.
// Compact records in the local peek buffer, never in the original stream.
static int parse_records(unsigned char *buf, size_t size, char out[256])
{
    size_t pos = 0, used = 0;
    while (pos < size) {
        if (buf[pos] != 22) return 0;
        if (size - pos < 5) return -1;
        size_t n = u16(buf + pos + 3);
        if (buf[pos+1] != 3 || !n || n > 16384) return 0;
        pos += 5;
        if (size - pos < n) return -1;
        memmove(buf + used, buf + pos, n);
        used += n;
        pos += n;
        if (buf[0] != 1) return 0;
        if (used >= 4) {
            size_t total = 4 + ((size_t)buf[1] << 16) + u16(buf + 2);
            if (total > HELLO_LIMIT) return 0;
            if (used >= total) return hello_hostname(buf, total, out);
        }
    }
    return -1;
}

BOOL relay_tls_hostname(SOCKET client, char out[256])
{
    // Bound speculative connections to the same one-second budget as Mihomo.
    ULONGLONG deadline = GetTickCount64() + 1000;
    fd_set ready;
    FD_ZERO(&ready);
    FD_SET(client, &ready);
    struct timeval wait = { 1, 0 };
    if (select(0, &ready, NULL, NULL, &wait) != 1) return FALSE;
    unsigned char buf[HELLO_LIMIT];
    int previous = 0;
    do {
        if (previous) {
            // MSG_PEEK leaves a partial header readable. Wait for more bytes
            // instead of spinning on select or repeatedly parsing the same data.
            u_long available;
            if (ioctlsocket(client, FIONREAD, &available)) break;
            if (available <= (u_long)previous) { Sleep(5); continue; }
        }
        int n = recv(client, (char *)buf, sizeof(buf), MSG_PEEK);
        if (n <= 0) break;
        int status = parse_records(buf, n, out);
        if (status >= 0) return status == 1;
        previous = n;
    } while (previous < HELLO_LIMIT && running && GetTickCount64() < deadline);
    return FALSE;
}
