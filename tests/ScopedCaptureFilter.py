import ctypes as c,re,struct,pathlib
root=pathlib.Path(__file__).resolve().parents[1]
src=(root/'vendor/proxybridge/ProxyBridge.c').read_text(encoding='utf-8')
def fmt(start,end):
    section=src.split(start,1)[1].split(end,1)[0]
    return ''.join(re.findall(r'"([^"\n]+)"',section))
base=fmt('snprintf(filter, sizeof(filter),','g_local_relay_port,')%((31400,31400,31401,31401)*3)
hybrid=fmt('snprintf(scoped, sizeof(scoped),','filter, (unsigned)g_local_relay_port')%(base,31400,168,171)
scoped=fmt('// Job QoS is verified before this filter is enabled.', 'filter, REGION_JOB_DSCP')%(base,168,171,31400,31400,31401,31401)
assert len(base)<2048 and len(scoped)<3072
w=c.WinDLL(str(root/'vendor/windivert/WinDivert-2.2.2-A/x64/WinDivert.dll'),use_last_error=True)
fn=w.WinDivertHelperEvalFilter
fn.argtypes=[c.c_char_p,c.c_void_p,c.c_uint,c.c_void_p]
def matches(expr,tag=0,ecn=0,port=443,flags=16,udp=False,loop=False,dst=0xc6336401,sport=51000):
    transport=struct.pack('!HHHH',sport,port,8,0) if udp else struct.pack('!HHIIBBHHH',sport,port,1,1,80,flags,5000,0,0)
    packet=struct.pack('!BBHHHBBHII',69,tag*4+ecn,20+len(transport),0,0,64,17 if udp else 6,0,0x0a000001,dst)+transport
    addr=bytearray(80)
    struct.pack_into('<I',addr,8,(1<<17)|(loop<<18))
    return bool(fn(expr.encode(),packet,len(packet),bytes(addr)))
assert matches(base) and not matches(scoped)
assert matches(hybrid,flags=2) and matches(hybrid,sport=31400)
assert not matches(hybrid,flags=18) and not matches(hybrid,loop=True,tag=42)
for tag in range(64):
    for ecn in range(4):
        assert matches(hybrid, tag=tag, ecn=ecn) == (tag == 42)
        assert not matches(hybrid, tag=tag, ecn=ecn, udp=True)
        assert not matches(hybrid, tag=tag, ecn=ecn, flags=2, dst=0xc0a80101)
print("PASS: TCP fallback captures SYN, tagged payload and relay replies; skips ordinary payload, LAN and UDP")
assert all(matches(scoped,tag=42,ecn=i) for i in range(4))
assert all(not matches(scoped,tag=i) for i in (0,41,43,63))
assert all(matches(scoped,**case) for case in [dict(flags=2),dict(loop=True),dict(port=31400),dict(port=53)])
for dst in (0xc6336401, 0xc0a8d303):
    for ecn in range(4):
        assert matches(base,udp=True,dst=dst,ecn=ecn) == (dst == 0xc6336401)
        assert not matches(scoped,udp=True,dst=dst,ecn=ecn)
        for tag in range(1,64):
            assert matches(scoped,udp=True,dst=dst,tag=tag,ecn=ecn) == (dst == 0xc6336401)
    for opts in (dict(loop=True),dict(port=53),dict(sport=53),dict(port=31401),dict(sport=31401)):
        assert matches(scoped,udp=True,dst=dst,**opts)
print("PASS: scoped IPv4 UDP, DSCP and ECN combinations, DNS, relay and TCP")
for udp in (False,True):
    for dst in (0x0a000000,0x0affffff,0xac100000,0xac1fffff,0xc0a80000,0xc0a8ffff,0xa9fe0000,0xa9feffff):
        assert not matches(base,udp=udp,dst=dst,tag=42,flags=2)
        assert matches(base,udp=udp,dst=dst,port=53)
    for dst in (0x09ffffff,0x0b000000,0xac0fffff,0xac200000,0xc0a7ffff,0xc0a90000,0xa9fdffff,0xa9ff0000,0x64400000):
        assert matches(base,udp=udp,dst=dst)
