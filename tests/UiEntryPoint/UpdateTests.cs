using System.Reflection;
using System.Security.Cryptography;
using System.Windows.Forms;

static class UpdateTests
{
    public static void Run(Assembly assembly, Form owner)
    {
        foreach (var method in new[] { "ConfirmInstall", "ConfirmRestart" })
            Decisions(assembly.GetType("MessageDialog")!.GetMethod(method, BindingFlags.Static | BindingFlags.NonPublic)!, owner);
        Task.Run(() => CacheAsync(assembly)).GetAwaiter().GetResult();
        Console.WriteLine("PASS: install and ChatGPT restart require explicit approval, verified cache reused, changed files rejected");
    }

    static void Decisions(MethodInfo confirm, Form owner)
    {
        foreach (var action in new[] { "close", "default", "install" }) {
            Exception failure = null;
            owner.BeginInvoke(() => {
                var dialog = owner.OwnedForms.Single(f => f.Modal);
                try {
                    if (dialog.AcceptButton != dialog.CancelButton || dialog.CancelButton.DialogResult != DialogResult.Cancel ||
                        dialog.ActiveControl != dialog.CancelButton)
                        throw new Exception("Unsafe confirmation default");
                    if (action == "close") dialog.Close();
                    else if (action == "default") dialog.AcceptButton.PerformClick();
                    else FindInstall(dialog).PerformClick();
                } catch (Exception ex) { failure = ex; dialog.Close(); }
            });
            var approved = (bool)confirm.Invoke(null, [owner, confirm.Name == "ConfirmInstall" ? new Version(1, 0) : true])!;
            if (failure != null) throw failure;
            if (approved != (action == "install")) throw new Exception("Unexpected confirmation decision");
        }
    }

    static IButtonControl FindInstall(Control parent) => Descendants(parent).OfType<IButtonControl>().Single(b => b.DialogResult == DialogResult.Yes);
    static IEnumerable<Control> Descendants(Control parent) => parent.Controls.Cast<Control>().SelectMany(child => Descendants(child).Prepend(child));

    sealed class Assets(string name) : HttpMessageHandler
    {
        public int Downloads;
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            byte[] data = [1, 2, 3];
            HttpContent content;
            if (request.RequestUri!.AbsolutePath == "/sums")
                content = new StringContent($"{Convert.ToHexString(SHA256.HashData(data))}  {name}");
            else { Downloads++; content = new ByteArrayContent(data); }
            return Task.FromResult(new HttpResponseMessage(System.Net.HttpStatusCode.OK) { Content = content });
        }
    }

    static async Task CacheAsync(Assembly assembly)
    {
        var name = $"test-{Guid.NewGuid():N}.bin";
        var path = Path.Combine(Path.GetTempPath(), "RegionLauncherUpdate", name);
        var info = Activator.CreateInstance(assembly.GetType("UpdateInfo")!, new Version(1, 0), "", "", "",
            "https://example.invalid/setup", "https://example.invalid/sums", name);
        var updater = assembly.GetType("Updater")!;
        var handler = new Assets(name);
        using var http = new HttpClient(handler);
        async Task<object> Download() {
            var task = (Task)updater.GetMethod("DownloadAsync")!.Invoke(null, [http, info, new Progress<double>(), CancellationToken.None])!;
            await task;
            return task.GetType().GetProperty("Result")!.GetValue(task)!;
        }
        try {
            await Download();
            var setup = await Download();
            if (handler.Downloads != 1) throw new Exception("Deferred package downloaded twice");
            File.WriteAllText(path, "changed");
            try {
                await (Task)updater.GetMethod("StartInstallerAsync")!.Invoke(null, [setup, "", CancellationToken.None])!;
                throw new Exception("Changed package accepted");
            } catch (IOException ex) when (ex.Message.Contains("发生变化")) { }
            await Download();
            if (handler.Downloads != 2) throw new Exception("Changed cache reused");
        } finally { File.Delete(path); File.Delete(path + ".part"); }
    }
}
