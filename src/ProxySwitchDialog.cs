using System.Text.Json.Nodes;

sealed class ProxySwitchDialog : Form
{
    internal sealed record Choice(string Name, JsonObject? Node, bool IsCurrent = false)
    {
        public int? DelayMs { get; set; }
        public bool Measured { get; set; }
        public bool Pending { get; set; }
        public override string ToString() => Name;
    }

    // Right-hand tags: delay (green fast, amber slow, red very slow or unreachable), then "当前" for the node in use.
    static IEnumerable<(string, Color)> Tags(Choice choice)
    {
        if (choice.Pending) yield return ("测速中…", HomeTheme.Subtle);
        else if (choice.Measured)
            yield return choice.DelayMs is int ms
                ? ($"{ms} ms", ms < 300 ? HomeTheme.Success : ms < 800 ? HomeTheme.Warning : HomeTheme.Danger)
                : ("不可用", HomeTheme.Danger);
        if (choice.IsCurrent) yield return ("当前", HomeTheme.Accent);
    }

    internal static JsonObject NormalizedNode(JsonObject node)
    {
        var normalized = (JsonObject)ProxyConfiguration.Build(node, 17890)["proxies"]![0]!.DeepClone();
        return normalized;
    }
    internal static bool SameNode(JsonObject? left, JsonObject? right) =>
        left == null || right == null ? left == right : JsonNode.DeepEquals(NormalizedNode(left), NormalizedNode(right));

    readonly ModernList choices = new() { Dock = DockStyle.Fill, AccessibleName = "可切换的节点", EmptyText = "没有可切换的节点", EmptyHint = "可从文件添加，或在订阅管理中获取" };
    readonly AntdUI.Select sources = HomeTheme.Select();
    readonly Label status = HomeTheme.Hint("");
    readonly AntdUI.Button apply = HomeTheme.Action("立即切换", AntdUI.TTypeMini.Primary, "SwapOutlined");
    public JsonObject? SelectedNode => (choices.SelectedItem as Choice)?.Node;
    public Guid? SelectedSource => SelectedNode != null ? (sources.SelectedValue as SavedSubscription)?.Id : null;
    public string SelectedName => (choices.SelectedItem as Choice)?.Name ?? "";

    public ProxySwitchDialog(string configPath, JsonObject? active = null,
        Func<IReadOnlyList<JsonObject>, IProgress<(int Index, int? DelayMs)>, CancellationToken, Task>? measure = null, Guid? activeSource = null)
    {
        HomeTheme.Dialog(this, "切换节点", new(620, 500), new(540, 400));
        MinimizeBox = MaximizeBox = false;
        apply.Enabled = false; apply.DialogResult = DialogResult.OK;
        var layout = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new(20, 18, 20, 4), ColumnCount = 1, RowCount = 4 };
        layout.RowStyles.Add(new(SizeType.AutoSize)); layout.RowStyles.Add(new(SizeType.AutoSize));
        layout.RowStyles.Add(new(SizeType.Percent, 100)); layout.RowStyles.Add(new(SizeType.AutoSize));
        var intro = new AntdUI.Alert { Text = "切换会关闭本环境的旧连接，正在运行的程序可重新连接。", Icon = AntdUI.TType.Info,
            Dock = DockStyle.Fill, Radius = 8, Margin = new(3, 0, 3, 8), Height = LogicalToDeviceUnits(40) };
        layout.Controls.Add(intro, 0, 0);
        sources.AccessibleName = "选择订阅来源"; sources.PrefixSvg = "CloudOutlined";
        layout.Controls.Add(sources, 0, 1);
        var frame = new LogFrame(3, 6) { Dock = DockStyle.Fill, Fill = HomeTheme.Surface, Margin = Padding.Empty };
        frame.Controls.Add(choices);
        layout.Controls.Add(frame, 0, 2);
        layout.Controls.Add(status, 0, 3);
        var import = HomeTheme.Action("从文件添加…", AntdUI.TTypeMini.Default, "FileAddOutlined");
        var cancel = HomeTheme.Action("取消"); cancel.DialogResult = DialogResult.Cancel;
        var latency = HomeTheme.Action("测延迟", AntdUI.TTypeMini.Default, "ThunderboltOutlined"); latency.Enabled = measure != null;
        choices.Tags = item => item is Choice choice ? Tags(choice) : null;
        CancellationTokenSource? measuring = null;
        var measured = new Dictionary<string, int?>();
        var buttons = HomeTheme.Footer(cancel, apply, import, latency); buttons.Dock = DockStyle.Bottom;
        Controls.Add(layout); Controls.Add(buttons);
        AcceptButton = apply; CancelButton = cancel;
        choices.SelectedIndexChanged += (_, _) => apply.Enabled = choices.SelectedItem is Choice { IsCurrent: false };

        string text = File.ReadAllText(configPath);
        var saved = ProxyConfiguration.ReadNode(text, out _);
        var config = JsonNode.Parse(text)!.AsObject();
        bool automatic = ProxyConfiguration.IsFailover(saved);
        var manual = ProxyConfiguration.SelectedNode(config);
        active ??= manual ?? (automatic ? null : saved);
        activeSource ??= ProxyConfiguration.SelectedSource(config);
        void AddChoice(Choice entry)
        {
            bool current = SameNode(entry.Node, active);
            int? delay = null;
            bool hasDelay = entry.Node != null && measured.TryGetValue(entry.Node.ToJsonString(), out delay);
            choices.Items.Add(entry with { IsCurrent = current, Measured = hasDelay, DelayMs = delay });
        }
        var fromFile = new List<SubscriptionNode>();
        var library = new SubscriptionLibrary(Path.GetDirectoryName(configPath)!);
        bool unreadable = false;
        try { library.Load(); } catch { unreadable = true; }
        sources.Items.Add("当前配置和文件导入");
        sources.Items.AddRange(library.Items.Cast<object>().ToArray());

        void Populate()
        {
            choices.BeginUpdate();
            choices.Items.Clear();
            if (automatic && manual != null)
                AddChoice(new Choice($"切换到自动组 · {saved["name"]}", null));
            try
            {
                var source = sources.SelectedValue as SavedSubscription;
                var entries = source?.ReadNodes().Nodes ?? fromFile;
                if (source == null && automatic)
                    entries = entries.Concat(Subscription.Parse(saved["members"]!.ToJsonString(), cached: true).Nodes).ToList();
                foreach (var entry in entries.Where(entry => !ProxyConfiguration.IsFailover(entry.Node))
                    .DistinctBy(entry => entry.Node.ToJsonString()))
                    AddChoice(new Choice(entry.ToString(), entry.Node));
                if (active != null && !choices.Items.Cast<Choice>().Any(c => c.IsCurrent))
                    AddChoice(new Choice($"当前节点 · {active["name"] ?? active["type"]}", active));
                status.Text = unreadable ? "订阅缓存无法读取，可以从本地文件选择。" :
                    "运行中可切换固定节点；要启用其他自动组，请在独立代理配置中保存。";
            }
            catch { status.Text = "该订阅的缓存无法读取，请在订阅管理中重新获取。"; }
            finally {
                choices.SelectedIndex = choices.Items.Cast<Choice>().ToList().FindIndex(choice => choice.IsCurrent);
                choices.EndUpdate();
            }
        }
        var last = activeSource == Guid.Empty ? null :
            library.Items.FirstOrDefault(x => x.Id == activeSource) ?? library.Items.FirstOrDefault(x => x.Id == library.LastUsed);
        sources.SelectedIndex = last == null ? 0 : sources.Items.IndexOf(last);
        Populate();

        void CancelMeasurement()
        {
            var previous = measuring;
            measuring = null;
            previous?.Cancel();
        }
        async Task ReloadAsync()
        {
            CancelMeasurement();
            latency.Loading = false;
            latency.Enabled = measure != null;
            Populate();
            await MeasureAsync();
        }
        sources.SelectedIndexChanged += async (_, _) => await ReloadAsync();
        FormClosing += (_, _) => CancelMeasurement();
        async Task MeasureAsync()
        {
            if (measure == null || measuring != null) return;
            var rows = choices.Items.Cast<Choice>().Select((choice, index) => (Choice: choice, Index: index)).Where(row => row.Choice.Node != null).ToArray();
            if (rows.Length == 0) return;
            using var tokenSource = new CancellationTokenSource();
            measuring = tokenSource;
            latency.Enabled = false;
            latency.Loading = true;
            status.Text = "正在测量当前列表的节点…";
            foreach (var row in rows) row.Choice.Pending = true;
            choices.Invalidate();
            try {
                var progress = new Progress<(int Index, int? DelayMs)>(result => {
                    if (IsDisposed || tokenSource.IsCancellationRequested) return;
                    var row = rows[result.Index];
                    measured[row.Choice.Node!.ToJsonString()] = result.DelayMs;
                    // Keep the native list item and selection intact while scrolling.
                    row.Choice.Measured = true;
                    row.Choice.DelayMs = result.DelayMs;
                    row.Choice.Pending = false;
                    choices.InvalidateRow(row.Index);
                });
                await measure(rows.Select(row => row.Choice.Node!).ToArray(), progress, tokenSource.Token);
                if (!IsDisposed && measuring == tokenSource) status.Text = "节点测速完成。";
            } catch (OperationCanceledException) when (tokenSource.IsCancellationRequested) { }
            catch { if (!IsDisposed && measuring == tokenSource) status.Text = "无法启动测速，请重试。"; }
            finally {
                if (!IsDisposed && measuring == tokenSource) {
                    measuring = null;
                    // Rows a cancelled or failed run never reached go back to their previous state.
                    foreach (var row in rows) row.Choice.Pending = false;
                    choices.Invalidate();
                    latency.Loading = false;
                    latency.Enabled = true;
                    apply.Enabled = choices.SelectedItem is Choice { IsCurrent: false };
                }
            }
        }
        Shown += async (_, _) => await MeasureAsync();
        latency.Click += async (_, _) => await MeasureAsync();

        import.Click += async (_, _) =>
        {
            using var dialog = new OpenFileDialog { Filter = "订阅或节点 (*.yaml;*.yml;*.json;*.txt)|*.yaml;*.yml;*.json;*.txt|所有文件 (*.*)|*.*" };
            if (dialog.ShowDialog(this) != DialogResult.OK) return;
            try
            {
                if (new FileInfo(dialog.FileName).Length > Subscription.MaxBytes) throw new IOException("订阅文件不能超过 4 MB。");
                fromFile.AddRange(Subscription.Parse(File.ReadAllText(dialog.FileName)).Nodes);
                if (sources.SelectedIndex != 0) sources.SelectedIndex = 0; else await ReloadAsync();
            }
            catch (IOException ex) { status.Text = ex.Message; }
            catch (Exception) { status.Text = "无法读取节点文件。"; }
        };
    }
}
