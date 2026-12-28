static class CodexArtifactRepairTests
{
    public static void Run(string root)
    {
        var data = Directory.CreateDirectory(Path.Combine(root, "演示文稿 " + Guid.NewGuid().ToString("N"))).FullName;
        void Check(string name, Action<string, string> setup, bool move = false, bool running = false,
                   Action<string, string>? afterMove = null)
        {
            string roaming = Path.Combine(data, name, "Roaming");
            string privateRoaming = Path.Combine(data, name, "LocalCache", "Roaming");
            string old = Path.Combine(roaming, CodexArtifactRepair.Relative);
            string backup = old + CodexArtifactRepair.BackupSuffix;
            string package = Path.Combine(privateRoaming,
                CodexArtifactRepair.Relative);
            setup(old, package);
            var files = Directory.GetFiles(Path.Combine(data, name), "*", SearchOption.AllDirectories);
            var existed = Directory.Exists(old);
            var saved = Directory.Exists(backup);
            bool Busy()
            {
                if (Directory.Exists(backup)) afterMove?.Invoke(old, backup);
                return running;
            }
            var result = CodexArtifactRepair.Repair(roaming, privateRoaming, Busy);
            if (Directory.Exists(old) != (existed && (!move || name == "collision")) ||
                Directory.Exists(backup) != (saved || move) ||
                (move && name != "collision" && CodexArtifactRepair.Repair(roaming, privateRoaming, Busy) != null))
                throw new Exception($"Unexpected repair in {name}: {result}");
            foreach (var file in files)
                if (File.ReadAllText(file) != "keep") throw new Exception("Modified data: " + name);
            if (name == "rollback" && !File.Exists(Path.Combine(old, "race")))
                throw new Exception("Concurrent data not restored");
            if (name == "collision" && !(File.Exists(Path.Combine(old, "race")) && Directory.Exists(backup)))
                throw new Exception("Rollback replaced a concurrent directory");
            if (name == "collision" && result?.Contains("无法自动还原") != true)
                throw new Exception("Rollback failure not reported");
        }
        static void Both(string old, string package)
        {
            Directory.CreateDirectory(Path.Combine(old, "store"));
            Directory.CreateDirectory(Path.Combine(package, "exports"));
            File.WriteAllText(Path.Combine(package, "exports", "test.pptx"), "keep");
        }
        Check("split", Both, move: true);
        Check("first-open", (a, b) => {
            Directory.CreateDirectory(a);
            Directory.CreateDirectory(Path.Combine(b, "store"));
        }, move: true);
        Check("clean", (_, b) => Directory.CreateDirectory(Path.Combine(b, "exports")));
        Check("legacy-only", (a, _) => Directory.CreateDirectory(a));
        Check("unknown-package", (a, b) => { Directory.CreateDirectory(a); Directory.CreateDirectory(b); });
        Check("running", Both, running: true);
        Check("existing-backup", (a,b) => { Both(a,b); Directory.CreateDirectory(a + CodexArtifactRepair.BackupSuffix); });
        Check("hidden-file", (a,b) => {
            Both(a,b);
            var file = Path.Combine(a, "store", "private");
            File.WriteAllText(file, "keep");
            File.SetAttributes(file, FileAttributes.Hidden);
        });
        Check("legacy-exports", (a,b) => { Both(a,b); Directory.CreateDirectory(Path.Combine(a, "exports")); });
        Check("rollback", Both, afterMove: (_, backup) => File.WriteAllText(Path.Combine(backup, "race"), "keep"));
        Check("collision", Both, move: true, afterMove: (a, _) => {
            Directory.CreateDirectory(a);
            File.WriteAllText(Path.Combine(a, "race"), "keep");
        });
        Check("linked-store", (a,b) => {
            Directory.CreateDirectory(a);
            Directory.CreateDirectory(Path.Combine(b, "exports"));
            var target = Directory.CreateDirectory(Path.Combine(data, "junction-target")).FullName;
            var info = new System.Diagnostics.ProcessStartInfo("cmd.exe") { UseShellExecute = false, CreateNoWindow = true };
            foreach (string arg in new[] { "/d", "/c", "mklink", "/J", Path.Combine(a, "store"), target })
                info.ArgumentList.Add(arg);
            using var p = System.Diagnostics.Process.Start(info)!;
            p.WaitForExit();
            if (p.ExitCode != 0) throw new Exception("Junction fixture failed");
        });
        Console.WriteLine("PASS: Codex legacy directories, clean install, preservation, junctions, races and rollback");
    }
}
