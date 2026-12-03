// 창 바깥의 작은 화면들: 시작 화면(준비·켜는 중·끄는 중·오류) · 창 구성 요소가 없을 때의 대신 창 · 색 · 창 상태 기억.
// 색은 화면(web/css/style.css)의 토큰과 같은 값을 쓴다(차콜 다크 기본 / 밝은 화면).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Text;
using System.Windows.Forms;

sealed class Palette
{
    public Color Back, Border, Ink, Muted, Accent, Fail, Button;
    public bool Dark;

    public static Palette Of(bool dark)
    {
        var p = new Palette();
        p.Dark = dark;
        if (dark)
        {
            p.Back = Hex(0x1b1e25); p.Border = Hex(0x2b2f38); p.Ink = Hex(0xe9ebef); p.Muted = Hex(0x9aa1ad);
            p.Accent = Hex(0x0f9d8f); p.Fail = Hex(0xf87171); p.Button = Hex(0x262a33);
        }
        else
        {
            p.Back = Hex(0xffffff); p.Border = Hex(0xe3e5ea); p.Ink = Hex(0x171a21); p.Muted = Hex(0x5b6270);
            p.Accent = Hex(0x0d9488); p.Fail = Hex(0xc8242b); p.Button = Hex(0xeff1f4);
        }
        return p;
    }

    static Color Hex(int rgb) { return Color.FromArgb((rgb >> 16) & 0xff, (rgb >> 8) & 0xff, rgb & 0xff); }

    public static Font Font(float size, FontStyle style)
    {
        return new Font("Malgun Gothic", size, style, GraphicsUnit.Point);
    }
}

/// <summary>창 상태(크기·위치·최대화·화면 밝기·바탕색)를 자료 폴더\data\window\state.txt 에 기억한다.</summary>
sealed class WindowMemory
{
    readonly string path;
    public bool Dark = true;
    public Color Back = Color.FromArgb(0x12, 0x14, 0x19);
    public Rectangle Bounds = Rectangle.Empty;
    public bool Maximized;

    public WindowMemory(string home)
    {
        path = Path.Combine(home, "data", "window", "state.txt");
        try
        {
            if (!File.Exists(path)) return;
            foreach (string line in File.ReadAllLines(path, Encoding.UTF8))
            {
                int eq = line.IndexOf('=');
                if (eq < 0) continue;
                string k = line.Substring(0, eq).Trim(), v = line.Substring(eq + 1).Trim();
                if (k == "dark") Dark = v != "0";
                else if (k == "back") Back = ColorTranslator.FromHtml(v);
                else if (k == "max") Maximized = v == "1";
                else if (k == "bounds")
                {
                    string[] n = v.Split(',');
                    if (n.Length == 4) Bounds = new Rectangle(int.Parse(n[0]), int.Parse(n[1]), int.Parse(n[2]), int.Parse(n[3]));
                }
            }
        }
        catch (Exception) { }  // 읽지 못하면 기본값
    }

    public void Save()
    {
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            var lines = new List<string>();
            lines.Add("dark=" + (Dark ? "1" : "0"));
            lines.Add("back=" + ColorTranslator.ToHtml(Back));
            lines.Add("max=" + (Maximized ? "1" : "0"));
            if (!Bounds.IsEmpty) lines.Add("bounds=" + Bounds.X + "," + Bounds.Y + "," + Bounds.Width + "," + Bounds.Height);
            File.WriteAllLines(path, lines.ToArray(), new UTF8Encoding(false));
        }
        catch (Exception) { }
    }

    /// <summary>기억한 위치가 지금 화면 안에 보이는지(모니터를 뺐으면 가운데로).</summary>
    public bool Visible()
    {
        if (Bounds.Width < 300 || Bounds.Height < 200) return false;
        foreach (Screen s in Screen.AllScreens)
            if (s.WorkingArea.IntersectsWith(new Rectangle(Bounds.X + 40, Bounds.Y + 10, Math.Max(1, Bounds.Width - 80), 40))) return true;
        return false;
    }
}

/// <summary>얇은 진행 막대(값을 모르면 오가는 조각).</summary>
sealed class Bar : Control
{
    int value = -1, phase;
    readonly Timer timer = new Timer();
    public Color Track, Fill;

    public Bar()
    {
        SetStyle(ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.UserPaint | ControlStyles.ResizeRedraw, true);
        timer.Interval = 30;
        timer.Tick += delegate { phase = (phase + 3) % 200; Invalidate(); };
        timer.Start();
    }

    /// <summary>0~100, 모르면 -1.</summary>
    public int Value
    {
        get { return value; }
        set { this.value = value; timer.Enabled = value < 0; Invalidate(); }
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        using (var b = new SolidBrush(Track)) Fill_(g, b, 0, Width);
        using (var b = new SolidBrush(Fill))
        {
            if (value >= 0) Fill_(g, b, 0, Width * Math.Min(100, value) / 100);
            else
            {
                int w = Width / 3, x = (Width + w) * phase / 200 - w;
                Fill_(g, b, Math.Max(0, x), Math.Min(Width, x + w) - Math.Max(0, x));
            }
        }
    }

    void Fill_(Graphics g, Brush b, int x, int w)
    {
        if (w <= 0) return;
        int r = Height;
        using (var path = new GraphicsPath())
        {
            path.AddArc(x, 0, r, r, 90, 180);
            path.AddArc(x + Math.Max(0, w - r), 0, r, r, 270, 180);
            path.CloseFigure();
            g.FillPath(b, path);
        }
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) timer.Dispose();
        base.Dispose(disposing);
    }
}

/// <summary>시작 화면: 처음 준비 · 켜는 중 · 다시 시작 · 끄는 중 · 오류(기록과 함께).</summary>
sealed class Splash : Form
{
    readonly Palette pal;
    readonly float k;
    readonly Label status, detail;
    readonly Bar bar;
    readonly TextBox log;
    readonly FlowLayoutPanel buttons;
    string logPath;
    public event EventHandler RetryRequested;

    public Splash(Palette pal, Icon icon, Image markImage)
    {
        this.pal = pal;
        using (Graphics g = CreateGraphics()) k = g.DpiX / 96f;
        AutoScaleMode = AutoScaleMode.None;
        FormBorderStyle = FormBorderStyle.None;
        StartPosition = FormStartPosition.CenterScreen;
        ShowInTaskbar = true;
        Text = "Baton-less";
        Icon = icon;
        BackColor = pal.Border;  // 1px 테두리: 바탕색 판을 한 칸 안쪽에 깐다
        ForeColor = pal.Ink;
        ClientSize = new Size(S(460), S(236));
        Padding = new Padding(1);
        var body = new Panel();
        body.Dock = DockStyle.Fill;
        body.BackColor = pal.Back;
        Controls.Add(body);
        var mark = new PictureBox();
        mark.SizeMode = PictureBoxSizeMode.Zoom;
        mark.Location = new Point(S(32), S(34));
        mark.Size = new Size(S(48), S(48));
        mark.Image = markImage;  // Icon.ToBitmap 은 PNG 로 담긴 아이콘 칸에서 죽는다 — 따로 넣은 그림을 쓴다

        var title = new Label();
        title.Text = "Baton-less";
        title.Font = Palette.Font(17f, FontStyle.Bold);
        title.AutoSize = true;
        title.Location = new Point(S(92), S(34));
        var sub = new Label();
        sub.Text = "업무 인수인계 도우미";
        sub.Font = Palette.Font(9.5f, FontStyle.Regular);
        sub.ForeColor = pal.Muted;
        sub.AutoSize = true;
        sub.Location = new Point(S(94), S(68));
        status = new Label();
        status.Font = Palette.Font(10.5f, FontStyle.Regular);
        status.AutoSize = false;
        status.Location = new Point(S(32), S(118));
        status.Size = new Size(S(396), S(24));
        detail = new Label();
        detail.Font = Palette.Font(9f, FontStyle.Regular);
        detail.ForeColor = pal.Muted;
        detail.AutoSize = false;
        detail.Location = new Point(S(32), S(144));
        detail.Size = new Size(S(396), S(40));
        bar = new Bar();
        bar.Track = pal.Border;
        bar.Fill = pal.Accent;
        bar.Location = new Point(S(32), S(198));
        bar.Size = new Size(S(396), Math.Max(3, S(4)));
        log = new TextBox();
        log.Multiline = true;
        log.ReadOnly = true;
        log.ScrollBars = ScrollBars.Vertical;
        log.BorderStyle = BorderStyle.None;
        log.BackColor = pal.Button;
        log.ForeColor = pal.Muted;
        log.Font = new Font("Consolas", 8.5f);
        log.Location = new Point(S(32), S(190));
        log.Size = new Size(S(396), S(150));
        log.Visible = false;
        buttons = new FlowLayoutPanel();
        buttons.FlowDirection = FlowDirection.RightToLeft;
        buttons.Location = new Point(S(32), S(352));
        buttons.Size = new Size(S(396), S(40));
        buttons.Visible = false;
        body.Controls.AddRange(new Control[] { mark, title, sub, status, detail, bar, log, buttons });
        SetStatus("켜는 중입니다…", "");
        // 테두리 없는 창도 끌어서 옮길 수 있게
        MouseDown += Drag;
        foreach (Control c in new Control[] { body, mark, title, sub, status, detail }) c.MouseDown += Drag;
    }

    int S(int v) { return (int)Math.Round(v * k); }

    void Drag(object sender, MouseEventArgs e)
    {
        if (e.Button != MouseButtons.Left) return;
        Capture = false;
        Message m = Message.Create(Handle, 0xA1, (IntPtr)2, IntPtr.Zero);  // WM_NCLBUTTONDOWN, HTCAPTION
        WndProc(ref m);
    }

    void Ui(Action a)
    {
        if (IsDisposed) return;
        if (InvokeRequired) { try { BeginInvoke(a); } catch (InvalidOperationException) { } }
        else a();
    }

    public void SetStatus(string text, string more)
    {
        Ui(delegate { status.Text = text; status.ForeColor = pal.Ink; detail.Text = more ?? ""; });
    }

    public void SetPercent(int p)
    {
        Ui(delegate { bar.Value = p; });
    }

    /// <summary>오류: 무엇이 잘못됐는지 · 기록 끝부분 · [기록 열기] [다시 시도] [닫기].</summary>
    public void ShowError(string message, string more, string tail, string logFile)
    {
        Ui(delegate
        {
            logPath = logFile;
            status.Text = message;
            status.ForeColor = pal.Fail;
            detail.Text = more ?? "";
            bar.Visible = false;
            log.Text = tail ?? "";
            log.Visible = !string.IsNullOrEmpty(tail);
            buttons.Controls.Clear();
            buttons.Controls.Add(MakeButton("닫기", delegate { Close(); }));
            if (RetryRequested != null) buttons.Controls.Add(MakeButton("다시 시도", delegate { RetryRequested(this, EventArgs.Empty); }));
            if (!string.IsNullOrEmpty(logPath) && File.Exists(logPath))
                buttons.Controls.Add(MakeButton("기록 열기", delegate { Open(logPath); }));
            buttons.Location = new Point(S(32), (log.Visible ? log.Bottom : detail.Bottom) + S(14));
            buttons.Visible = true;
            ClientSize = new Size(ClientSize.Width, buttons.Bottom + S(18));
            CenterToScreen();
            Activate();
            Invalidate();
        });
    }

    /// <summary>오류 뒤 다시 시도: 진행 화면으로 되돌린다.</summary>
    public void Reset()
    {
        Ui(delegate
        {
            log.Visible = false;
            buttons.Visible = false;
            bar.Visible = true;
            ClientSize = new Size(S(460), S(236));
            CenterToScreen();
        });
    }

    Button MakeButton(string text, EventHandler click)
    {
        var b = new Button();
        b.Text = text;
        b.Font = Palette.Font(9.5f, FontStyle.Regular);
        b.FlatStyle = FlatStyle.Flat;
        b.FlatAppearance.BorderColor = pal.Border;
        b.BackColor = pal.Button;
        b.ForeColor = pal.Ink;
        b.AutoSize = true;
        b.Padding = new Padding(S(8), S(2), S(8), S(2));
        b.Margin = new Padding(S(8), 0, 0, 0);
        b.Click += click;
        return b;
    }

    public static void Open(string path)
    {
        try { Process.Start(new ProcessStartInfo(path) { UseShellExecute = true }); } catch (Exception) { }
    }
}

/// <summary>창 구성 요소(WebView2)가 없는 PC: 기본 브라우저로 열고, 이 작은 창을 닫으면 끈다.</summary>
sealed class FallbackWindow : Form
{
    public FallbackWindow(Palette pal, Icon icon, string url)
    {
        float k;
        using (Graphics g = CreateGraphics()) k = g.DpiX / 96f;
        Func<int, int> S = delegate(int v) { return (int)Math.Round(v * k); };
        Text = "Baton-less";
        Icon = icon;
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = pal.Back;
        ForeColor = pal.Ink;
        ClientSize = new Size(S(440), S(170));
        var msg = new Label();
        msg.Font = Palette.Font(10f, FontStyle.Regular);
        msg.Text = "Baton-less 를 기본 브라우저에서 열었습니다.\n이 PC 에는 앱 창 구성 요소(Microsoft Edge WebView2)가 없어 브라우저로 씁니다.\n쓰는 동안 이 창을 켜 두고, 다 쓰면 닫으세요(자료는 남습니다).";
        msg.Location = new Point(S(24), S(20));
        msg.Size = new Size(S(400), S(80));
        var open = new Button();
        open.Text = "브라우저로 다시 열기";
        open.AutoSize = true;
        open.Location = new Point(S(24), S(112));
        open.Click += delegate { Splash.Open(url); };
        var quit = new Button();
        quit.Text = "끄기";
        quit.AutoSize = true;
        quit.Location = new Point(S(200), S(112));
        quit.Click += delegate { Close(); };
        Controls.AddRange(new Control[] { msg, open, quit });
    }
}
