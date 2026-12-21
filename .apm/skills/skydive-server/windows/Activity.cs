using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Threading;
using Microsoft.Win32;
using UIA;

// Inspect capture sessions and their endpoint meters. Never open a capture stream.
internal static class Capture {
    [ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class Enumerator {}
    [ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Devices { void EnumAudioEndpoints(int flow,int mask,out Collection list); }
    [ComImport, Guid("0BD7A1BE-7A1A-44DB-8397-CC5392387B5E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Collection { void GetCount(out uint n); void Item(uint i,out Device device); }
    [ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Device { void Activate(ref Guid iid,int context,IntPtr args,[MarshalAs(UnmanagedType.IUnknown)] out object value); }
    [ComImport, Guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Manager { void Skip1(); void Skip2(); void GetSessionEnumerator(out Sessions sessions); }
    [ComImport, Guid("E2F5BB11-0570-40CA-ACDD-3AA01277DEE8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Sessions { void GetCount(out int n); void GetSession(int i,[MarshalAs(UnmanagedType.IUnknown)] out object session); }
    [ComImport, Guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Session {
        void GetState(out int state);
        void Skip1(); void Skip2(); void Skip3(); void Skip4(); void Skip5(); void Skip6();
        void Skip7(); void Skip8(); void Skip9(); void Skip10();
        [PreserveSig] int GetProcessId(out uint pid);
    }
    [ComImport, Guid("C02216F6-8C67-4B5B-9D00-D008E73E0064"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Meter { void GetPeakValue(out float peak); }

    // The consent record is a second check, not evidence of silence.
    internal static long Epoch() {
        using(var key=Registry.CurrentUser.OpenSubKey(
            @"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone\"+Native.Package)) {
            if(key==null) return -1;
            long start=(long)key.GetValue("LastUsedTimeStart",-1L);
            long stop=(long)key.GetValue("LastUsedTimeStop",-1L);
            if(start<=0 || stop<0) return -1;
            return stop<start ? start : 0;
        }
    }
    internal static string Sample(int pid,int milliseconds) {
        long epoch=Epoch();
        if(epoch<0) return "unknown";
        Collection list;
        ((Devices)new Enumerator()).EnumAudioEndpoints(1,1,out list);
        uint count; list.GetCount(out count);
        Meter meter=null;
        for(uint i=0;i<count;i++) {
            Device device; list.Item(i,out device);
            Guid iid=typeof(Manager).GUID;
            object obj; device.Activate(ref iid,23,IntPtr.Zero,out obj);
            Sessions sessions; ((Manager)obj).GetSessionEnumerator(out sessions);
            int n; sessions.GetCount(out n);
            for(int j=0;j<n;j++) {
                object entry; sessions.GetSession(j,out entry);
                var session=(Session)entry;
                int state; session.GetState(out state);
                if(state!=1) continue;
                uint owner;
                if(session.GetProcessId(out owner)!=0) return "unknown";
                if(owner!=pid) continue;
                if(meter!=null || epoch==0) return "unknown";
                iid=typeof(Meter).GUID;
                device.Activate(ref iid,23,IntPtr.Zero,out obj);
                meter=(Meter)obj;
            }
        }
        if(meter==null) return epoch==0?"off":"unknown";
        if(milliseconds==0) return Epoch()==epoch?"on":"unknown";
        int peaks=0;
        var clock=Stopwatch.StartNew();
        do {
            float peak; meter.GetPeakValue(out peak);
            if(!(peak>=0 && peak<=1)) return "unknown";
            if(peak>=0.02f && ++peaks>=2) return "sound";
            Thread.Sleep(25);
        } while(clock.ElapsedMilliseconds<milliseconds);
        return Epoch()==epoch?"quiet":"unknown";
    }
}

internal static class Activity {
    internal static string Run(string action,string expected) {
        Native.SetProcessDpiAwarenessContext((IntPtr)(-4));
        int pid=Native.ClientPid();
        if(pid==0) return "absent";
        if(action=="listen") {
            // Parent owns the pipe. Exit even if the broker is terminated abruptly.
            var watcher=new Thread(delegate() { Console.ReadLine(); Environment.Exit(0); });
            watcher.IsBackground=true;
            watcher.Start();
            while(true) {
                string sample=Capture.Sample(pid,1000);
                if(sample!="sound" && sample!="quiet") return sample;
                Console.WriteLine(sample);
                Console.Out.Flush();
                if(sample=="sound") Thread.Sleep(100);
            }
        }
        if(action=="meter") return Capture.Sample(pid,1000);
        // Resolve actual Skydive capture before consulting any window or task state.
        long epoch=Capture.Epoch();
        string capture=Capture.Sample(pid,0);
        if(capture!="on") return capture;
        if(epoch<=0 || Capture.Epoch()!=epoch) return "unknown";
        if(!Native.HasDesktop() || Native.UIAccess(pid)!=true) return "unknown";
        var s=new Client(pid).Read();
        if(s.Setup || s.Blocked || s.Incomplete || s.Ambiguous || s.OtherEdit ||
           (s.HasEditor && s.Value==null)) return "unknown";
        if(s.HasDraft) return "draft";
        if(!s.Window || s.State=="unknown") return "unknown";
        string mark;
        using(var store=new TaskStore(TaskStore.Locate())) {
            if(store.Unfinished()) return "busy";
            mark=store.ActivityMark();
        }
        if(s.StopButton==null || (s.State!="active" && s.State!="working")) return "busy";
        string token=Ticket.Hash(pid+"|"+s.MainWindow+"|"+epoch+"|"+mark);
        if(action=="observe") return "voice "+token;
        if(action!="halt" || expected!=token || !Native.IsOfficial(pid)) return "changed";
        if(Capture.Sample(pid,150)!="quiet") return "changed";
        var fresh=new Client(pid).Read();
        if(fresh.HasDraft || fresh.Ambiguous || fresh.Incomplete || fresh.Blocked ||
           fresh.State!=s.State || fresh.MainWindow!=s.MainWindow || fresh.OtherEdit ||
           (fresh.HasEditor && fresh.Value==null) || Capture.Epoch()!=epoch) return "changed";
        using(var store=new TaskStore(TaskStore.Locate())) {
            if(store.Unfinished() || store.ActivityMark()!=mark) return "changed";
        }
        var button=fresh.StopButton;
        if(button==null || button.CurrentProcessId!=pid || button.CurrentIsEnabled==0 ||
           button.CurrentIsOffscreen!=0 || Capture.Epoch()!=epoch) return "changed";
        var pattern=button.GetCurrentPattern(10000) as IUIAutomationInvokePattern;
        if(pattern==null) return "unsupported";
        pattern.Invoke();
        return "requested";
    }
}
