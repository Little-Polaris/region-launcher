using System.Net;
using System.Net.Sockets;
using System.Text.Json.Nodes;

// Run separately with an idle private DNS listener. Uses a disposable copy of
// Mihomo and documentation-only IPs. No Windows network service is required.
static class NodeRestartTests
{
    static void Check(bool condition, string message)
    {
        if (!condition) throw new Exception(message);
    }

    public static async Task Run(string engine, string folder)
    {
        Directory.CreateDirectory(Path.Combine(folder, "proxy"));
        File.Copy(engine, Path.Combine(folder, "proxy", "mihomo.exe"), true);
        string path = Path.Combine(folder, "proxy.json");
        DedicatedProxy Open() => new(bin: folder, configPath: path);
        JsonObject Node(int i) => new() { ["name"] = $"node-{i}", ["type"] = "trojan",
            ["server"] = $"192.0.2.{i}", ["port"] = 443, ["password"] = "fixture" };
        var group = new JsonObject { ["name"] = "automatic", ["type"] = "fallback",
            ["members"] = new JsonArray(Node(1), Node(2)), ["options"] = new JsonObject() };
        var source = Guid.NewGuid();
        using var port = new TcpListener(IPAddress.Loopback, 0);
        port.Start();
        int local = ((IPEndPoint)port.LocalEndpoint).Port;
        port.Stop();

        async Task CheckRuntime(int i, string expected)
        {
            var runtime = JsonNode.Parse(File.ReadAllText(Directory.GetFiles(folder, "runtime-*.json")
                .Single(x => !Path.GetFileName(x).StartsWith("runtime-node-"))))!;
            Check(runtime["region-launcher-selection"] == null, "Selection leaked into runtime config");
            using var client = new HttpClient(new HttpClientHandler { UseProxy = false })
                { BaseAddress = new Uri("http://" + runtime["external-controller"]!.GetValue<string>()) };
            client.DefaultRequestHeaders.Authorization = new("Bearer", runtime["secret"]!.GetValue<string>());
            var active = JsonNode.Parse(await client.GetStringAsync("/proxies/RegionExit"))!;
            Check(active["now"]!.GetValue<string>() == expected, "Wrong live selector");
            if (expected == "RegionManual")
            {
                string provider = Directory.GetFiles(folder, "runtime-node-*.json").Single();
                var entry = JsonNode.Parse(File.ReadAllText(provider))!["proxies"]![0]!;
                Check(entry["server"]!.GetValue<string>() == $"192.0.2.{i}", "Wrong provider endpoint");
            }
        }

        foreach (bool auto in new[] { false, true })
        {
            var original = ProxyConfiguration.Build(auto ? group : Node(1), local);
            File.WriteAllText(path, original.ToJsonString());
            using (var proxy = Open())
            {
                await proxy.SwitchNodeAsync(Node(3), default, source);
                await proxy.EnsureStarted();
                await CheckRuntime(3, "RegionManual");
            }
            using (var restarted = Open())
            {
                var selected = await restarted.CurrentNodeAsync(default);
                Check(selected?["name"]?.GetValue<string>() == "node-3" && restarted.SelectedSource == source &&
                    restarted.Port == local && !restarted.UsesFailover, "Restart lost the selection");
                await restarted.EnsureStarted();
                await CheckRuntime(3, "RegionManual");
                string last = File.ReadAllText(path);
                using (File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read))
                {
                    try { await restarted.SwitchNodeAsync(Node(4), default); throw new Exception("Locked save accepted"); }
                    catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { }
                }
                Check(File.ReadAllText(path) == last && !Directory.EnumerateFiles(folder, "*.tmp").Any(), "Failed save changed profile");
                await CheckRuntime(3, "RegionManual");
                await restarted.SwitchNodeAsync(auto ? null : Node(4), default);
                await restarted.ReconnectAsync(default);
            }
            using (var again = Open())
            {
                Check(again.UsesFailover == auto, "Wrong selection mode");
                if (auto) Check(JsonNode.DeepEquals(JsonNode.Parse(File.ReadAllText(path)), original), "Fallback group changed");
                else Check(again.SelectedSource == Guid.Empty, "Imported file retained previous source");
                await again.EnsureStarted();
                await CheckRuntime(4, auto ? "RegionAutomatic" : "RegionManual");
            }
        }
        Console.WriteLine("PASS: six real core starts, manual and automatic modes, source, port, failed-save rollback and reconnect");
    }
}
