using System.Diagnostics;
using System.Net;
using System.Net.Http;
using System.Text.RegularExpressions;

sealed record ProbeSite(string Name, string Url, bool Trace);
sealed record ProbeResult(string Name, string Host, bool Ok, long Milliseconds, int? Status, string? Ip, string? Country, string? Error, string? Stage = null);

static class ProxyHealth
{
    public static readonly ProbeSite[] Sites = [
        new("Cloudflare", "https://www.cloudflare.com/cdn-cgi/trace", true),
        new("国内 IP 检测", "https://my.ip.cn/", false)
    ];
    public static async Task<ProbeResult[]> ProbeAsync(int? port, Action<string> log, ProbeSite[]? sites = null, TimeSpan? timeout = null, CancellationToken cancellationToken = default)
    {
        using var handler = new SocketsHttpHandler {
            UseProxy = port.HasValue, Proxy = port.HasValue ? new WebProxy($"socks5://127.0.0.1:{port}") : null,
            AllowAutoRedirect = false, ConnectTimeout = timeout ?? TimeSpan.FromSeconds(15), UseCookies = false
        };
        // Use the session resolver. Its synchronous Windows lookup also works on
        // systems where the intercepted asynchronous lookup crashes the probe.
        if (!port.HasValue) handler.ConnectCallback = async (context, token) => {
            var host = context.DnsEndPoint.Host;
            log($"开始环境内 DNS 解析：{host}");
            var addresses = await Task.Run(() => Dns.GetHostAddresses(host), token).WaitAsync(token).ConfigureAwait(false);
            log($"环境内 DNS 解析完成：{host}，地址数 {addresses.Length}");
            var socket = new System.Net.Sockets.Socket(System.Net.Sockets.SocketType.Stream, System.Net.Sockets.ProtocolType.Tcp);
            try {
                await socket.ConnectAsync(addresses, context.DnsEndPoint.Port, token).ConfigureAwait(false);
                return new System.Net.Sockets.NetworkStream(socket, ownsSocket: true);
            } catch { socket.Dispose(); throw; }
        };
        using var client = new HttpClient(handler) { Timeout = Timeout.InfiniteTimeSpan };
        return await Task.WhenAll((sites ?? Sites).Select(async site => {
            var timer = Stopwatch.StartNew(); int? status = null;
            string stage = "连接/握手/响应头";
            using var deadline = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            deadline.CancelAfter(timeout ?? TimeSpan.FromSeconds(15));
            try {
                using var request = new HttpRequestMessage(HttpMethod.Get, site.Url);
                request.Headers.CacheControl = new() { NoCache = true, NoStore = true };
                request.Headers.UserAgent.ParseAdd("RegionLauncher-Connectivity/1.0");
                log($"{site.Name}：发起 HTTPS 请求，目标 {request.RequestUri!.Host}。");
                using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, deadline.Token).ConfigureAwait(false);
                status = (int)response.StatusCode;
                log($"{site.Name}：已收到响应头，HTTP {status}，{timer.ElapsedMilliseconds} ms");
                if (response.StatusCode != HttpStatusCode.OK) throw new IOException($"HTTP {status}，未收到预期检测内容");
                stage = "读取响应正文";
                using var body = await response.Content.ReadAsStreamAsync(deadline.Token).ConfigureAwait(false);
                byte[] bytes = new byte[65537]; int length = 0;
                while (length < bytes.Length) { int read = await body.ReadAsync(bytes.AsMemory(length), deadline.Token).ConfigureAwait(false); if (read == 0) break; length += read; }
                if (length > 65536) throw new IOException("检测响应超过 64 KiB 上限");
                stage = "验证响应内容";
                string text = System.Text.Encoding.UTF8.GetString(bytes, 0, length);
                string? ip = null, country = null;
                if (site.Trace) {
                    foreach (string line in text.Split('\n')) {
                        if (line.StartsWith("ip=")) ip = line[3..].Trim();
                        if (line.StartsWith("loc=")) country = line[4..].Trim();
                    }
                } else ip = Regex.Match(text, @"\b(?:\d{1,3}\.){3}\d{1,3}\b").Value;
                if (!IPAddress.TryParse(ip, out var address) || address.AddressFamily != System.Net.Sockets.AddressFamily.InterNetwork)
                    throw new IOException("响应中没有有效 IPv4 出口地址");
                log($"{site.Name}：HTTPS 实际请求成功，HTTP {status}，{timer.ElapsedMilliseconds} ms，出口 {ip}" + (country == null ? "" : $"，地区 {country}"));
                return new ProbeResult(site.Name, new Uri(site.Url).Host, true, timer.ElapsedMilliseconds, status, ip, country, null);
            } catch (Exception ex) when (ex is HttpRequestException or IOException or OperationCanceledException) {
                string error = ex is OperationCanceledException ? (cancellationToken.IsCancellationRequested ? "检测已取消" : "请求超时") : ex.Message + (ex.InnerException == null ? "" : "；" + ex.GetBaseException().Message);
                log($"{site.Name}：失败，{timer.ElapsedMilliseconds} ms，阶段={stage}，{error}");
                return new ProbeResult(site.Name, new Uri(site.Url).Host, false, timer.ElapsedMilliseconds, status, null, null, error, stage);
            }
        })).ConfigureAwait(false);
    }
    public static void RequireInternet(ProbeResult[] results)
    {
        if (!results.Any(r => r.Ok)) throw new IOException("实际 HTTPS 联网检测未通过；本次新程序没有启动。请查看检测日志，检查节点或网络连接。");
    }
    public static void RequireMatchingExit(ProbeResult[] proxy, ProbeResult[] environment)
    {
        RequireInternet(environment);
        var comparable = proxy.Where(p => p.Ok).Join(environment.Where(p => p.Ok), p => p.Host, p => p.Host, (p, e) => (p, e)).ToArray();
        if (comparable.Length == 0) throw new IOException("两层检测没有共同成功的网站，暂时无法确认环境出口；程序没有启动。");
        if (comparable.Any(pair => pair.p.Ip != pair.e.Ip)) throw new IOException("运行环境与指定代理的出口 IP 不一致，无法确认接管，程序没有启动。请查看日志；轮换出口的节点也可能触发此提示。");
    }
}
