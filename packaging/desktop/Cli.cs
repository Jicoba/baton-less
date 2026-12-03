// 명령으로 쓸 때(Baton-less.exe status · stop · reset · llm-server · serve …): 창 없이 명령 창에 붙어 baton.exe 를 그대로 돌린다.
//   실행 파일은 창 프로그램(winexe)이라 명령 창(cmd · PowerShell)이 끝날 때까지 기다리지 않는다 — 출력이 프롬프트 뒤에 붙을 수 있다.
//   기다리게 하려면: start /wait Baton-less.exe status (PowerShell: Start-Process -Wait -NoNewWindow Baton-less.exe status)
//   serve: 예전처럼 창 없이 서버만 켜고 기본 브라우저로 연다(서버 PC · 원격 접속용).
using System;
using System.Diagnostics;
using System.Text;

static class Cli
{
    // packaging/baton_entry.py 가 받는 명령(APP_COMMANDS · llm-server · serve)
    static readonly string[] Commands = { "status", "stop", "reset", "ask", "download-model", "download-llm", "llm-server", "serve", "--help", "-h" };

    public static bool IsCommand(string[] args)
    {
        foreach (string a in args)
            foreach (string c in Commands)
                if (string.Equals(a, c, StringComparison.OrdinalIgnoreCase)) return true;
        return false;
    }

    public static int Run(string self, string[] args)
    {
        bool own = !Native.AttachConsole(Native.AttachParentProcess);
        if (own) Native.AllocConsole();  // 더블클릭(바로 가기의 인자)으로 켰으면 새 창을 연다
        try { Console.OutputEncoding = new UTF8Encoding(false); } catch (Exception) { }
        Console.WriteLine();
        if (Bundle.InTempFolder(self))
        {
            Console.WriteLine("  압축 파일 안에서 바로 실행했습니다. 압축을 푼 뒤 Baton-less.exe 를 실행하세요.");
            return 2;
        }
        string home = Bundle.PickHome(self);
        string exe;
        try
        {
            exe = Bundle.Prepare(self, home, delegate(string s) { Console.WriteLine("  " + s); },
                                 delegate(int p) { Console.Write("\r  " + p + "%   "); });
        }
        catch (Exception e)
        {
            Console.WriteLine();
            Console.WriteLine("  Baton-less 를 준비하지 못했습니다: " + e.Message);
            Console.WriteLine("  자료 폴더: " + home);
            return 1;
        }
        var psi = new ProcessStartInfo(exe, JoinArgs(args));
        psi.UseShellExecute = false;
        psi.WorkingDirectory = home;
        psi.EnvironmentVariables["BATON_HOME"] = home;
        psi.EnvironmentVariables["BATON_LAUNCHER"] = self;
        Console.CancelKeyPress += delegate(object sender, ConsoleCancelEventArgs e) { e.Cancel = true; };  // Ctrl+C 는 앱이 받아 정상 종료한다
        int code;
        using (Process p = Process.Start(psi))
        {
            p.WaitForExit();
            code = p.ExitCode;
        }
        if (own)
        {
            Console.WriteLine();
            Console.WriteLine("  창을 닫으려면 아무 키나 누르세요.");
            try { Console.ReadKey(true); } catch (InvalidOperationException) { }
        }
        return code;
    }

    /// <summary>Windows 명령줄 규칙대로 인자를 다시 잇는다(공백·따옴표가 든 인자).</summary>
    public static string JoinArgs(string[] args)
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
