using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;
using Microsoft.Win32.SafeHandles;

static class ChatGptInstance
{
    const string Family = "OpenAI.Codex_2p2nqsd0c76g0";

    internal static Version? PackageVersion(string image)
    {
        if (!image.EndsWith(@"\app\ChatGPT.exe", StringComparison.OrdinalIgnoreCase)) return null;
        var directory = Directory.GetParent(image)?.Parent;
        if (directory == null || !string.Equals(directory.Parent?.Name, "WindowsApps", StringComparison.OrdinalIgnoreCase)) return null;
        var id = PackageExecutable.Parse(directory.Name);
        return id is { } p && p.Family.Equals(Family, StringComparison.OrdinalIgnoreCase) ? p.Version : null;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    static extern int GetPackageFullName(SafeProcessHandle process, ref uint length, StringBuilder name);
    [DllImport("advapi32.dll")]
    static extern bool OpenProcessToken(SafeProcessHandle process, uint access, out SafeAccessTokenHandle token);

    static bool Matches(Process process, string target, int session, SecurityIdentifier? user)
    {
        try {
            if (process.SessionId != session || process.HasExited || user == null) return false;
            uint size = 256;
            var full = new StringBuilder((int)size);
            if (GetPackageFullName(process.SafeHandle, ref size, full) != 0 ||
                !full.ToString().Equals(Directory.GetParent(target)!.Parent!.Name, StringComparison.OrdinalIgnoreCase) ||
                !target.Equals(process.MainModule?.FileName, StringComparison.OrdinalIgnoreCase) ||
                !OpenProcessToken(process.SafeHandle, 8, out var token)) return false;
            using (token)
            using (var identity = new WindowsIdentity(token.DangerousGetHandle()))
                return identity.User is { } sid && user.Equals(sid);
        }
        catch (Exception ex) when (ex is Win32Exception or InvalidOperationException or ArgumentException or
            UnauthorizedAccessException or System.Security.SecurityException) { return false; }
    }

    // Do not treat a renderer, a browser bridge, or an ambiguous group of roots as a close target.
    internal static int Root(int[] ids, Dictionary<int, int> parents)
    {
        var set = ids.ToHashSet();
        var roots = ids.Where(id => parents.TryGetValue(id, out var parent) && !set.Contains(parent)).ToArray();
        return roots.Length == 1 && ids.All(parents.ContainsKey) ? roots[0] : 0;
    }

    internal static Process? Find(string target)
    {
        if (PackageVersion(target) == null) return null;
        using var self = Process.GetCurrentProcess();
        using var identity = WindowsIdentity.GetCurrent();
        var processes = Process.GetProcessesByName("ChatGPT");
        Process? result = null;
        try {
            var matches = processes.Where(p => Matches(p, target, self.SessionId, identity.User)).ToArray();
            if (matches.Length == 0) return null;
            int root = Root(matches.Select(p => p.Id).ToArray(), RunningApplications.ParentMap());
            result = matches.FirstOrDefault(p => p.Id == root && !p.HasExited);
            return result;
        }
        finally { foreach (var p in processes) if (p != result) p.Dispose(); }
    }

    internal static async Task<bool> RequestCloseAsync(Process process, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        try {
            if (process.HasExited) return true;
            if (!process.CloseMainWindow()) return process.HasExited;
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token);
            timeout.CancelAfter(TimeSpan.FromSeconds(5));
            await process.WaitForExitAsync(timeout.Token);
            return true;
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested) { return process.HasExited; }
        catch (Exception ex) when (ex is Win32Exception or InvalidOperationException) { return process.HasExited; }
    }
}
