// 앱 서버(baton.exe) 켜고 끄기 — 창 뒤에서 도는 Baton-less 본체. 검은 창 없이 켜고, 출력은 기록 파일에 남긴다.
//
//   켜기: 비어 있는 포트를 골라(지난번 번호 먼저 — 화면 설정·로그인이 주소별로 남으므로) baton.exe --port N 으로 켠다.
//         끄기 열쇠(BATON_STOP_TOKEN)를 실행기가 만들어 넘긴다 — 끌 때와 창의 자동 로그인(/api/session/desktop)에 쓴다.
//   준비: /api/health 가 이 프로세스의 PID 로 응답하면 준비된 것(같은 포트의 다른 프로그램과 헷갈리지 않게).
//   끄기: /api/shutdown(정상 종료 — 내장 DB 도 함께) → 기다려도 안 꺼지면 강제로.
//   기록: 자료 폴더\data\logs\app.log (지난 실행은 app.prev.log).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

sealed class AppServer
{
    public readonly string Exe, Home, Launcher;
    readonly List<string> args = new List<string>();
    readonly int fixedPort;
    readonly bool lan;
    Process proc;
    StreamWriter log;
    readonly object logLock = new object();

    public int Port { get; private set; }
    public string Token { get; private set; }
    public string LogPath { get; private set; }
    public bool Stopping { get; private set; }
    public event EventHandler Exited;

    public string BaseUrl { get { return "http://127.0.0.1:" + Port; } }
    public bool Running { get { return proc != null && !proc.HasExited; } }

    /// <param name="userArgs">켜기 옵션(lan · cpu · offline · online · --port N) — packaging/baton_entry.py 가 읽는다.</param>
    public AppServer(string exe, string home, string launcher, IEnumerable<string> userArgs, int port)
    {
        Exe = exe; Home = home; Launcher = launcher;
        string[] a = new List<string>(userArgs).ToArray();
        for (int i = 0; i < a.Length; i++)
        {
            if (a[i] == "--port" && i + 1 < a.Length) { int.TryParse(a[i + 1], out fixedPort); i++; continue; }
            if (string.Equals(a[i], "lan", StringComparison.OrdinalIgnoreCase)) lan = true;
            args.Add(a[i]);
        }
        if (fixedPort == 0) fixedPort = port;  // 다시 시작할 때는 같은 번호로(창이 보던 주소 그대로)
    }

    public static string DataDir(string home) { return Path.Combine(home, "data"); }
    public static string LogsDir(string home) { return Path.Combine(DataDir(home), "logs"); }
    static string PortFile(string home) { return Path.Combine(DataDir(home), "window", "port"); }

    public void Start()
    {
        Port = fixedPort > 0 ? fixedPort : PickPort();
        Token = NewToken();
        Directory.CreateDirectory(LogsDir(Home));
        LogPath = Path.Combine(LogsDir(Home), "app.log");
        try
        {
            if (File.Exists(LogPath)) File.Copy(LogPath, Path.Combine(LogsDir(Home), "app.prev.log"), true);
        }
        catch (IOException) { }
        log = new StreamWriter(new FileStream(LogPath, FileMode.Create, FileAccess.Write, FileShare.ReadWrite), new UTF8Encoding(false));
        log.AutoFlush = true;
        Write("[" + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "] Baton-less 켜기 — " + Exe + " · 포트 " + Port);

        var all = new List<string>(args);
        all.Add("--port");
        all.Add(Port.ToString());
        var psi = new ProcessStartInfo(Exe, Cli.JoinArgs(all.ToArray()));
        psi.UseShellExecute = false;
        psi.CreateNoWindow = true;
        psi.RedirectStandardInput = true;  // 묻는 입력(input)이 있어도 멈추지 않게 — 빈 입력을 준다
        psi.RedirectStandardOutput = true;
        psi.RedirectStandardError = true;
        psi.StandardOutputEncoding = Encoding.UTF8;
        psi.StandardErrorEncoding = Encoding.UTF8;
        psi.WorkingDirectory = Home;
        psi.EnvironmentVariables["BATON_HOME"] = Home;
        psi.EnvironmentVariables["BATON_LAUNCHER"] = Launcher;
        psi.EnvironmentVariables["BATON_DESKTOP"] = "1";
        psi.EnvironmentVariables["BATON_STOP_TOKEN"] = Token;
        psi.EnvironmentVariables["PYTHONUNBUFFERED"] = "1";
        psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        proc = new Process();
        proc.StartInfo = psi;
        proc.EnableRaisingEvents = true;
        proc.OutputDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) Write(e.Data); };
        proc.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) Write(e.Data); };
        proc.Exited += delegate(object s, EventArgs e)
        {
            Write("[" + DateTime.Now.ToString("HH:mm:ss") + "] 앱이 끝났습니다(종료 코드 " + SafeExitCode() + ").");
            EventHandler h = Exited;
            if (h != null) h(this, EventArgs.Empty);
        };
        proc.Start();
        Native.KeepWithLauncher(proc);
        proc.StandardInput.Close();
        proc.BeginOutputReadLine();
        proc.BeginErrorReadLine();
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(PortFile(Home)));
            File.WriteAllText(PortFile(Home), Port.ToString());
        }
        catch (IOException) { }
    }

    string SafeExitCode()
    {
        try { return proc.ExitCode.ToString(); } catch (Exception) { return "?"; }
    }

    void Write(string line)
    {
        lock (logLock)
        {
            try { if (log != null) log.WriteLine(line); } catch (Exception) { }
        }
    }

    /// <summary>준비될 때까지 기다린다. 앱이 먼저 끝나면 false.</summary>
    public bool WaitReady(TimeSpan timeout)
    {
        Stopwatch sw = Stopwatch.StartNew();
        string pid = "\"pid\":" + proc.Id;
        while (sw.Elapsed < timeout)
        {
            if (proc.HasExited) return false;
            string body = Get("/api/health", 2000);
            if (body != null && body.Replace(" ", "").Contains(pid)) return true;
            Thread.Sleep(400);
        }
        return false;
    }

    /// <summary>정상 종료를 부탁하고 기다린다. 그래도 안 꺼지면 강제로 끈다(내장 DB 는 다음 실행 때 스스로 정리된다).</summary>
    public void Stop(int waitMs)
    {
        Stopping = true;
        if (proc == null) return;
        if (!proc.HasExited)
        {
            Post("/api/shutdown", "X-Baton-Stop", Token);
            if (!proc.WaitForExit(waitMs))
            {
                Write("정상 종료를 기다리다 강제로 끕니다.");
                try { proc.Kill(); } catch (Exception) { }
                proc.WaitForExit(5000);
            }
        }
        lock (logLock)
        {
            try { if (log != null) log.Dispose(); } catch (Exception) { }
            log = null;
        }
    }

    /// <summary>기록 파일의 끝 몇 줄(오류 안내에 보여 준다).</summary>
    public string Tail(int lines)
    {
        try
        {
            string text;
            using (var fs = new FileStream(LogPath, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
            using (var r = new StreamReader(fs, Encoding.UTF8)) text = r.ReadToEnd();
            string[] all = text.Replace("\r", "").TrimEnd('\n').Split('\n');
            int from = Math.Max(0, all.Length - lines);
            return string.Join(Environment.NewLine, all, from, all.Length - from);
        }
        catch (Exception) { return ""; }
    }

    string Get(string path, int timeoutMs)
    {
        try
        {
            var req = (HttpWebRequest)WebRequest.Create(BaseUrl + path);
            req.Proxy = null;  // 기관 프록시를 거치지 않게(127.0.0.1)
            req.Timeout = timeoutMs;
            using (var resp = (HttpWebResponse)req.GetResponse())
            using (var r = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
                return resp.StatusCode == HttpStatusCode.OK ? r.ReadToEnd() : null;
        }
        catch (WebException) { return null; }
        catch (IOException) { return null; }
    }

    void Post(string path, string header, string value)
    {
        try
        {
            var req = (HttpWebRequest)WebRequest.Create(BaseUrl + path);
            req.Proxy = null;
            req.Method = "POST";
            req.Timeout = 5000;
            req.ContentLength = 0;
            req.Headers[header] = value;
            using (req.GetResponse()) { }
        }
        catch (WebException) { }  // 끄는 중에 연결이 끊길 수 있다
        catch (IOException) { }
    }

    // 지난번 번호 → 8000~8019 → 운영체제가 고른 번호. 쓰고 있는 번호(다른 프로그램 · 다른 자료 폴더의 Baton-less)는 건너뛴다.
    int PickPort()
    {
        var tries = new List<int>();
        try
        {
            int last;
            if (File.Exists(PortFile(Home)) && int.TryParse(File.ReadAllText(PortFile(Home)).Trim(), out last) && last > 1024 && last < 65536) tries.Add(last);
        }
        catch (IOException) { }
        for (int p = 8000; p < 8020; p++) if (!tries.Contains(p)) tries.Add(p);
        foreach (int p in tries) if (Free(p)) return p;
        var l = new TcpListener(IPAddress.Loopback, 0);
        l.Start();
        int any = ((IPEndPoint)l.LocalEndpoint).Port;
        l.Stop();
        return any;
    }

    bool Free(int port)
    {
        try
        {
            using (var c = new TcpClient())
            {
                IAsyncResult ar = c.BeginConnect(IPAddress.Loopback, port, null, null);
                if (ar.AsyncWaitHandle.WaitOne(150) && c.Connected) return false;  // 누군가 듣고 있다
            }
        }
        catch (SocketException) { }
        try
        {
            var l = new TcpListener(lan ? IPAddress.Any : IPAddress.Loopback, port);
            l.ExclusiveAddressUse = true;
            l.Start();
            l.Stop();
            return true;
        }
        catch (SocketException) { return false; }
    }

    static string NewToken()
    {
        var bytes = new byte[24];
        using (var rng = new RNGCryptoServiceProvider()) rng.GetBytes(bytes);
        var sb = new StringBuilder();
        foreach (byte b in bytes) sb.Append(b.ToString("x2"));
        return sb.ToString();
    }
}
