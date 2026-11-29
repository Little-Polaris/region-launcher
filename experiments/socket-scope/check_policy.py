"""Check candidate socket policy using WinDivert's native filter interpreter."""
import ctypes
from ipaddress import IPv4Address, ip_address
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parents[2]
SOCKET, CONNECT = 3, 4


def guard(pid):
    # Loopback carries local proxy and resolver traffic. The broker separately
    # handles LAN DNS. Other IPv6 destinations are conservatively protected.
    outside_lan = " and ".join(
        f"(remoteAddr < {first} or remoteAddr > {last})"
        for first, last in [
            ("10.0.0.0", "10.255.255.255"),
            ("172.16.0.0", "172.31.255.255"),
            ("192.168.0.0", "192.168.255.255"),
            ("169.254.0.0", "169.254.255.255"),
        ]
    )
    return (f"event == CONNECT and processId == {pid} and remoteAddr != 0:0:0:0:0:0:0:1 "
            "and (remoteAddr < 127.0.0.0 or remoteAddr > 127.255.255.255) "
            f"and (remotePort == 53 or ({outside_lan}))").encode("ascii")


def main():
    dll = ctypes.WinDLL(str(ROOT / "vendor/windivert/WinDivert-2.2.2-A/x64/WinDivert.dll"))
    compile_filter = dll.WinDivertHelperCompileFilter
    compile_filter.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint,
                               ctypes.POINTER(ctypes.c_char_p), ctypes.POINTER(ctypes.c_uint)]
    evaluate = dll.WinDivertHelperEvalFilter
    evaluate.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]
    rule = guard(42)
    message, position = ctypes.c_char_p(), ctypes.c_uint()
    if not compile_filter(rule, SOCKET, None, 0, ctypes.byref(message), ctypes.byref(position)):
        raise ValueError(message.value, position.value)
    cases = 0
    for remote, is_lan, is_loopback in [
        ("127.0.0.153", False, True), ("::1", False, True),
        ("9.255.255.255", False, False), ("10.0.0.0", True, False),
        ("172.15.255.255", False, False), ("172.16.0.0", True, False),
        ("172.31.255.255", True, False), ("172.32.0.0", False, False),
        ("192.168.211.3", True, False), ("169.254.1.1", True, False),
        ("100.64.0.1", False, False), ("2001:db8::1", False, False),
    ]:
        address = ip_address(remote)
        ipv6 = not isinstance(address, IPv4Address)
        remote_value = int(address) if ipv6 else (0xffff << 32) | int(address)
        for pid in (42, 43):
            for port in (53, 443):
                for protocol in (6, 17):
                    event = bytearray(80)
                    struct.pack_into("<I", event, 8, SOCKET | CONNECT << 8 | 1 << 17 | int(ipv6) << 20)
                    struct.pack_into("<I", event, 32, pid)
                    event[52:68] = remote_value.to_bytes(16, "little")
                    struct.pack_into("<HHB", event, 68, 51000, port, protocol)
                    expected = pid == 42 and not is_loopback and (port == 53 or not is_lan)
                    if bool(evaluate(rule, None, 0, bytes(event))) != expected:
                        raise AssertionError((remote, pid, port, protocol, expected))
                    cases += 1
    print(f"PASS: {cases} socket classifications")


if __name__ == "__main__":
    main()
