using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text.Json;
using System.Text.Json.Nodes;

// Only the exit is editable. Routing, DNS and listeners belong to the environment.
static class ProxyConfiguration
{
    // Fixed profiles store the new endpoint in proxies[0]. For a fallback profile,
    // preserve the entire group and remember a manual override alongside it.
    const string SelectionKey = "region-launcher-selection";

    internal static Guid? SelectedSource(JsonObject config) =>
        config[SelectionKey]?["source"]?.GetValue<Guid>();

    internal static JsonObject? SelectedNode(JsonObject config)
    {
        if (config[SelectionKey] == null) return null;
        var entry = config[SelectionKey]!.AsObject();
        var node = config["proxy-groups"] == null ? config["proxies"]![0] : entry["node"];
        if (node is not JsonObject fixedNode) throw new IOException("保存的节点无效，请重新配置独立代理。");
        return NormalizeNode(fixedNode, entry["name"]?.GetValue<string>() ?? "RegionExit");
    }

    internal static void SetSelection(JsonObject config, JsonObject? node, Guid? source)
    {
        if (node == null)
        {
            config.Remove(SelectionKey);
            return;
        }
        var normalized = NormalizeNode(node, "RegionExit");
        var entry = new JsonObject { ["source"] = source ?? Guid.Empty, ["name"] = node["name"]?.DeepClone() };
        if (config["proxy-groups"] == null) config["proxies"]![0] = normalized;
        else entry["node"] = normalized;
        config[SelectionKey] = entry;
    }

    const string GroupLabel = "region-launcher-group-name";
    // Only operational fields for a self-contained fallback group, never host routing or provider settings.
    internal static JsonObject FallbackOptions(JsonObject group)
    {
        var options = new JsonObject();
        foreach (string key in new[] { "url", "interval", "timeout", "lazy", "expected-status", "max-failed-times", "disable-udp" })
        {
            if (group[key] is not JsonNode value) continue;
            if (key == "url" && (!Uri.TryCreate(value.GetValue<string>(), UriKind.Absolute, out var url) ||
                url.Scheme is not ("http" or "https") || url.IsLoopback || url.UserInfo.Length != 0))
                throw new IOException("自动组探测地址需要是无凭据的远程 HTTP(S) 地址。");
            options[key] = value.DeepClone();
        }
        return options;
    }
    public static readonly string[] Protocols = ["hysteria2", "vless", "vmess", "trojan", "ss", "tuic", "anytls"];
    public static readonly JsonSerializerOptions JsonOptions = new() { WriteIndented = true };

    public static void ValidateRuntimePolicy(string path)
    {
        string text = File.ReadAllText(path);
        var actual = JsonNode.Parse(text)!.AsObject();
        var expected = Build(ReadNode(text, out int port), port);
        _ = SelectedNode(actual);
        _ = SelectedSource(actual);
        actual.Remove(SelectionKey);
        if (actual.Any(entry => entry.Key.StartsWith("external-controller-", StringComparison.OrdinalIgnoreCase) ||
            entry.Key is "external-ui" or "external-ui-url" or "external-doh-server" or "proxy-providers" or "secret"))
            throw new IOException("控制接口与节点来源由启动器管理，请重新校验并保存配置。");
        // Older fallback profiles are checked as a whole, before runtime migration.
        if (JsonNode.DeepEquals(actual["dns"]?["proxy-server-nameserver"], new JsonArray("https://1.1.1.1/dns-query")))
            expected["dns"]!["proxy-server-nameserver"] = actual["dns"]!["proxy-server-nameserver"]!.DeepClone();
        if (expected["proxy-groups"] != null && !JsonNode.DeepEquals(actual, expected))
            throw new IOException("自动故障切换配置不符合要求，请重新校验并保存。");
        foreach (string key in new[] { "mode", "rules", "tun", "external-controller", "bind-address", "allow-lan", "ipv6" })
            if (!JsonNode.DeepEquals(actual[key], expected[key])) throw new IOException($"独立代理的 {key} 不符合固定代理规则，请在“独立代理配置”中重新校验并保存。");
        foreach (string key in new[] { "enable", "listen", "nameserver", "respect-rules", "ipv6" })
            if (!JsonNode.DeepEquals(actual["dns"]?[key], expected["dns"]?[key])) throw new IOException($"专用 DNS 的 {key} 配置不符合要求，请重新校验并保存。");
        foreach (string key in new[] { "proxies", "proxy-groups" })
            if (!JsonNode.DeepEquals(actual[key], expected[key])) throw new IOException("代理出口配置不符合要求，请重新校验并保存。");
    }

    public static JsonObject ReadNode(string text, out int port)
    {
        var root = JsonNode.Parse(text) as JsonObject ?? throw new IOException("请选择 JSON 节点或独立代理配置文件。");
        port = 17890;
        if (root["proxies"] is JsonArray nodes)
        {
            if (root["mixed-port"] != null) port = root["mixed-port"]!.GetValue<int>();
            if (root["proxy-groups"] != null)
                return new JsonObject { ["type"] = "fallback", ["name"] = root[GroupLabel]?.DeepClone(), ["members"] = nodes.DeepClone(),
                    ["options"] = FallbackOptions(root["proxy-groups"]![0]!.AsObject()) };
            if (nodes.Count != 1 || nodes[0] is not JsonObject) throw new IOException("请选择单个节点或自动故障切换组。");
            root = (JsonObject)nodes[0]!.DeepClone();
        }
        return root;
    }

    public static bool IsFailover(JsonObject input) => input["type"]?.GetValue<string>() == "fallback";

    // Only the proxy endpoint must resolve before RegionExit is available.
    internal static JsonArray EndpointResolvers() => new("system");

    internal static void PrepareRuntime(JsonObject validatedConfig)
    {
        validatedConfig.Remove(SelectionKey);
        validatedConfig["log-level"] = "info";
        // A local proxy client can supply an IPv6 literal over IPv4. Reject it
        // before the selected exit and keep TLS sniffing from replacing it with
        // a hostname. IPv4 relay targets still need SNI for system-resolved IPs.
        validatedConfig["rules"]!.AsArray().Insert(0, "IP-CIDR6,::/0,REJECT,no-resolve");
        validatedConfig["sniffer"] = JsonNode.Parse("""
            {"enable":true,"parse-pure-ip":true,"force-dns-mapping":false,
             "skip-dst-address":["::/0"],"override-destination":true,"sniff":{"TLS":{"ports":[443,8443]}}}
            """);
        validatedConfig["dns"]!["proxy-server-nameserver"] = EndpointResolvers();
        if (validatedConfig["proxy-groups"] is JsonArray)
            validatedConfig["dns"]!["nameserver"]!.AsArray().Add("https://8.8.8.8/dns-query#RegionExit");
    }

    static JsonObject NormalizeNode(JsonObject input, string name)
    {
        var node = (JsonObject)input.DeepClone();
        string type = node["type"]?.GetValue<string>() ?? "";
        if (!Protocols.Contains(type)) throw new IOException("请选择支持的代理协议。");
        string server = node["server"]?.GetValue<string>()?.Trim() ?? "";
        if (server.Length == 0 || Uri.CheckHostName(server) == UriHostNameType.Unknown || server.Equals("localhost", StringComparison.OrdinalIgnoreCase))
            throw new IOException("请填写有效的远程服务器 IP 或域名。");
        if (IPAddress.TryParse(server, out var ip) && (ip.AddressFamily != AddressFamily.InterNetwork || IPAddress.IsLoopback(ip) || ip.Equals(IPAddress.Any)))
            throw new IOException("服务器需要远程 IPv4 地址或域名，不能使用本机回环地址。");
        if (node["port"]?.GetValue<int>() is not int remotePort || remotePort < 1 || remotePort > 65535)
            throw new IOException("服务器端口必须在 1 到 65535 之间。");
        foreach (string key in new[] { "dialer-proxy", "interface-name", "routing-mark" })
            if (node.ContainsKey(key)) throw new IOException($"节点不能包含 {key}；请使用独立的远程节点。");
        if (node["ip-version"] is not null && node["ip-version"]!.GetValue<string>() != "ipv4")
            throw new IOException("节点 IP 版本只能选择 ipv4。");
        bool tokenTuic = type == "tuic" && !string.IsNullOrWhiteSpace(node["token"]?.GetValue<string>());
        if (type is "vless" or "vmess" || type == "tuic" && !tokenTuic)
            if (!Guid.TryParse(node["uuid"]?.GetValue<string>(), out _)) throw new IOException("请填写有效的 UUID。");
        if (type is "hysteria2" or "trojan" or "ss" or "anytls" || type == "tuic" && !tokenTuic)
            if (string.IsNullOrEmpty(node["password"]?.GetValue<string>())) throw new IOException("请填写节点密码。");
        if (type == "ss" && string.IsNullOrWhiteSpace(node["cipher"]?.GetValue<string>())) throw new IOException("请选择 Shadowsocks 加密方式。");
        node["name"] = name; node["server"] = server;
        // Pin outbound resolution to IPv4 without changing the host adapter.
        node["ip-version"] = "ipv4";
        return node;
    }

    public static JsonObject Build(JsonObject input, int port)
    {
        if (port < 1024 || port > 65535 || port is 7890 or 34010 or 34011)
            throw new IOException("本地端口需在 1024 到 65535 之间，且不能占用 7890、34010、34011。");
        var config = JsonNode.Parse("""
        {
          "mixed-port":17890,"bind-address":"127.0.0.1","allow-lan":false,
          "mode":"rule","ipv6":false,"log-level":"warning","external-controller":"",
          "tun":{"enable":false},"profile":{"store-selected":false,"store-fake-ip":false},
          "dns":{"enable":true,"listen":"127.0.0.153:53","ipv6":false,"enhanced-mode":"redir-host",
            "use-hosts":false,"use-system-hosts":false,"respect-rules":true,
            "default-nameserver":["1.1.1.1"],"proxy-server-nameserver":["system"],
            "nameserver":["https://1.1.1.1/dns-query#RegionExit"]},
          "rules":["MATCH,RegionExit"]
        }
        """)!.AsObject();
        config["mixed-port"] = port;
        if (!IsFailover(input))
        {
            config["proxies"] = new JsonArray(NormalizeNode(input, "RegionExit"));
            return config;
        }

        if (input["members"] is not JsonArray { Count: >= 2 and <= 5000 } members ||
            string.IsNullOrWhiteSpace(input["name"]?.GetValue<string>()))
            throw new IOException("自动故障切换组至少需要两个有效节点，并且必须有组名。");
        var proxies = new JsonArray();
        var names = new JsonArray();
        foreach (var member in members)
        {
            string name = $"RegionMember{proxies.Count + 1}";
            proxies.Add(NormalizeNode(member!.AsObject(), name));
            names.Add(JsonValue.Create(name));
        }
        config["proxies"] = proxies;
        config[GroupLabel] = input["name"]!.DeepClone();
        // Existing caches without original settings still work until the subscription is refreshed.
        var group = input["options"] is JsonObject supplied ? FallbackOptions(supplied) : JsonNode.Parse("""
            {"url":"https://www.cloudflare.com/cdn-cgi/trace","expected-status":"200","interval":60,"timeout":5000,"lazy":false}
            """)!.AsObject();
        group["name"] = "RegionExit"; group["type"] = "fallback"; group["proxies"] = names;
        config["proxy-groups"] = new JsonArray(group);
        return config;
    }

    public static async Task ValidateAndSave(JsonObject config, string path, string engine, bool save)
    {
        string folder = Path.GetDirectoryName(path)!;
        Directory.CreateDirectory(folder);
        string temporary = Path.Combine(folder, "validate-" + Guid.NewGuid().ToString("N") + ".json");
        try
        {
            await File.WriteAllTextAsync(temporary, config.ToJsonString(JsonOptions));
            var psi = new ProcessStartInfo(engine) { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true };
            foreach (string arg in new[] { "-t", "-d", folder, "-f", temporary }) psi.ArgumentList.Add(arg);
            using var process = Process.Start(psi) ?? throw new IOException("无法启动代理内核进行校验。");
            // Consume output, but never put server credentials into UI logs.
            var output = process.StandardOutput.ReadToEndAsync(); var error = process.StandardError.ReadToEndAsync();
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
            try { await process.WaitForExitAsync(timeout.Token); }
            catch (OperationCanceledException) { process.Kill(true); await process.WaitForExitAsync(); throw new IOException("配置校验超时，原配置保持不变。"); }
            await Task.WhenAll(output, error);
            if (process.ExitCode != 0) throw new IOException("代理内核未通过校验，请检查协议、必填项和高级选项。原配置保持不变。");
            if (save)
            {
                if (File.Exists(path)) File.Replace(temporary, path, path + ".bak");
                else File.Move(temporary, path);
            }
        }
        finally { if (File.Exists(temporary)) File.Delete(temporary); }
    }
}
