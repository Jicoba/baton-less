// 앱 묶음 풀기 — Baton-less.exe 끝에 붙은 ZIP(PyInstaller 로 묶은 baton 폴더 + 창 구성 요소)을 자료 폴더의 app\<판>\ 에 한 번 푼다.
//
//   자료 폴더: 실행 파일 옆 Baton-less-data(쓸 수 있고 경로가 짧으면) → 아니면 %LOCALAPPDATA%\Baton-less. BATON_HOME 으로 정할 수도 있다.
//   그 안에 .env · data\(내장 DB · 모델 · 기록 · 창 상태) · app\(풀어 둔 프로그램) · llm-server\(쓸 때만) 가 생긴다.
//   실행 파일과 이 폴더를 함께 옮기면 그대로 켜진다.
//
// 판(앱 판 + 내용 해시)이 같으면 다시 풀지 않는다. 바뀌면 새 폴더에 풀고 예전 판은 지운다.
// 임시 폴더에 풀어 이름을 바꾸지 않고 제자리에 푼 뒤 다 풀었다는 표시(.ready)를 마지막에 남긴다 —
// 백신(실시간 검사)이 막 쓴 exe·dll 을 붙잡고 있으면 폴더 이름 바꾸기가 '액세스 거부'로 실패한다(실측).
// 두 창이 함께 풀지 않게 잠금 파일(app\<판>.lock)을 쓴다. 파일 하나를 쓰다 막히면 잠시 뒤 다시 쓴다.
// Windows 경로 길이 제한(260자): 실행 파일이 깊은 폴더에 있어 풀 경로가 길어지면 앱만 %LOCALAPPDATA%\Baton-less\app 에 푼다(자료는 그대로).
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Text;
using System.Threading;

static class Bundle
{
    public const string DataName = "Baton-less-data";
    const string BuildEntry = "baton-build.txt";  // 묶음의 판 — scripts/build_exe.py 의 BUILD_ENTRY 와 같게
    const string ReadyMark = ".ready";
    const int MaxPath = 250;      // Windows 경로 제한(260자)에 여유를 둔다
    const int MaxHome = 150;      // 자료 폴더 안 가장 긴 경로(모델 파일 등)가 들어갈 자리

    public static string LocalHome()
    {
        return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Baton-less");
    }

    public static string PickHome(string self)
    {
        string env = Environment.GetEnvironmentVariable("BATON_HOME");
        if (!string.IsNullOrEmpty(env)) return Path.GetFullPath(env);
        string beside = Path.Combine(Path.GetDirectoryName(self), DataName);
        if (beside.Length <= MaxHome && Writable(beside)) return beside;
        return LocalHome();
    }

    // 압축 파일을 탐색기에서 열고 바로 실행하면 임시 폴더에 풀려 자료가 사라진다
    public static bool InTempFolder(string path)
    {
        string temp = Path.GetFullPath(Path.GetTempPath()).TrimEnd('\\') + "\\";
        return Path.GetFullPath(path).StartsWith(temp, StringComparison.OrdinalIgnoreCase);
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

    /// <summary>묶음을 풀어 두고 baton.exe 경로를 돌려준다(이미 풀려 있으면 그대로). status: 안내 글, percent: 0~100.</summary>
    public static string Prepare(string self, string home, Action<string> status, Action<int> percent)
    {
        using (ZipArchive zip = ZipFile.OpenRead(self))
        {
            ZipArchiveEntry info = zip.GetEntry(BuildEntry);
            if (info == null) throw new InvalidDataException("실행 파일 끝의 프로그램 묶음을 찾지 못했습니다(파일이 손상되었을 수 있습니다). 다시 받아 실행하세요.");
            string build;
            using (var r = new StreamReader(info.Open(), Encoding.UTF8)) build = r.ReadToEnd().Trim();
            int longest = 0;
            foreach (ZipArchiveEntry e in zip.Entries) longest = Math.Max(longest, e.FullName.Length);
            string apps = Path.Combine(home, "app");
            if (apps.Length + build.Length + longest + 2 >= MaxPath)
                apps = Path.Combine(LocalHome(), "app");  // 깊은 폴더: 앱만 짧은 경로에(자료는 그대로)
            string dir = Path.Combine(apps, build);
            string exe = Path.Combine(dir, "baton.exe");
            if (Ready(dir, exe))
            {
                RemoveOldLater(apps, build);
                return exe;
            }

            Directory.CreateDirectory(apps);
            bool update = Directory.GetDirectories(apps).Length > 0;
            string lockPath = Path.Combine(apps, build + ".lock");
            using (FileStream held = Lock(lockPath, status))
            {
                if (Ready(dir, exe)) return exe;  // 기다리는 사이 다른 창이 먼저 풀었다
                status(update ? "새 버전을 준비하고 있습니다." : "처음 실행을 준비하고 있습니다.");
                percent(0);
                int total = zip.Entries.Count, done = 0, shown = -1;
                string root = Path.GetFullPath(dir) + "\\";
                foreach (ZipArchiveEntry e in zip.Entries)
                {
                    done++;
                    if (e.FullName == BuildEntry) continue;
                    string target = Path.GetFullPath(Path.Combine(dir, e.FullName.Replace('/', '\\')));
                    if (!target.StartsWith(root, StringComparison.OrdinalIgnoreCase)) continue;  // 묶음 밖으로 쓰지 않는다
                    if (e.FullName.EndsWith("/")) { Directory.CreateDirectory(target); continue; }
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    Extract(e, target);
                    int pct = done * 100 / total;
                    if (pct != shown) { shown = pct; percent(pct); }
                }
                File.WriteAllText(Path.Combine(dir, ReadyMark), build);  // 다 풀었다는 표시는 맨 마지막에
                percent(100);
            }
            try { File.Delete(lockPath); } catch (Exception) { }
            RemoveOldLater(apps, build);
            return exe;
        }
    }

    static bool Ready(string dir, string exe)
    {
        return File.Exists(Path.Combine(dir, ReadyMark)) && File.Exists(exe);
    }

    // 다른 창(같은 실행 파일을 두 번 누름)이 푸는 중이면 끝날 때까지 기다린다
    static FileStream Lock(string path, Action<string> status)
    {
        Stopwatch waited = Stopwatch.StartNew();
        bool told = false;
        while (true)
        {
            try { return new FileStream(path, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None); }
            catch (IOException)
            {
                if (waited.Elapsed > TimeSpan.FromMinutes(10)) throw;
                if (!told) { status("다른 창에서 준비하는 중입니다. 잠시만 기다려 주세요."); told = true; }
                Thread.Sleep(500);
            }
        }
    }

    // 백신이 막 쓴 파일을 검사하느라 잠깐 붙잡고 있으면 덮어쓰기가 막힌다 — 조금 기다렸다 다시 쓴다
    static void Extract(ZipArchiveEntry e, string target)
    {
        for (int attempt = 1; ; attempt++)
        {
            try { e.ExtractToFile(target, true); return; }
            catch (IOException) { if (attempt >= 8) throw; }
            catch (UnauthorizedAccessException) { if (attempt >= 8) throw; }
            Thread.Sleep(250 * attempt);
        }
    }

    // 예전 판은 지운다(켜는 것을 늦추지 않게 뒤에서). 그 판이 아직 켜져 있으면 남겨 두고 다음에 지운다.
    static void RemoveOldLater(string apps, string keep)
    {
        var t = new Thread(delegate() { try { RemoveOld(apps, keep); } catch (Exception) { } });
        t.IsBackground = true;
        t.Start();
    }

    static void RemoveOld(string apps, string keep)
    {
        foreach (string d in Directory.GetDirectories(apps))
        {
            string name = Path.GetFileName(d);
            if (string.Equals(name, keep, StringComparison.OrdinalIgnoreCase) || Locked(d + ".lock") || InUse(d)) continue;
            try { Directory.Delete(d, true); } catch (Exception) { }
        }
        foreach (string f in Directory.GetFiles(apps, "*.lock"))
        {
            if (string.Equals(Path.GetFileName(f), keep + ".lock", StringComparison.OrdinalIgnoreCase)) continue;
            try { File.Delete(f); } catch (Exception) { }  // 다른 창이 쥐고 있으면 지워지지 않는다
        }
    }

    // 다른 판을 푸는 창이 잠가 둔 폴더는 건드리지 않는다
    static bool Locked(string lockPath)
    {
        if (!File.Exists(lockPath)) return false;
        try { using (new FileStream(lockPath, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) return false; }
        catch (IOException) { return true; }
        catch (UnauthorizedAccessException) { return true; }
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
}
