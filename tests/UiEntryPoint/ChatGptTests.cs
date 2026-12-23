using System.Diagnostics;
using System.Reflection;

static class ChatGptTests
{
    public static void Run(Assembly assembly)
    {
        var type = assembly.GetType("ChatGptInstance")!;
        const BindingFlags flags = BindingFlags.NonPublic | BindingFlags.Static;
        Version Package(string path) => (Version)type.GetMethod("PackageVersion", flags)!.Invoke(null, [path]);
        const string target = @"C:\Program Files\WindowsApps\OpenAI.Codex_26.1218.5643.0_x64__2p2nqsd0c76g0\app\ChatGPT.exe";
        if (Package(target) != new Version(26, 1218, 5643, 0) ||
            Package(target.Replace("WindowsApps", "Downloads")) != null ||
            Package(target.Replace("ChatGPT.exe", "extension-host.exe")) != null ||
            Package(target.Replace("2p2nqsd0c76g0", "123456789abcd")) != null)
            throw new Exception("Incorrect ChatGPT package recognition");

        int Root(int[] ids, Dictionary<int,int> parents) => (int)type.GetMethod("Root", flags)!.Invoke(null, [ids, parents])!;
        var tree = new Dictionary<int,int> { [1208] = 12580, [18144] = 1208, [18700] = 18144, [7392] = 41476 };
        if (Root([18700, 1208, 18144], tree) != 1208 || Root([1208, 7392], tree) != 0 || Root([1208, 999], tree) != 0)
            throw new Exception("Unsafe ChatGPT process selection");

        using var window = Process.Start(new ProcessStartInfo(Environment.ProcessPath!, "--running-window") {
            UseShellExecute = false, CreateNoWindow = true })!;
        try {
            if (!SpinWait.SpinUntil(() => { window.Refresh(); return window.MainWindowHandle != IntPtr.Zero; }, 10000))
                throw new Exception("Test window did not open");
            var request = type.GetMethod("RequestCloseAsync", flags)!;
            bool Close(CancellationToken token) => Task.Run(async () =>
                await (Task<bool>)request.Invoke(null, [window, token])!).GetAwaiter().GetResult();
            try { Close(new CancellationToken(true)); throw new Exception("Cancellation ignored"); }
            catch (OperationCanceledException) { }
            if (window.HasExited || !Close(CancellationToken.None) || !window.HasExited)
                throw new Exception("Graceful window close failed");
        }
        finally { if (!window.HasExited) window.Kill(); }
        Console.WriteLine("PASS: ChatGPT package, process tree, ambiguous roots, cancellation and graceful close");
    }
}
