# 网络后端核查（2026-11-08）

## 本机事实

- 后台更新已成功；服务、安装文件校验和限定转发规则已核对。
- 19:33 的两次验收曾止于 WinDivert 加载失败，Windows 错误 1450；火绒截图记录同路径驱动被“漏洞驱动拦截 / 已阻止”。
- 用户随后自行完成驱动放行并确认。22:07:58，完整统一网络测试通过，运行阻碍已解除；实际浏览器颜色验收仍待完成，详见 [验证记录](validation.md)。
- 尚未取得火绒对该文件的具体漏洞编号或判定依据，不能认定误报，也不能仅由这一分类断言文件是恶意软件。代理未操作安全软件；本轮放行由用户本人完成。

## 来源核验

官方发布页及 API 当前最新版本为 [WinDivert 2.2.2](https://github.com/basil00/WinDivert/releases/tag/v2.2.2)，发布于 2022-09-21；此次没有找到更新的官方发布修复。

从该发布页重新下载 `WinDivert-2.2.2-A.zip`，SHA-256 为 `63CB41763BB4B20F600B6DE04E991A9C2BE73279E317D4D82F237B150C5F3F15`，与仓库已有归档一致。已安装驱动与归档提取文件一致，SHA-256 为 `8DA085332782708D8767BCACE5327A6EC7283C17CFB85E40B03CD2323A90DDC2`。本机 Authenticode 返回 Valid，签名主体为成都密思听科技有限公司。签名和来源核对不能证明没有漏洞。

[ProxyBridge #277](https://github.com/InterceptSuite/ProxyBridge/issues/277) 包含相同文件哈希及错误 1450；维护者指出安全工具可能拒绝驱动，但没有提供修复版。这条反馈不能代替本机安全软件的具体判定。[火绒官方说明](https://www.huorong.cn/document/tech/safety-classroom/1947) 建议在无法确定驱动风险时向官方核实；本任务尚未发送任何对外反馈。

## 替代方案的现有证据

| 候选 | 已确认能力 | 距离本任务要求的缺口 |
| --- | --- | --- |
| ProxyBridge 自研 WFP 驱动测试版 | 按连接重定向 TCP/UDP | [官方 #210](https://github.com/InterceptSuite/ProxyBridge/discussions/210) 明确是未正式签名的测试版本，要求测试模式并限定测试机；不在本机部署。 |
| ProxiFyre + Windows Packet Filter | TCP/UDP；厂商提供 Microsoft-attested NDIS 驱动 | 现有规则按名称/路径，不能区分同一程序的内外实例；源码明确放行无法解析传输头的 IPv6 分片。还需解决本地回环、归属不明数据包、进程组限定和 DNS 全路径，再进行实际驱动兼容性验证。不能直接替换后宣布成功。 |
| Sandboxie Plus 代理 | 通用 Winsock TCP SOCKS5 CONNECT | [官方代理说明](https://github.com/sandboxie-plus/sandboxie-docs/blob/main/docs/PlusContent/ProxySupport.md) 明确不支持 UDP ASSOCIATE/UDP 代理，且代理本身不自动创建 WFP 防泄漏规则。单独启用不能覆盖本任务要求。 |
| Force-Proxy DLL | 通用 Winsock IPv4 TCP/UDP 钩子 | [README](https://github.com/runetfreedom/force-proxy) 只列出部分 API；尚未验证 ConnectEx、重叠 I/O 等路径，也没有网络层防泄漏边界，不能视为等价的通用接管。 |

ProxiFyre 已读取 README 并下载源码到隔离的 `build/research/network-backend/source`，固定提交 `5e3bc845d73a47a0931b1233c745580cb916f4ba`，原始源码保持不变，未运行或安装其完整程序和驱动。关键检查点为 `netlib/src/proxy/process_routing_policy.h` 的 `match_owner_to_app`，以及 `netlib/src/proxy/socks_local_router.h` 的 IPv6 分片放行分支。项目为 AGPL-3.0；底层 Windows Packet Filter 使用单独许可，不能把用户态源码许可视为驱动许可。

参考：[ProxiFyre README](https://github.com/wiresock/proxifyre)、[Windows Packet Filter 官方下载说明](https://www.ntkernel.com/windows-packet-filter/download/)。其他候选没有在此电脑上安装。不能通过更换同一驱动的签名或文件名来绕过已经观察到的拦截。

## 无驱动隔离实验

`experiments/proxifyre/scripts/check_scope.ps1` 编译并运行了单独的 ScopeProbe。它创建同一个可执行文件的两个挂起进程，只把其中一个加入真实 Windows Job；结束时只清理这两个自建进程。没有套接字调用，不打开驱动，不修改网络设置。

实验直接包含上述固定提交的原始路由策略头文件（SHA-256 `6AA9E7DC770643DFEFCD98C598A5F0F3F82DEBEF9810B2D2816F99DB98EFA200`），使用最小进程记录夹具，而不是网络连接表。结果：

- 上游名称规则匹配两个实例；实际 Job 查询可以区分内外。
- 上游缓存端口分支会跳过重新选择代理。因此只在名称匹配回调里添加 Job 判断仍不够，实例归属检查必须位于缓存使用之前。
- 查询失败单独保留为 unknown，不能直接当作“外部进程”放行。尚未决定网络层如何在归属未知时同时保证环境内不泄漏、环境外不误拦。
- IPv6 分片和多播可能在识别进程前放行，属于另一个必须处理的路径。

输出位于 `build/research/network-backend/scope-probe/results.txt`。该实验只证明进程组判定和所审查策略函数的分支行为；不证明进程与数据包的真实关联，不证明内核拦截、DNS、IPv6 或浏览器已经可用。实验尚未接入已安装后台。

## 验收仍需完成

### 独立虚拟网卡路线的边界

[Wintun 官方](https://www.wintun.net/) 提供已签名的三层虚拟网卡组件，但组件本身不提供进程组分流策略。[Mihomo TUN 文档](https://wiki.metacubex.one/en/config/inbound/tun/) 明确 `auto-route` 会设置全局路由；直接开启并不满足外部程序不受影响的要求。尚未安装 Wintun 或启用 TUN 自动路由。

[IP_UNICAST_IF](https://learn.microsoft.com/en-us/windows/win32/winsock/ipproto-ip-socket-options) 是单个 IPv4 套接字的出口接口选项，不是进程组级强制隔离。仅确认这一 API 存在，不能推断所有 TCP/UDP、DNS 服务代发、IPv6、继承套接字和故障回退都已覆盖。没有将接口绑定实验或配置项当作完整替代后端。

[SetCurrentThreadCompartmentId](https://learn.microsoft.com/en-us/windows/win32/api/netioapi/nf-netioapi-setcurrentthreadcompartmentid) 当前微软文档标为保留、要求不要使用。没有调用它创建或改变本机网络分区；不能将这条未受支持的路线作为已经可交付的无虚拟机隔离实现。

上述替代路线的研究发生在用户放行之前，未部署为当前后端。用户放行后，继续使用原有 WinDivert 后端并已通过完整统一网络测试；没有安装替代驱动或开启全局 TUN。测试通过不能替代驱动安全审计或长期稳定性验证。

美国 / en-US / Pacific Standard Time / 自动冬夏令时是既定测试参数。保留按启动进程组隔离、组外不变、文件和硬件访问、IPv6 禁用、DNS 及 TCP/UDP 通用接管的全部要求。当前没有满足这些要求并通过本机完整验收的替代后端。

实际浏览器访问 ip.net.coffee/claude/ 及目标颜色要求仍未验收。网页绿灯不替代网络路径证据；反过来，本地单元测试也不替代实际网页结果。

## 组外上传专项核对（2026-11-29）

Windows 到 Debian 的单条 TCP 流按接收字节计数。测速进程通过 `IsProcessInJob` 确认为启动器活动 Job 的外部进程。现有启动器运行时，Windows 上传为 254.4 Mbps，下载为 1785.3 Mbps。该组数据用于后端切换前的对照。

对 [Portmaster v2.2.9](https://github.com/safing/portmaster/tree/v2.2.9/windows_kext) 的核对分为两部分：

- [WinGet 清单](https://github.com/microsoft/winget-pkgs/blob/master/manifests/s/Safing/Portmaster/2.2.9/Safing.Portmaster.installer.yaml)与实际安装包 SHA-256 一致。离线解包得到的 portmaster-kext.sys 文件版本为 2.1.2.0，SHA-256 为 F05EBE81E799FD925A143C1CA44761275FEF319C7B63FEFB0C80F24101A6729C。Windows Authenticode 检查返回 Valid，签名者为 Microsoft Windows Hardware Compatibility Publisher。
- [数据包处理](https://github.com/safing/portmaster/blob/v2.2.9/windows_kext/driver/src/packet_callouts.rs)在内核对已判定 PermanentAccept 的连接执行放行。相同函数在连接归属查询之前会对标记为 fragment data 的包执行 block_and_absorb。IPv4、IPv6 收发都有对应的包层回调。直接采用这个驱动会引入整机范围的分片策略，用户态的 Job 判断无法撤销这一步。
- [重定向](https://github.com/safing/portmaster/blob/v2.2.9/windows_kext/driver/src/connection.rs)使用固定隧道端口 717 或 719，并启用 unify。转发器还需取得原始目的地址，特别是同一 UDP 套接字并发访问多个目的地址时。该驱动未加载，本机吞吐尚未验证。

[Mullvad 分流驱动](https://github.com/mullvad/win-split-tunnel/tree/dde954114ba64901dbc486f7b392a92426a2cb9d)实现了进程树继承及绑定接口选择，可参考其创建子进程时的分类顺序。上游 README 说明，对命中规则且未显式绑定回环地址的 UDP 套接字，默认绑定重定向会影响 localhost 通信；直接套用会改变启动器既有的回环行为。

### 2026-11-29 组外吞吐实测

同一 Windows 虚拟机与 Debian 之间，每个方向使用一条 IPv4 TCP 连接发送 6 秒，由接收端计量有效载荷。两轮验证版测试均在收发前后核对了安装文件、同一服务与工作进程、活动进程组的 QoS 标记及测速进程的组外身份。ChatGPT 与 Codex 进程在组内运行。

| 后台 | Windows → Debian（Mbps） | Debian → Windows（Mbps） |
| --- | ---: | ---: |
| 旧后台，第一轮 | 254.4 | 1785.3 |
| 旧后台，第二轮 | 273.2 | 1826.9 |
| TCP 限定捕获验证版，第一轮 | 2119.5 | 1510.9 |
| TCP 限定捕获验证版，第二轮 | 2115.0 | 1768.2 |

验证版的组外 IPv4 TCP 两轮均超过双向 900 Mbps。过滤器仍捕获 UDP。额外使用 1400 字节 UDP 数据报、单进程发送 3 秒，Windows → Debian 两轮发送端为 515、257 Mbps，接收端为 242、143 Mbps。反向发送端为 937 Mbps，接收端为 816 Mbps。UDP 发送器也受主机负载和逐包系统调用影响，这些结果不能单独量化服务造成的开销。IPv6 吞吐未测。
### 组外 UDP 对照复测

在同一台虚拟机上使用相同的原生 UDP 上传工具和 1400 字节数据报。下表按接收端实际收到的有效载荷计算。无转发进程的完整基线在测速前后均有核验，后台服务仍在运行。

| 转发状态 | Windows → Debian 两轮（Mbps） | 上传丢包率 | Debian → Windows（Mbps） |
| --- | ---: | ---: | ---: |
| 无转发进程 | 581.2、615.9 | 0.4%、0.5% | 815.4、812.0 |
| TCP 限定捕获验证版正在转发 | 198.3、165.5 | 48.0%、45.9% | 815.9 |

转发期间，组外 UDP 上传有效吞吐平均下降约 70%。反向测试使用同一 Python 接收方法，吞吐与基线接近。本轮尚未验证 UDP 修复，也未测得该上传工具在此环境下达到 900 Mbps。

### 进程级套接字规则与组外 UDP

同一台 Windows 虚拟机与 Debian，iPerf 2 单流、1400 字节 UDP 数据报，每方向 6 秒。按接收端计量。每种状态各取一次完整记录。

| 状态 | Windows 上传 | Windows 下载 | 上传丢包 | 下载丢包 |
| --- | ---: | ---: | ---: | ---: |
| 后台空闲 | 603 Mbps | 1056 Mbps | 2.6% | 16% |
| 验证版转发进程运行，ChatGPT 活动 | 324 Mbps | 493 Mbps | 3.8% | 44% |
| 空闲后台，仅为独立测试进程启用套接字规则 | 737 Mbps | 1126 Mbps | 2.7% | 11% |

第三组在测速前后核对了空闲的 Windows 服务，过滤句柄保持打开，实际打流由另一进程完成。实验中没有经代理传输的并发业务，因此这组结果只衡量规则存在时的组外吞吐。单流上传尚未达到 900 Mbps。完整启动器中的子进程覆盖、应用可用性和实际负载下的同条件吞吐仍需验证。
