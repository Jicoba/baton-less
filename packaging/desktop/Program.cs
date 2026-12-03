// Baton-less.exe — 실행 파일 하나로 켜는 Windows 앱(scripts/build_exe.py 가 만든다).
//
// 더블클릭: 시작 화면 → (처음 한 번) 프로그램 파일 풀기 → 앱 서버(baton.exe)를 창 없이 켜기 → 앱 창(WebView2)에 화면.
//           창을 닫으면 서버도 정상 종료한다(내장 DB 포함). 이미 켜져 있으면 그 창을 앞으로 가져온다.
// 켜기 옵션: lan · cpu · offline · online · --port N (packaging/baton_entry.py 가 읽는다 — 바로 가기의 인자로 쓸 수 있다)
// 명령: status · stop · reset · ask · download-model · download-llm · llm-server · serve → 명령 창에 붙어 그대로 돌린다(Cli.cs).
//
// 구성: Program(시작) · Shell(한살이) · Bundle(묶음 풀기) · Server(앱 서버) · Web(앱 창) · Ui(시작 화면) · Cli(명령) · Native(Windows API)
// .NET Framework 4(Windows 10·11 에 들어 있음)의 csc.exe 로 만든다 — 따로 설치할 것이 없다. C# 5 문법만 쓴다.
// 화면 구성 요소는 Microsoft Edge WebView2(Windows 11 에 들어 있고 Windows 10 은 Edge 와 함께 설치됨). 없으면 기본 브라우저로 연다.
using System;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("Baton-less")]
[assembly: AssemblyProduct("Baton-less")]
[assembly: AssemblyDescription("업무 인수인계 도우미")]
[assembly: AssemblyCompany("Baton-less")]

static class Program
{
    /// <summary>창 구성 요소 파일(Microsoft.Web.WebView2.*.dll)이 있는 곳 — 묶음을 푼 뒤 정해진다.</summary>
    public static string WebView2Dir;
    static string logHome;

    [STAThread]
    static int Main(string[] args)
    {
        AppDomain.CurrentDomain.AssemblyResolve += Resolve;
        string self = Assembly.GetEntryAssembly().Location;
        if (Cli.IsCommand(args)) return Cli.Run(self, args);

        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        if (Bundle.InTempFolder(self))
        {
            MessageBox.Show("압축 파일 안에서 바로 실행했습니다.\n\nZIP 을 마우스 오른쪽 단추로 눌러 [압축 풀기] 한 뒤, 풀린 Baton-less.exe 를 실행하세요(바탕 화면처럼 짧은 위치에).",
                            "Baton-less", MessageBoxButtons.OK, MessageBoxIcon.Information);
            return 2;
        }
        string home = Bundle.PickHome(self);
        logHome = home;
        Application.ThreadException += delegate(object s, ThreadExceptionEventArgs e) { Crash(e.Exception); };
        AppDomain.CurrentDomain.UnhandledException += delegate(object s, UnhandledExceptionEventArgs e) { Log(e.ExceptionObject as Exception); };

        // 같은 자료 폴더로는 하나만: 또 누르면 열린 창을 앞으로 가져온다
        string id = Hash(home.ToLowerInvariant());
        bool first;
        using (var mutex = new Mutex(true, "Local\\Baton-less-" + id, out first))
        {
            if (!first)
            {
                EventWaitHandle other;
                if (EventWaitHandle.TryOpenExisting("Local\\Baton-less-show-" + id, out other))
                {
                    Native.AllowSetForegroundWindow(Native.AsfwAny);
                    other.Set();
                    other.Dispose();
                }
                return 0;
            }
            using (var show = new EventWaitHandle(false, EventResetMode.AutoReset, "Local\\Baton-less-show-" + id))
            {
                try
                {
                    var shell = new Shell(self, home, args, show);
                    Application.Run(shell);
                }
                catch (Exception e)  // 창을 띄우기도 전에 실패해도 말없이 사라지지 않게
                {
                    Crash(e);
                    return 1;
                }
                GC.KeepAlive(mutex);
                return 0;
            }
        }
    }

    // 창 구성 요소의 .NET 파일은 실행 파일 안이 아니라 풀어 둔 묶음의 shell\ 에 있다
    static Assembly Resolve(object sender, ResolveEventArgs e)
    {
        string name = new AssemblyName(e.Name).Name;
        if (WebView2Dir == null || !name.StartsWith("Microsoft.Web.WebView2", StringComparison.OrdinalIgnoreCase)) return null;
        string path = Path.Combine(WebView2Dir, name + ".dll");
        return File.Exists(path) ? Assembly.LoadFrom(path) : null;
    }

    static string Hash(string text)
    {
        using (var sha = SHA256.Create())
        {
            byte[] h = sha.ComputeHash(Encoding.UTF8.GetBytes(text));
            var sb = new StringBuilder();
            for (int i = 0; i < 8; i++) sb.Append(h[i].ToString("x2"));
            return sb.ToString();
        }
    }

    /// <summary>실행기 자신의 오류는 자료 폴더\data\logs\desktop.log 에 남긴다.</summary>
    public static void Log(Exception e)
    {
        if (e == null || logHome == null) return;
        try
        {
            string dir = AppServer.LogsDir(logHome);
            Directory.CreateDirectory(dir);
            File.AppendAllText(Path.Combine(dir, "desktop.log"), "[" + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "] " + e + Environment.NewLine, Encoding.UTF8);
        }
        catch (Exception) { }
    }

    static void Crash(Exception e)
    {
        Log(e);
        MessageBox.Show("예기치 않은 오류가 났습니다: " + e.Message + "\n\n기록: " + Path.Combine(AppServer.LogsDir(logHome), "desktop.log"),
                        "Baton-less", MessageBoxButtons.OK, MessageBoxIcon.Warning);
    }
}
