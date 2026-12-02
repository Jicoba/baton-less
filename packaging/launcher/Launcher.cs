// Baton-less.exe — 실행 파일 하나로 Baton-less 를 켠다(scripts/build_exe.py 가 만든다).
//
// 이 파일 끝에는 앱 묶음(PyInstaller 로 묶은 baton 폴더)이 ZIP 으로 붙어 있다. 처음 켤 때(또는 새 판일 때) 한 번
// 자료 폴더의 app\<판>\ 에 풀고, 그 안의 baton.exe 를 같은 창에서 실행한다. 다음부터는 풀지 않고 바로 켠다.
//   자료 폴더: 실행 파일 옆 Baton-less-data(쓸 수 있고 경로가 짧으면) → 아니면 %LOCALAPPDATA%\Baton-less. BATON_HOME 으로 정할 수도 있다.
//   그 안에 .env · data\(내장 DB · 모델) · app\(풀어 둔 앱) · llm-server\ 가 생긴다. 실행 파일과 이 폴더를 함께 옮기면 그대로 켜진다.
//   Windows 경로 길이 제한(260자): 실행 파일이 깊은 폴더에 있어 풀 경로가 길어지면 앱만 %LOCALAPPDATA%\Baton-lesspp 에 푼다(자료는 그대로).
// 인자는 그대로 baton.exe 에 넘긴다(lan · offline · --port · status · stop … — packaging/baton_entry.py).
// .NET Framework 4(Windows 10·11 에 들어 있음)의 csc.exe 로 만든다 — 따로 설치할 것이 없다. C# 5 문법만 쓴다.
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;

[assembly: AssemblyTitle("Baton-less")]
[assembly: AssemblyProduct("Baton-less")]
[assembly: AssemblyDescription("업무 인수인계 도우미")]

static class Launcher
{
    const string DataName = "Baton-less-data";
    const string BuildEntry = "baton-build.txt";  // 묶음의 판(앱 판-내용 해시) — 바뀌면 새로 푼다
    const string ReadyMark = ".ready";
    const int MaxPath = 250;      // Windows 경로 제한(260자)에 여유를 둔다
    const int MaxHome = 150;      // 자료 폴더 안 가장 긴 경로(모델 파일 등)가 들어갈 자리

    static int Main(string[] args)
    {
        try { Console.OutputEncoding = new UTF8Encoding(false); } catch (IOException) { }
        Console.Title = "Baton-less";
        string self = Assembly.GetEntryAssembly().Location;

        if (InTempFolder(self))
        {
            Say("  압축 파일 안에서 바로 실행했습니다. ZIP 을 마우스 오른쪽 단추로 눌러 [압축 풀기] 한 뒤,");
            Say("  풀린 Baton-less.exe 를 더블클릭하세요(바탕 화면처럼 짧은 위치에).");
            return Pause(2);
        }

        string home = Environment.GetEnvironmentVariable("BATON_HOME");
        if (string.IsNullOrEmpty(home)) home = PickHome(self);
        string baton;
        try
        {
            baton = Prepare(self, home);
        }
        catch (Exception e)
        {
            Say("");
            Say("  Baton-less 를 준비하지 못했습니다: " + e.Message);
            Say("  자료 폴더: " + home);
            Say("  디스크 여유(약 1GB)와 보안 프로그램의 차단 여부를 확인한 뒤 다시 실행하세요.");
            return Pause(1);
        }

        var psi = new ProcessStartInfo(baton, JoinArgs(args));
        psi.UseShellExecute = false;
        psi.WorkingDirectory = home;
        psi.EnvironmentVariables["BATON_HOME"] = home;
        psi.EnvironmentVariables["BATON_LAUNCHER"] = self;
        // Ctrl+C 는 앱(baton.exe)이 받아 정상 종료한다 — 실행기는 앱이 끝날 때까지 기다린다
        Console.CancelKeyPress += delegate(object sender, ConsoleCancelEventArgs e) { e.Cancel = true; };
        int code;
        using (Process p = Process.Start(psi))
        {
            p.WaitForExit();
            code = p.ExitCode;
        }
        // 더블클릭으로 켰는데 앱이 오류로 끝났으면 창이 바로 닫히지 않게(무엇이 잘못됐는지 읽을 수 있게)
        if (code != 0 && args.Length == 0) return Pause(code);
        return code;
    }

    static void Say(string text) { Console.WriteLine(text); }

    static int Pause(int code)
    {
        Say("");
        Say("  창을 닫으려면 아무 키나 누르세요.");
        try { Console.ReadKey(true); } catch (InvalidOperationException) { }
        return code;
    }

    // 압축 파일을 탐색기에서 열고 바로 실행하면 임시 폴더에 풀려 자료가 사라진다
    static bool InTempFolder(string path)
    {
        string temp = Path.GetFullPath(Path.GetTempPath()).TrimEnd('\\') + "\\";
        return Path.GetFullPath(path).StartsWith(temp, StringComparison.OrdinalIgnoreCase);
    }

    static string LocalHome()
    {
        return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Baton-less");
    }

    static string PickHome(string self)
    {
        string beside = Path.Combine(Path.GetDirectoryName(self), DataName);
        if (beside.Length <= MaxHome && Writable(beside)) return beside;
        return LocalHome();
    }

    static bool Writable(string dir)
    {
        try
        {
            Directory.CreateDirectory(dir);
            string probe = Path.Combine(dir, ".write-test-" + Process.GetCurrentProcess().Id);
            File.WriteAllText(probe, "");
            File.Delete(probe);
            return true;
        }
        catch (Exception) { return false; }
    }

    // 묶음을 풀어 두고 baton.exe 경로를 돌려준다(이미 풀려 있으면 그대로)
    static string Prepare(string self, string home)
    {
        using (ZipArchive zip = ZipFile.OpenRead(self))
        {
            ZipArchiveEntry info = zip.GetEntry(BuildEntry);
            if (info == null) throw new InvalidDataException("실행 파일 끝의 앱 묶음을 찾지 못했습니다(파일이 손상되었을 수 있음).");
            string build;
            using (var r = new StreamReader(info.Open(), Encoding.UTF8)) build = r.ReadToEnd().Trim();
            int longest = 0;
            foreach (ZipArchiveEntry e in zip.Entries) longest = Math.Max(longest, e.FullName.Length);
            string apps = Path.Combine(home, "app");
            if (apps.Length + build.Length + ".tmp00000".Length + longest + 2 >= MaxPath)
                apps = Path.Combine(LocalHome(), "app");  // 깊은 폴더: 앱만 짧은 경로에(자료는 그대로)
            string dir = Path.Combine(apps, build);
            string exe = Path.Combine(dir, "baton.exe");
            if (File.Exists(Path.Combine(dir, ReadyMark)) && File.Exists(exe)) return exe;

            Directory.CreateDirectory(apps);
            string tmp = dir + ".tmp" + Process.GetCurrentProcess().Id;
            if (Directory.Exists(tmp)) Directory.Delete(tmp, true);
            Say("  처음 실행 준비: 프로그램 파일을 푸는 중입니다(한 번만, 1분쯤).");
            Say("  위치: " + dir);
            int total = zip.Entries.Count, done = 0, shown = -1;
            string root = Path.GetFullPath(tmp) + "\\";
            foreach (ZipArchiveEntry e in zip.Entries)
            {
                done++;
                if (e.FullName == BuildEntry) continue;
                string target = Path.GetFullPath(Path.Combine(tmp, e.FullName.Replace('/', '\\')));
                if (!target.StartsWith(root, StringComparison.OrdinalIgnoreCase)) continue;  // 묶음 밖으로 쓰지 않는다
                if (e.FullName.EndsWith("/")) { Directory.CreateDirectory(target); continue; }
                Directory.CreateDirectory(Path.GetDirectoryName(target));
                e.ExtractToFile(target, true);
                int pct = done * 100 / total;
                if (pct / 10 != shown) { shown = pct / 10; Console.Write("\r  " + pct + "%   "); }
            }
            Console.WriteLine("\r  100%   ");
            File.WriteAllText(Path.Combine(tmp, ReadyMark), build);
            if (File.Exists(Path.Combine(dir, ReadyMark)) && File.Exists(exe))
                Directory.Delete(tmp, true);  // 그사이 다른 창이 먼저 풀었다
            else
            {
                if (Directory.Exists(dir)) Directory.Delete(dir, true);  // 덜 풀린 예전 시도
                Directory.Move(tmp, dir);
            }
            RemoveOld(apps, build);
            Say("  준비했습니다.");
            Say("");
            return exe;
        }
    }

    // 예전 판은 지운다. 그 판이 아직 켜져 있거나 다른 창이 푸는 중이면 남겨 두고 다음에 지운다.
    static void RemoveOld(string apps, string keep)
    {
        foreach (string d in Directory.GetDirectories(apps))
        {
            string name = Path.GetFileName(d);
            if (string.Equals(name, keep, StringComparison.OrdinalIgnoreCase)) continue;
            if (name.Contains(".tmp") && Directory.GetLastWriteTimeUtc(d) > DateTime.UtcNow.AddHours(-1)) continue;
            if (InUse(d)) continue;
            try { Directory.Delete(d, true); } catch (Exception) { }
        }
    }

    static bool InUse(string dir)
    {
        string prefix = Path.GetFullPath(dir).TrimEnd('\\') + "\\";
        foreach (Process p in Process.GetProcessesByName("baton"))
        {
            try
            {
                if (p.MainModule.FileName.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)) return true;
            }
            catch (Exception) { return true; }  // 확인할 수 없으면 쓰는 중으로 본다
            finally { p.Dispose(); }
        }
        return false;
    }

    // Windows 명령줄 규칙대로 인자를 다시 잇는다(공백·따옴표가 든 인자)
    static string JoinArgs(string[] args)
    {
        var sb = new StringBuilder();
        foreach (string a in args)
        {
            if (sb.Length > 0) sb.Append(' ');
            if (a.Length > 0 && a.IndexOfAny(new[] { ' ', '\t', '"' }) < 0) { sb.Append(a); continue; }
            sb.Append('"');
            int slashes = 0;
            foreach (char c in a)
            {
                if (c == '\\') { slashes++; continue; }
                if (c == '"') { sb.Append('\\', slashes * 2 + 1); sb.Append('"'); slashes = 0; continue; }
                sb.Append('\\', slashes); slashes = 0; sb.Append(c);
            }
            sb.Append('\\', slashes * 2);
            sb.Append('"');
        }
        return sb.ToString();
    }
}
