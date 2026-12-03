// 앱의 한살이: 시작 화면 → 묶음 풀기 → 앱 서버 켜기 → 앱 창 → (닫으면) 서버 정상 종료 → 끝.
// 화면에서 설정을 바꾸면(같은 망 공유 · 오프라인) 서버만 다시 켜고 창은 그대로 둔다(RestartServer).
using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

sealed class Shell : ApplicationContext
{
    public readonly string Self, Home;
    public readonly Icon AppIcon;
    public readonly Image Mark;  // 시작 화면의 그림(실행기 안의 mark.png)
    public readonly WindowMemory Memory;
    public readonly bool DevTools;
    readonly string[] args;
    readonly SynchronizationContext ui;
    readonly List<Form> children = new List<Form>();
    Splash splash;
    AppWindow main;
    Form fallback;
    AppServer server;
    string exe;
    bool quitting, restarting, reopening;

    public Shell(string self, string home, string[] args, EventWaitHandle show)
    {
        Self = self;
        Home = home;
        this.args = args;
        AppIcon = LoadIcon(self);
        Mark = LoadImage("mark.png");
        Memory = new WindowMemory(home);
        DevTools = Environment.GetEnvironmentVariable("BATON_DEVTOOLS") == "1";
        splash = NewSplash();  // 첫 창을 만들면 WinForms 동기화 문맥이 생긴다
        ui = SynchronizationContext.Current;
        splash.Show();
        ThreadPool.RegisterWaitForSingleObject(show, delegate { Ui(Activate); }, null, -1, false);  // 실행 파일을 또 누르면 이 창을 앞으로
        Start();
    }

    void Ui(Action a) { ui.Post(delegate { a(); }, null); }

    // 실행기 안에 넣은 아이콘(여러 크기 — 시작 화면 48px · 작업 표시줄이 선명하게). 없으면 실행 파일의 기본 아이콘(32px).
    static Image LoadImage(string name)
    {
        try
        {
            using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream(name))
                if (s != null) return new Bitmap(Image.FromStream(s));
        }
        catch (Exception) { }
        return null;
    }

    static Icon LoadIcon(string self)
    {
        try
        {
            using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("app.ico"))
                if (s != null) return new Icon(s);
        }
        catch (Exception) { }
        return Icon.ExtractAssociatedIcon(self);
    }

    Splash NewSplash()
    {
        var s = new Splash(Palette.Of(Memory.Dark), AppIcon, Mark);
        s.RetryRequested += delegate { Start(); };
        s.FormClosed += delegate(object o, FormClosedEventArgs e)
        {
            if (splash == s) splash = null;
            if (quitting || restarting) return;
            // 오류 화면을 닫았다: 창이 없거나 숨어 있으면 끝낸다
            if (main == null && fallback == null) Quit(false);
            else if (main != null && !main.Visible) main.CloseNow();
        };
        return s;
    }

    string StartUrl(string next = "/")
    {
        // 창은 실행기가 만든 열쇠로 들어간다 — 접근 코드를 정했어도(같은 망 공유) 이 PC 주인은 코드를 묻지 않는다
        if (string.IsNullOrEmpty(next) || !next.StartsWith("/") || next.StartsWith("//")) next = "/";
        return server.BaseUrl + "/api/session/desktop?key=" + Uri.EscapeDataString(server.Token) + "&next=" + Uri.EscapeDataString(next);
    }

    async void Start()
    {
        if (splash == null) { splash = NewSplash(); splash.Show(); }
        splash.Reset();
        splash.SetPercent(-1);
        splash.SetStatus("Baton-less 를 켜는 중입니다…", "");
        Splash s = splash;
        try
        {
            if (exe == null)
            {
                exe = await Task.Run(() => Bundle.Prepare(Self, Home,
                    delegate(string text) { s.SetStatus(text, "다음부터는 바로 켜집니다."); },
                    delegate(int pct) { s.SetPercent(pct); }));
                Program.WebView2Dir = Path.Combine(Path.GetDirectoryName(exe), "shell");
                Native.LoadLibrary(Path.Combine(Program.WebView2Dir, "WebView2Loader.dll"));
            }
        }
        catch (Exception e)
        {
            Failed("Baton-less 를 준비하지 못했습니다.", e.Message + "\n디스크 여유(약 1GB)와 보안 프로그램의 차단 여부를 확인한 뒤 [다시 시도]를 누르세요. 자료 폴더: " + Home, "", null);
            return;
        }
        s.SetPercent(-1);
        s.SetStatus("Baton-less 를 켜는 중입니다…", "처음 켤 때는 검색 준비 때문에 조금 더 걸립니다.");
        if (!await StartServer(0)) return;
        try
        {
            if (!await OpenWindow()) OpenFallback();
        }
        catch (Exception e)
        {
            Program.Log(e);
            if (main != null)
            {
                reopening = true;
                try { main.CloseNow(); } finally { reopening = false; }
                main = null;
            }
            OpenFallback();  // 창 구성 요소를 띄우지 못해도 브라우저로는 쓸 수 있게
        }
    }

    async Task<bool> StartServer(int port)
    {
        try
        {
            server = new AppServer(exe, Home, Self, args, port);
            AppServer mine = server;
            server.Exited += delegate { Ui(delegate { ServerExited(mine); }); };
            server.Start();
        }
        catch (Exception e)
        {
            Failed("Baton-less 를 켜지 못했습니다.", e.Message, "", null);
            return false;
        }
        AppServer started = server;
        bool ok = await Task.Run(() => started.WaitReady(TimeSpan.FromMinutes(5)));
        if (ok) return true;
        Failed("Baton-less 를 켜지 못했습니다.", "아래 기록의 끝부분을 확인하세요. 같은 자료 폴더를 쓰는 Baton-less 가 이미 켜져 있으면 끈 뒤 [다시 시도]를 누르세요.",
               started.Tail(14), started.LogPath);
        started.Stop(5000);
        return false;
    }

    void Failed(string message, string more, string tail, string log)
    {
        if (splash == null) { splash = NewSplash(); splash.Show(); }
        splash.ShowError(message, more, tail, log);
    }

    // 창 구성 요소(WebView2)를 다루는 코드는 묶음을 푼 뒤에만 부른다(Program.Resolve 가 shell\ 에서 불러옴)
    async Task<bool> OpenWindow()
    {
        if (WebHost.RuntimeVersion() == null) return false;
        if (WebHost.Env == null) await WebHost.Init(Path.Combine(AppServer.DataDir(Home), "window"));
        WebHost.Origin = server.BaseUrl;
        var w = new AppWindow(this);
        w.FormClosed += MainClosed;
        main = w;
        w.Show();
        await w.Open(StartUrl());
        if (splash != null) splash.Close();
        w.BringBack();
        return true;
    }

    void OpenFallback()
    {
        string url = StartUrl();
        Splash.Open(url);
        var f = new FallbackWindow(Palette.Of(Memory.Dark), AppIcon, url);
        f.FormClosed += delegate { Quit(false); };
        fallback = f;
        f.Show();
        if (splash != null) splash.Close();
    }

    void MainClosed(object sender, FormClosedEventArgs e)
    {
        foreach (Form c in children.ToArray()) c.Close();
        if (reopening || sender != main) return;
        main = null;
        Quit(e.CloseReason == CloseReason.WindowsShutDown || e.CloseReason == CloseReason.TaskManagerClosing);
    }

    void ServerExited(AppServer which)
    {
        if (which != server || which.Stopping || quitting || restarting) return;
        if (main == null) return;  // 켜는 중이면 StartServer 가 오류를 보여 준다
        DialogResult r = MessageBox.Show(main, "Baton-less 서버가 예기치 않게 꺼졌습니다.\n\n다시 켤까요? (올린 자료는 그대로 있습니다)",
                                         "Baton-less", MessageBoxButtons.YesNo, MessageBoxIcon.Warning);
        if (r == DialogResult.Yes) RestartServer("/");
        else main.CloseNow();
    }

    /// <summary>서버만 다시 켠다(같은 포트 — 창이 보던 주소 그대로). 화면의 [지금 다시 시작].</summary>
    public async void RestartServer(string next)
    {
        if (restarting || quitting || main == null) return;
        restarting = true;
        int port = server.Port;
        try
        {
            foreach (Form c in children.ToArray()) c.Close();
            main.Hide();
            splash = NewSplash();
            splash.SetStatus("Baton-less 를 다시 시작하고 있습니다…", "바꾼 설정을 적용합니다. 자료는 그대로 있습니다.");
            splash.Show();
            AppServer old = server;
            await Task.Run(() => old.Stop(30000));
        }
        finally { restarting = false; }
        if (!await StartServer(port)) return;
        WebHost.Origin = server.BaseUrl;
        main.Navigate(StartUrl(next));
        main.Show();
        main.BringBack();
        if (splash != null) splash.Close();
    }

    async void Quit(bool fast)
    {
        if (quitting) return;
        quitting = true;
        foreach (Form c in children.ToArray()) c.Close();
        AppServer s = server;
        if (s != null && s.Running)
        {
            if (fast) s.Stop(4000);  // Windows 종료: 오래 기다릴 수 없다
            else
            {
                if (splash == null) { splash = NewSplash(); splash.Show(); }
                splash.Reset();
                splash.SetPercent(-1);
                splash.SetStatus("Baton-less 를 끄는 중입니다…", "올린 자료와 작업 결과는 그대로 남습니다.");
                await Task.Run(() => s.Stop(30000));
            }
        }
        Memory.Save();
        if (splash != null) splash.Close();
        ExitThread();
    }

    /// <summary>실행 파일을 다시 눌렀다: 이미 열린 창을 앞으로.</summary>
    void Activate()
    {
        if (main != null && !restarting) main.BringBack();
        else if (fallback != null) { Splash.Open(StartUrl()); fallback.Activate(); }
        else if (splash != null) splash.Activate();
    }

    public void OpenChild(string url)
    {
        var c = new ChildWindow(this);
        children.Add(c);
        c.FormClosed += delegate { children.Remove(c); };
        c.Show();
        var t = c.Open(url);
    }

    public void WindowCrashed(Form which)
    {
        if (which != main) { which.Close(); return; }
        reopening = true;
        try { main.CloseNow(); } finally { reopening = false; }
        main = null;
        var t = OpenWindow();
    }

    public void SetTheme(bool dark, string css)
    {
        Memory.Dark = dark;
        Match m = Regex.Match(css ?? "", @"rgba?\((\d+),\s*(\d+),\s*(\d+)");
        if (m.Success) Memory.Back = Color.FromArgb(int.Parse(m.Groups[1].Value), int.Parse(m.Groups[2].Value), int.Parse(m.Groups[3].Value));
        if (main != null) main.ApplyTheme();
        foreach (Form c in children) { var w = c as WebWindow; if (w != null) w.ApplyTheme(); }
        Memory.Save();
    }

    public void Notify(string type, string path)
    {
        if (main == null) return;
        var m = new Dictionary<string, object>();
        m["type"] = type;
        m["path"] = path;
        m["name"] = Path.GetFileName(path);
        main.Post(m);
    }

    public void OpenFolder(string what)
    {
        string dir = what == "logs" ? AppServer.LogsDir(Home) : what == "data" ? AppServer.DataDir(Home) : Home;
        if (Directory.Exists(dir)) Splash.Open(dir);
    }

    /// <summary>화면(desktop.js)에 알려 줄 실행기 정보.</summary>
    public Dictionary<string, object> Info()
    {
        var m = new Dictionary<string, object>();
        m["type"] = "desktop";
        m["home"] = Home;
        m["logs"] = AppServer.LogsDir(Home);
        m["exe"] = Self;
        m["devtools"] = DevTools;
        return m;
    }
}
