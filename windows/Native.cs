using System;
using System.Text;
using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.InteropServices;

internal static class Native {
    internal const string Package = "OpenAI.Codex_2p2nqsd0c76g0";
    [StructLayout(LayoutKind.Sequential)]
    internal struct Rect { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)]
    struct GuiInfo {
        public int size, flags;
        public IntPtr active, focus, capture, menuOwner, moveSize, caret;
        public Rect caretBounds;
    }
    internal delegate bool Visit(IntPtr hwnd,IntPtr p);
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode)] static extern int GetPackageFamilyName(IntPtr p,ref uint sz,StringBuilder name);
    [DllImport("kernel32.dll")] static extern IntPtr OpenProcess(int access,bool inherit,int pid);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
    [DllImport("advapi32.dll")] static extern bool OpenProcessToken(IntPtr p,int access,out IntPtr token);
    [DllImport("advapi32.dll")] static extern bool GetTokenInformation(IntPtr t,int cls,out int value,int size,out int length);
    [DllImport("user32.dll")] static extern bool EnumWindows(Visit v,IntPtr p);

    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out int pid);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h,StringBuilder text,int size);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h,StringBuilder text,int size);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern IntPtr OpenInputDesktop(uint flags,bool inherit,uint access);
    [DllImport("user32.dll")] static extern bool CloseDesktop(IntPtr desktop);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool GetUserObjectInformation(IntPtr obj,int info,StringBuilder name,int size,out int needed);
    [DllImport("user32.dll")] internal static extern bool GetWindowRect(IntPtr h,out Rect bounds);

    [DllImport("user32.dll")] internal static extern bool SetProcessDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] static extern bool GetGUIThreadInfo(uint tid,ref GuiInfo info);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool PostMessage(IntPtr h,uint msg,IntPtr key,IntPtr flags);
    [DllImport("dwmapi.dll")] static extern int DwmGetWindowAttribute(IntPtr h,int attribute,out int result,int size);

    internal static int Pid(IntPtr h) { int id; GetWindowThreadProcessId(h,out id); return id; }
    internal static string Title(IntPtr h) { var s=new StringBuilder(512); GetWindowText(h,s,512); return s.ToString(); }
    internal static string Class(IntPtr h) { var s=new StringBuilder(256); GetClassName(h,s,256); return s.ToString(); }
    internal static bool HasDesktop() {
        if (!Environment.UserInteractive) return false;
        var h=OpenInputDesktop(0,false,1);
        if(h==IntPtr.Zero) return false;
        try {
            int n;
            var s=new StringBuilder(256);
            return GetUserObjectInformation(h,2,s,512,out n) && String.Equals(s.ToString(),"Default",StringComparison.OrdinalIgnoreCase);
        } finally { CloseDesktop(h); }
    }
    internal static bool IsOfficial(int pid) {
        IntPtr p=OpenProcess(0x1000,false,pid);
        if(p==IntPtr.Zero) return false;
        try {
            var name=new StringBuilder(256); uint n=256;
            return GetPackageFamilyName(p,ref n,name)==0 && name.ToString()==Package;
        } finally { CloseHandle(p); }
    }
    internal static bool? UIAccess(int pid) {
        IntPtr p=OpenProcess(0x1000,false,pid), token=IntPtr.Zero;
        if(p==IntPtr.Zero) return null;
        try {
            int value, length;
            if(!OpenProcessToken(p,8,out token) || !GetTokenInformation(token,26,out value,4,out length)) return null;
            return value==1;
        } finally { if(token!=IntPtr.Zero) CloseHandle(token); CloseHandle(p); }
    }
    internal static int ClientPid() {
        int session=Process.GetCurrentProcess().SessionId;
        var ids=new List<int>();
        foreach (var p in Process.GetProcessesByName("Skydive")) using(p) {
            try { if (IsOfficial(p.Id) && p.SessionId==session) ids.Add(p.Id); }
            catch (InvalidOperationException) { }
        }
        if (ids.Count>1) throw new InvalidOperationException("检测到多个 Skydive 实例，请只保留一个。");
        return ids.Count==0 ? 0 : ids[0];
    }
    internal static List<IntPtr> Windows(int pid) {
        var result=new List<IntPtr>();
        EnumWindows(delegate(IntPtr h,IntPtr arg){
            if((pid==0 || Pid(h)==pid) && IsWindowVisible(h)) {
                // Keep an iconic taskbar proxy as evidence only. Client.Read
                // never inspects or invokes controls on this window.
                if(Class(h).StartsWith("OpenAI.Skydive.Taskbar.",StringComparison.Ordinal)) {
                    result.Add(h);
                    return true;
                }
                if(IsIconic(h)) return true;
                int cloaked;
                if(DwmGetWindowAttribute(h,14,out cloaked,4)!=0 || cloaked==0) result.Add(h);
            }
            return true;
        },IntPtr.Zero);
        return result;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct LastInput { public uint size, time; }
    [DllImport("user32.dll")] static extern bool GetLastInputInfo(ref LastInput input);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hwnd);

    // Session-wide last input time only. Never record characters or mouse positions.
    internal static uint? InputTime() {
        var input=new LastInput {size=8};
        if(!GetLastInputInfo(ref input)) return null;
        return input.time;
    }
    internal static bool Quiet() {
        var stamp=InputTime();
        if(!stamp.HasValue || unchecked(Environment.TickCount-(int)stamp.Value)<3000) return false;
        foreach(int key in new int[]{1,2,4,16,17,18,91,92})
            if(GetAsyncKeyState(key)<0) return false;
        return true;
    }
    // Compare handles locally. No window identity leaves the adapter.
    internal static IntPtr KeyboardFocus() {
        var info=new GuiInfo {size=Marshal.SizeOf(typeof(GuiInfo))};
        return GetGUIThreadInfo(0,ref info) ? info.focus : IntPtr.Zero;
    }
    internal static bool Background(int pid) {
        IntPtr fg=GetForegroundWindow();
        return fg!=IntPtr.Zero && Pid(fg)!=pid;
    }

    // Only return focus if our operation took it and no new input intervened.
    internal static void ReturnFocus(int pid,IntPtr previous,int owner,uint? stamp) {
        if(previous==IntPtr.Zero || owner==0 || owner==pid || !stamp.HasValue ||
           Pid(previous)!=owner || !IsWindowVisible(previous) || IsIconic(previous) ||
           !IsOfficial(pid) || Pid(GetForegroundWindow())!=pid || InputTime()!=stamp) return;
        SetForegroundWindow(previous);
    }
    internal static IntPtr Foreground() { return GetForegroundWindow(); }

    // Never send a global key. Recheck the foreground app and its focused child.
    internal static bool Submit(int pid, IntPtr root,uint? stamp) {
        int owner;
        var info=new GuiInfo {size=Marshal.SizeOf(typeof(GuiInfo))};
        var fg=GetForegroundWindow();
        var thread=GetWindowThreadProcessId(fg,out owner);
        if(owner!=pid || fg!=root || !IsOfficial(pid) || !GetGUIThreadInfo(thread,ref info) ||
            info.focus==IntPtr.Zero || Pid(info.focus)!=pid || info.menuOwner!=IntPtr.Zero) return false;
        foreach(int key in new int[]{16,17,18,91,92}) if (GetAsyncKeyState(key)<0) return false;
        if(!stamp.HasValue || InputTime()!=stamp || !Quiet()) return false;
        if(!PostMessage(info.focus,0x100,(IntPtr)13,(IntPtr)0x001C0001)) return false;
        PostMessage(info.focus,0x101,(IntPtr)13,(IntPtr)0xC01C0001L);
        return true;
    }
}
