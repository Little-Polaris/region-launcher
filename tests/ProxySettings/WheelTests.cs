using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text.Json.Nodes;
using System.Reflection;

static class WheelTests
{
    [DllImport("user32.dll")]
    static extern nint SendMessage(nint hwnd, int message, nint wParam, nint lParam);
    static void Check(bool ok, string error) { if (!ok) throw new Exception(error); }

    public static void Run()
    {
        string folder = Path.Combine(AppContext.BaseDirectory, "test-data", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(folder);
        var node = new JsonObject { ["type"] = "trojan", ["server"] = "example.com", ["port"] = 443, ["password"] = "fixture" };
        string config = Path.Combine(folder, "proxy.json");
        File.WriteAllText(config, ProxyConfiguration.Build(node, 17890).ToJsonString());
        var done = new TaskCompletionSource();
        IProgress<(int, int?)>? results = null;
        using var form = new ProxySwitchDialog(config, null, (_, progress, _) => { results = progress; return done.Task; });
        var list = (ListBox)typeof(ProxySwitchDialog).GetField("choices", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(form)!;
        int first = list.Items.Count;
        int preceding = list.Items.Cast<ProxySwitchDialog.Choice>().Count(c => c.Node != null);
        for (int i = 0; i < 300; i++) list.Items.Add(new ProxySwitchDialog.Choice($"US {i}", node));
        form.StartPosition = FormStartPosition.Manual; form.Location = new(-32000, -32000); form.ShowInTaskbar = false;
        form.Show(); Application.DoEvents();
        list.SelectedIndex = 2; list.TopIndex = 0;
        int changes = 0;
        list.SelectedIndexChanged += (_, _) => changes++;
        void Wheel(int delta) => SendMessage(list.Handle, 0x020a, (nint)(delta << 16), 0);
        int lines = SystemInformation.MouseWheelScrollLines;
        int step = lines < 0 ? list.ClientSize.Height / list.ItemHeight : lines;
        var watch = Stopwatch.StartNew();
        for (int i = 0; i < 20; i++) { Wheel(-120); list.Update(); }
        Console.WriteLine($"20 wheel messages: {watch.ElapsedMilliseconds} ms, top={list.TopIndex}, rows/notch={lines}");
        list.TopIndex = 60;
        watch.Restart();
        for (int i = 0; i < 160; i++) results!.Report((i, 80+i));
        Application.DoEvents();
        Console.WriteLine($"160 latency reports: {watch.ElapsedMilliseconds} ms, top={list.TopIndex}, selection events={changes}");
        Check(list.Items[first + 60] is ProxySwitchDialog.Choice { Measured: true, Pending: false } visible && visible.DelayMs == 140 + preceding, "Visible row lost its delay");
        done.SetResult(); Application.DoEvents();
        Check(list.TopIndex == 60 && changes == 0 && list.SelectedIndex == 2, "Latency updates disturbed scroll position or selection");
        Check(list.Items[200] is ProxySwitchDialog.Choice { Pending: false, Measured: false }, "Unreported rows still pending");
        if (step is > 0 and < 40) {
            Wheel(-60); Check(list.TopIndex == 60 + step / 2, "partial notch");
            Wheel(-60); Check(list.TopIndex == 60 + step, "accumulated notch");
            Wheel(-360); Wheel(240); Check(list.TopIndex == 60 + 2 * step, "burst and reversal");
            Wheel(-32000); Wheel(-32000);
            int last = list.TopIndex;
            Check(last > 200 && list.GetItemRectangle(list.Items.Count - 1).Bottom <= list.ClientSize.Height, "Last row is clipped");
            Wheel(120); Check(list.TopIndex == last - step, "lower bound retained momentum");
            list.TopIndex = 0; Wheel(120); Check(list.TopIndex == 0, "upper bound");
        }
        Check(list.SelectedIndex == 2 && changes == 0, "Wheel changed selection");
        form.Close();
        Console.WriteLine("PASS: native wheel and concurrent latency reports");
    }
}
