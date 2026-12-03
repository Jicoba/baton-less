// Windows API 부르기(P/Invoke) — 명령 창 붙이기 · 창 앞으로 · 제목 줄 색 · 작업 개체(실행기가 꺼지면 앱도 함께 꺼지게).
using System;
using System.Diagnostics;
using System.Runtime.InteropServices;

static class Native
{
    public const int AttachParentProcess = -1;
    public const int AsfwAny = -1;

    [DllImport("kernel32.dll")] public static extern bool AttachConsole(int processId);
    [DllImport("kernel32.dll")] public static extern bool AllocConsole();
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] public static extern IntPtr LoadLibrary(string path);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool AllowSetForegroundWindow(int processId);
    [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribute, ref int value, int size);

    const int DwmwaUseImmersiveDarkMode = 20;  // Windows 10 20H1 이상
    const int DwmwaCaptionColor = 35;          // Windows 11

    /// <summary>제목 줄을 화면 밝기에 맞춘다(어두운 화면 · 바탕색). 지원하지 않는 Windows 에서는 아무 일도 하지 않는다.</summary>
    public static void TitleBar(IntPtr hwnd, bool dark, int r, int g, int b)
    {
        try
        {
            int on = dark ? 1 : 0;
            DwmSetWindowAttribute(hwnd, DwmwaUseImmersiveDarkMode, ref on, 4);
            int color = r | (g << 8) | (b << 16);  // COLORREF 0x00BBGGRR
            DwmSetWindowAttribute(hwnd, DwmwaCaptionColor, ref color, 4);
        }
        catch (Exception) { }
    }

    // ── 작업 개체: 이 안의 프로세스(앱 · 내장 DB)는 실행기가 어떻게 꺼지든(작업 관리자 포함) 함께 끝난다.
    //    BREAKAWAY_OK: 앱과 따로 도는 LLM 서버 · Ollama 는 빠져나갈 수 있게(app/llm/server_proc.py 가 CREATE_BREAKAWAY_FROM_JOB 로 띄움).
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr CreateJobObject(IntPtr attributes, string name);
    [DllImport("kernel32.dll")] static extern bool SetInformationJobObject(IntPtr job, int infoClass, ref ExtendedLimit info, int size);
    [DllImport("kernel32.dll", SetLastError = true)] static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);

    const int JobObjectExtendedLimitInformation = 9;
    const uint LimitBreakawayOk = 0x0800;
    const uint LimitKillOnJobClose = 0x2000;

    [StructLayout(LayoutKind.Sequential)]
    struct BasicLimit
    {
        public long PerProcessUserTimeLimit, PerJobUserTimeLimit;
        public uint LimitFlags;
        public UIntPtr MinimumWorkingSetSize, MaximumWorkingSetSize;
        public uint ActiveProcessLimit;
        public UIntPtr Affinity;
        public uint PriorityClass, SchedulingClass;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct IoCounters
    {
        public ulong ReadOperationCount, WriteOperationCount, OtherOperationCount, ReadTransferCount, WriteTransferCount, OtherTransferCount;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct ExtendedLimit
    {
        public BasicLimit Basic;
        public IoCounters Io;
        public UIntPtr ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed;
    }

    static IntPtr job = IntPtr.Zero;

    /// <summary>프로세스를 작업 개체에 넣는다(실패해도 앱은 그대로 돈다 — 실행기가 비정상으로 꺼질 때만 앱이 남는다).</summary>
    public static void KeepWithLauncher(Process p)
    {
        try
        {
            if (job == IntPtr.Zero)
            {
                IntPtr j = CreateJobObject(IntPtr.Zero, null);
                if (j == IntPtr.Zero) return;
                var info = new ExtendedLimit();
                info.Basic.LimitFlags = LimitKillOnJobClose | LimitBreakawayOk;
                if (!SetInformationJobObject(j, JobObjectExtendedLimitInformation, ref info, Marshal.SizeOf(typeof(ExtendedLimit)))) return;
                job = j;  // 실행기가 끝날 때 운영체제가 닫는다 → 안의 프로세스도 끝남
            }
            AssignProcessToJobObject(job, p.Handle);
        }
        catch (Exception) { }
    }
}
