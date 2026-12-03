// 앱 창 — Microsoft Edge WebView2 로 Baton-less 화면을 브라우저 없이 띄운다(Windows 10·11 에 들어 있는 런타임).
//
//   이 앱의 주소(http://127.0.0.1:포트)만 창 안에서 연다. 다른 사이트 링크는 기본 브라우저로.
//   새 창 링크(사용 안내 · 원본 PDF · 이 PC 의 LLM 서버 화면)는 앱의 작은 창으로 연다.
//   내려받기는 [다른 이름으로 저장] 창으로 위치를 묻고, 저장하면 화면에 알린다.
//   화면(web/js/desktop.js)과 메시지를 주고받는다: 밝기(제목 줄 색) · 닫기 확인(진행 중인 작업) · 다시 시작 · 저장한 파일 보기.
//   창 구성 요소 파일(Microsoft.Web.WebView2.*.dll · WebView2Loader.dll)은 묶음의 shell\ 에 있다(Program.Resolve 가 불러옴).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

static class WebHost
{
    public static CoreWebView2Environment Env;
    public static string Origin = "";                 // http://127.0.0.1:포트
    public static readonly HashSet<string> Saved = new HashSet<string>(StringComparer.OrdinalIgnoreCase);  // 이 창이 저장한 파일(보기 허용)
    static readonly JavaScriptSerializer Json = new JavaScriptSerializer();

    /// <summary>이 PC 에 WebView2 런타임이 있으면 판 번호, 없으면 null.</summary>
    public static string RuntimeVersion()
    {
        try { return CoreWebView2Environment.GetAvailableBrowserVersionString(); }
        catch (Exception) { return null; }
    }

    public static async Task Init(string userData)
    {
        var options = new CoreWebView2EnvironmentOptions();
        options.Language = "ko";
        Env = await CoreWebView2Environment.CreateAsync(null, userData, options);
    }

    public static string ToJson(object o) { return Json.Serialize(o); }

    public static Dictionary<string, object> Parse(string json)
    {
        try { return Json.Deserialize<Dictionary<string, object>>(json); }
        catch (Exception) { return new Dictionary<string, object>(); }
    }

    public static string Str(Dictionary<string, object> m, string key)
    {
        object v;
        return m.TryGetValue(key, out v) && v != null ? Convert.ToString(v) : "";
    }

    public static bool Flag(Dictionary<string, object> m, string key)
    {
        object v;
        return m.TryGetValue(key, out v) && v is bool && (bool)v;
    }

    /// <summary>앱 주소인가(같은 출처).</summary>
    public static bool IsApp(Uri u)
    {
        return u != null && (u.Scheme + "://" + u.Authority).Equals(Origin, StringComparison.OrdinalIgnoreCase);
    }

    /// <summary>이 PC 안의 화면(앱 · 이 PC 의 LLM 서버 상태 화면) — 앱의 작은 창으로 연다.</summary>
    public static bool IsLocal(Uri u)
    {
        return u != null && u.Scheme == "http" && (u.Host == "127.0.0.1" || u.Host == "localhost");
    }

    public static void External(string url)
    {
        Uri u;
        if (!Uri.TryCreate(url, UriKind.Absolute, out u) || (u.Scheme != "http" && u.Scheme != "https" && u.Scheme != "mailto")) return;
        try { Process.Start(new ProcessStartInfo(u.AbsoluteUri) { UseShellExecute = true }); } catch (Exception) { }
    }
}

/// <summary>WebView2 창의 공통 동작(주소 제한 · 새 창 · 내려받기 · 오른쪽 단추 메뉴 · 제목 · 밝기).</summary>
class WebWindow : Form
{
    protected readonly WebView2 View = new WebView2();
    protected readonly Shell Shell;
    string lastFolder;

    public WebWindow(Shell shell)
    {
        Shell = shell;
        Text = "Baton-less";
        Icon = shell.AppIcon;
        AutoScaleMode = AutoScaleMode.None;
        BackColor = shell.Memory.Back;
        View.Dock = DockStyle.Fill;
        View.DefaultBackgroundColor = shell.Memory.Back;  // 첫 그림 전 흰 화면이 번쩍이지 않게
        Controls.Add(View);
        HandleCreated += delegate { ApplyTheme(); };
    }

    public async Task Open(string url)
    {
        await View.EnsureCoreWebView2Async(WebHost.Env);
        CoreWebView2 core = View.CoreWebView2;
        CoreWebView2Settings s = core.Settings;
        s.AreDevToolsEnabled = Shell.DevTools;
        s.IsStatusBarEnabled = false;
        s.IsPasswordAutosaveEnabled = false;
        s.IsGeneralAutofillEnabled = false;
        s.IsSwipeNavigationEnabled = false;
        s.IsZoomControlEnabled = true;
        core.DocumentTitleChanged += delegate { Text = string.IsNullOrEmpty(core.DocumentTitle) ? "Baton-less" : core.DocumentTitle; };
        core.NavigationStarting += OnNavigationStarting;
        core.NewWindowRequested += OnNewWindow;
        core.DownloadStarting += OnDownload;
        core.ContextMenuRequested += OnContextMenu;
        core.PermissionRequested += delegate(object o, CoreWebView2PermissionRequestedEventArgs e)
        {
            // 붙여 넣기(클립보드 읽기)만 허락한다 — 위치·카메라·알림 등은 쓰지 않는다(복사는 허락 없이 된다)
            e.State = e.PermissionKind == CoreWebView2PermissionKind.ClipboardRead ? CoreWebView2PermissionState.Allow : CoreWebView2PermissionState.Deny;
        };
        core.ProcessFailed += OnProcessFailed;
        Ready(core);
        core.Navigate(url);
    }

    protected virtual void Ready(CoreWebView2 core) { }

    public void Navigate(string url)
    {
        if (View.CoreWebView2 != null) View.CoreWebView2.Navigate(url);
    }

    public void ApplyTheme()
    {
        if (!IsHandleCreated) return;
        Color c = Shell.Memory.Back;
        BackColor = c;
        View.DefaultBackgroundColor = c;
        Native.TitleBar(Handle, Shell.Memory.Dark, c.R, c.G, c.B);
    }

    // 창 안에서는 이 PC 의 화면만 연다(이 앱 · 작은 창이면 이 PC 의 LLM 서버 화면도). 다른 사이트는 기본 브라우저로.
    protected virtual bool Allowed(Uri u) { return WebHost.IsApp(u); }

    void OnNavigationStarting(object sender, CoreWebView2NavigationStartingEventArgs e)
    {
        Uri u;
        if (!Uri.TryCreate(e.Uri, UriKind.Absolute, out u)) { e.Cancel = true; return; }
        if (u.Scheme == "about" || u.Scheme == "data" || Allowed(u)) { NavigationStarted(); return; }
        e.Cancel = true;
        WebHost.External(e.Uri);
    }

    protected virtual void NavigationStarted() { }

    void OnNewWindow(object sender, CoreWebView2NewWindowRequestedEventArgs e)
    {
        e.Handled = true;
        Uri u;
        if (!Uri.TryCreate(e.Uri, UriKind.Absolute, out u)) return;
        if (WebHost.IsLocal(u)) Shell.OpenChild(e.Uri);
        else WebHost.External(e.Uri);
    }

    // 오른쪽 단추 메뉴에서 앱에 어울리지 않는 항목(쪽 저장 · 검사 · 공유 · QR)을 뺀다
    static readonly HashSet<string> Hidden = new HashSet<string> { "saveAs", "inspectElement", "createQrCode", "share", "webCapture", "screenshot" };

    void OnContextMenu(object sender, CoreWebView2ContextMenuRequestedEventArgs e)
    {
        if (Shell.DevTools) return;
        IList<CoreWebView2ContextMenuItem> items = e.MenuItems;
        for (int i = items.Count - 1; i >= 0; i--)
            if (Hidden.Contains(items[i].Name)) items.RemoveAt(i);
        // 앞뒤로 남은 구분선 정리
        while (items.Count > 0 && items[0].Kind == CoreWebView2ContextMenuItemKind.Separator) items.RemoveAt(0);
        while (items.Count > 0 && items[items.Count - 1].Kind == CoreWebView2ContextMenuItemKind.Separator) items.RemoveAt(items.Count - 1);
    }

    // 내려받기: 어디에 저장할지 묻고, 다 받으면 화면에 알린다(화면이 [폴더에서 보기]를 보여 줌)
    void OnDownload(object sender, CoreWebView2DownloadStartingEventArgs e)
    {
        CoreWebView2Deferral deferral = e.GetDeferral();
        e.Handled = true;  // 브라우저식 내려받기 목록을 띄우지 않는다
        BeginInvoke(new Action(delegate
        {
            try
            {
                string name = Path.GetFileName(e.ResultFilePath);
                string ext = Path.GetExtension(name);
                using (var dlg = new SaveFileDialog())
                {
                    dlg.Title = "다른 이름으로 저장";
                    dlg.FileName = name;
                    dlg.InitialDirectory = lastFolder ?? Path.GetDirectoryName(e.ResultFilePath);
                    dlg.Filter = (string.IsNullOrEmpty(ext) ? "" : ext.TrimStart('.').ToUpperInvariant() + " 파일|*" + ext + "|") + "모든 파일|*.*";
                    dlg.OverwritePrompt = true;
                    if (dlg.ShowDialog(this) != DialogResult.OK) { e.Cancel = true; return; }
                    e.ResultFilePath = dlg.FileName;
                    lastFolder = Path.GetDirectoryName(dlg.FileName);
                }
                CoreWebView2DownloadOperation op = e.DownloadOperation;
                string target = e.ResultFilePath;
                op.StateChanged += delegate
                {
                    if (op.State == CoreWebView2DownloadState.Completed)
                    {
                        WebHost.Saved.Add(target);
                        Shell.Notify("saved", target);
                    }
                    else if (op.State == CoreWebView2DownloadState.Interrupted)
                        Shell.Notify("save-failed", target);
                };
            }
            finally { deferral.Complete(); }
        }));
    }

    void OnProcessFailed(object sender, CoreWebView2ProcessFailedEventArgs e)
    {
        // 화면을 그리는 프로세스가 멈추거나 죽으면 다시 불러온다. 창 구성 요소 전체가 죽으면 창을 닫는다(실행기가 안내).
        if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited)
        {
            BeginInvoke(new Action(delegate { Shell.WindowCrashed(this); }));
            return;
        }
        if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited ||
            e.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessUnresponsive)
            BeginInvoke(new Action(delegate { try { View.CoreWebView2.Reload(); } catch (Exception) { } }));
    }

    public void Post(Dictionary<string, object> message)
    {
        try { if (View.CoreWebView2 != null) View.CoreWebView2.PostWebMessageAsJson(WebHost.ToJson(message)); }
        catch (Exception) { }
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) View.Dispose();
        base.Dispose(disposing);
    }
}

/// <summary>작은 창: 사용 안내 · 원본 PDF · 이 PC 의 LLM 서버 화면.</summary>
sealed class ChildWindow : WebWindow
{
    public ChildWindow(Shell shell) : base(shell)
    {
        StartPosition = FormStartPosition.WindowsDefaultLocation;
        Screen sc = Screen.FromPoint(Cursor.Position);
        Size = new Size(Math.Min(1180, sc.WorkingArea.Width * 4 / 5), Math.Min(860, sc.WorkingArea.Height * 5 / 6));
        MinimumSize = new Size(420, 320);
    }

    protected override bool Allowed(Uri u) { return WebHost.IsLocal(u); }
}

/// <summary>앱의 주 창.</summary>
sealed class AppWindow : WebWindow
{
    bool bridge;          // 화면이 연결을 알렸는가(desktop.js — 닫기 확인을 맡길 수 있음)
    bool closeOk;         // 닫아도 된다(확인을 마침)
    bool asking;
    readonly Timer askTimer = new Timer();

    public AppWindow(Shell shell) : base(shell)
    {
        MinimumSize = new Size(760, 520);
        WindowMemory m = shell.Memory;
        if (m.Visible())
        {
            StartPosition = FormStartPosition.Manual;
            Bounds = m.Bounds;
        }
        else
        {
            StartPosition = FormStartPosition.CenterScreen;
            Rectangle wa = Screen.PrimaryScreen.WorkingArea;
            Size = new Size(Math.Min(1440, wa.Width * 9 / 10), Math.Min(940, wa.Height * 9 / 10));
        }
        if (m.Maximized) WindowState = FormWindowState.Maximized;
        askTimer.Interval = 1500;
        askTimer.Tick += delegate { askTimer.Stop(); if (asking) { closeOk = true; Close(); } };  // 화면이 답하지 않으면 그냥 닫는다
    }

    protected override void Ready(CoreWebView2 core)
    {
        core.WebMessageReceived += OnMessage;
    }

    protected override void NavigationStarted() { bridge = false; }

    /// <summary>닫기 확인 없이 닫는다(다시 시작 · Windows 종료).</summary>
    public void CloseNow()
    {
        closeOk = true;
        Close();
    }

    void OnMessage(object sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        Uri src;
        if (!Uri.TryCreate(e.Source, UriKind.Absolute, out src) || !WebHost.IsApp(src)) return;  // 이 앱의 화면에서 온 것만
        Dictionary<string, object> m = WebHost.Parse(e.WebMessageAsJson);
        string cmd = WebHost.Str(m, "cmd");
        bridge = true;
        switch (cmd)
        {
            case "hello":
                Post(Shell.Info());
                break;
            case "theme":
                Shell.SetTheme(WebHost.Flag(m, "dark"), WebHost.Str(m, "bg"));
                break;
            case "close-wait":  // 화면이 진행 중인 작업을 묻는 중 — 답을 기다린다
                askTimer.Stop();
                break;
            case "close":
                askTimer.Stop();
                asking = false;
                if (WebHost.Flag(m, "ok")) { closeOk = true; Close(); }
                break;
            case "restart":
                Shell.RestartServer(WebHost.Str(m, "next"));
                break;
            case "reveal":  // 이 창이 저장한 파일만 탐색기에서 보인다
                string path = WebHost.Str(m, "path");
                if (WebHost.Saved.Contains(path) && File.Exists(path))
                    Process.Start("explorer.exe", "/select,\"" + path + "\"");
                break;
            case "open-folder":
                Shell.OpenFolder(WebHost.Str(m, "what"));
                break;
            case "external":
                WebHost.External(WebHost.Str(m, "url"));
                break;
            case "devtools":
                if (Shell.DevTools && View.CoreWebView2 != null) View.CoreWebView2.OpenDevToolsWindow();
                break;
        }
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        if (!closeOk && bridge && e.CloseReason == CloseReason.UserClosing)
        {
            e.Cancel = true;  // 화면에 먼저 묻는다(진행 중인 AI 작업이 있으면 확인 창)
            if (!asking)
            {
                asking = true;
                var msg = new Dictionary<string, object>();
                msg["type"] = "closing";
                Post(msg);
                askTimer.Start();
            }
            return;
        }
        WindowMemory m = Shell.Memory;
        m.Maximized = WindowState == FormWindowState.Maximized;
        if (WindowState == FormWindowState.Normal) m.Bounds = Bounds;
        else m.Bounds = RestoreBounds;
        m.Save();
        base.OnFormClosing(e);
    }

    public void BringBack()
    {
        if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
        Show();
        Activate();
        Native.SetForegroundWindow(Handle);
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) askTimer.Dispose();
        base.Dispose(disposing);
    }
}
