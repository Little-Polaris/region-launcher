using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;

// A pre-0.15.4 launch could leave an unpackaged directory shadowing the MSIX
// parent. Codex resolves the parent and then rejects a redirected exports child.
static class CodexArtifactRepair
{
    internal const string Family = "OpenAI.Codex_2p2nqsd0c76g0";
    internal const string Relative = @"Codex\web\Codex\artifact-sessions";
    internal const string BackupSuffix = ".regionlauncher-backup";

    [DllImport("kernel32.dll", ExactSpelling = true)]
    static extern int GetCurrentPackageFullName(ref uint length, IntPtr name);

    internal static void BeforeLaunch(Action<string> log)
    {
        try {
            // A packaged launcher may see the merged filesystem instead of the legacy tree.
            const int NoPackage = 15700;
            uint length = 0;
            if (GetCurrentPackageFullName(ref length, IntPtr.Zero) != NoPackage) {
                log("[ChatGPT] 无法确认普通目录视图，跳过演示文稿目录修复。");
                return;
            }
            var roaming = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
            var local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (!Path.IsPathFullyQualified(roaming) || !Path.IsPathFullyQualified(local)) return;
            var privateRoaming = Path.Combine(local, "Packages", Family, "LocalCache", "Roaming");
            var result = Repair(roaming, privateRoaming, IsRunning);
            if (result != null) log("[ChatGPT] " + result);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or Win32Exception
            or InvalidOperationException or System.Security.SecurityException) {
            log($"[ChatGPT] 跳过演示文稿目录修复：{ex.Message}");
        }
    }

    static bool IsRunning()
    {
        var processes = Process.GetProcessesByName("ChatGPT");
        foreach (var process in processes) process.Dispose();
        return processes.Length != 0;
    }

    // Reject junctions, symlinks and files throughout both paths. An access
    // error must not be interpreted as an absent directory.
    static bool PlainDirectory(string path)
    {
        for (DirectoryInfo? dir = new(path); dir != null; dir = dir.Parent) {
            var attributes = File.GetAttributes(dir.FullName);
            if ((attributes & (FileAttributes.Directory | FileAttributes.ReparsePoint)) != FileAttributes.Directory)
                return false;
        }
        return true;
    }

    static bool Absent(string path)
    {
        try { File.GetAttributes(path); return false; }
        catch (FileNotFoundException) { return true; }
        catch (DirectoryNotFoundException) { return true; }
    }

    static bool EmptyLegacy(string path)
    {
        if (!PlainDirectory(path)) return false;
        foreach (var child in Directory.EnumerateFileSystemEntries(path)) {
            if (!Path.GetFileName(child).Equals("store", StringComparison.OrdinalIgnoreCase) ||
                !PlainDirectory(child) || Directory.EnumerateFileSystemEntries(child).Any()) return false;
        }
        return true;
    }

    internal static string? Repair(string roaming, string privateRoaming, Func<bool> busy)
    {
        string legacy = Path.Combine(roaming, Relative);
        string package = Path.Combine(privateRoaming, Relative);
        string backup = legacy + BackupSuffix;
        if (Absent(legacy) || Absent(package)) return null;
        if (!EmptyLegacy(legacy) || !PlainDirectory(package))
            return "演示文稿目录含数据、链接或非预期条目，已保留原状。";

        // exports is created lazily on first use. Allow a known package store
        // even before then, so the first presentation can open successfully.
        string exports = Path.Combine(package, "exports");
        string marker = Absent(exports) ? Path.Combine(package, "store") : exports;
        if (Absent(marker) || !PlainDirectory(marker)) return "未确认演示文稿包目录，已跳过修复。";
        if (!Absent(backup)) return "旧演示文稿目录备份已存在，未覆盖，未移动目录。";
        if (busy()) return "ChatGPT 仍在运行，暂不处理旧演示文稿目录。";

        // Same-directory rename only. Never merge, delete or overwrite user data.
        Directory.Move(legacy, backup);
        try {
            if (!busy() && PlainDirectory(marker) && EmptyLegacy(backup) && Absent(legacy))
                return $"已备份旧的空演示文稿目录，检查通过：{backup}";
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or Win32Exception
            or InvalidOperationException or System.Security.SecurityException) {
            // Verification failed; attempt a non-replacing rollback below.
        }
        try {
            Directory.Move(backup, legacy);
            return "演示文稿目录复核未通过，已还原旧目录。";
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) {
            return $"演示文稿目录复核未通过，无法自动还原，未覆盖现有文件。备份：{backup}。{ex.Message}";
        }
    }
}
