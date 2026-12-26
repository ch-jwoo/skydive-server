using System;
using System.IO;
using System.Text;
using System.Runtime.InteropServices;

[ComImport, Guid("45BA127D-10A8-46EA-8AB7-56EA9078943C")]
internal class ActivationManager {}

[ComImport, Guid("2e941141-7f97-4756-ba1d-9decde894a3d"),
 InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
internal interface IActivationManager {
    void ActivateApplication([MarshalAs(UnmanagedType.LPWStr)] string app,
        [MarshalAs(UnmanagedType.LPWStr)] string args,
        uint options,out uint pid);
}

internal static class Dispatch {
    static string Bookmark(int pid) {
        IntPtr window=Native.Foreground();
        int owner=Native.Pid(window);
        uint? stamp=Native.InputTime();
        if(window==IntPtr.Zero || owner==0 || owner==pid || !stamp.HasValue) return "";
        return " "+window.ToInt64()+" "+owner+" "+stamp.Value;
    }

    // No ticket, editor writes or keystrokes in this path.
    static string Panel(string action) {
        Native.SetProcessDpiAwarenessContext((IntPtr)(-4));
        int pid=Native.ClientPid();
        if(pid==0) return "closed";
        if(Native.UIAccess(pid)!=true) return "access_denied";
        if(!Native.HasDesktop()) return "desktop_locked";
        if((action=="activate" || action=="expand") &&
           !Focus.WaitIdle(Native.Quiet,System.Threading.Thread.Sleep)) return "user_active";
        var s=new Client(pid).Read();
        if(action=="capability") return s.Diagnosis!="editable"?"unavailable":(s.CanInvoke?"invoke":"idle_focus");
        // SavedDraft may be visible before the editor. Only an unambiguous idle
        // expand button may be invoked in that case. Never edit from Panel.
        if(s.HasDraft && !(s.State=="idle" && s.Diagnosis=="panel_collapsed"))
            return "draft_present";
        if(action=="inspect") return s.Diagnosis;
        if(action=="activate" && s.Diagnosis=="taskbar_only") {
            if(!Native.Quiet()) return "user_active";
            string bookmark=Bookmark(pid);
            uint activated;
            try {
                ((IActivationManager)new ActivationManager()).ActivateApplication(Native.Package+"!Skydive","",0,out activated);
            } catch(COMException) { return "activation_failed"; }
            return "activated"+bookmark;
        }
        if(action=="expand" && s.Diagnosis=="panel_collapsed") {
            var button=s.OpenButton.GetCurrentPattern(10000) as UIA.IUIAutomationInvokePattern;
            if(button==null) return "cannot_expand";
            if(!Native.Quiet()) return "user_active";
            string bookmark=Bookmark(pid);
            button.Invoke();
            return "expanded"+bookmark;
        }
        return s.Diagnosis;
    }

    internal static bool Owned(Ticket t,string text) {
        return !String.IsNullOrEmpty(text) && Ticket.Hash(text)==t.RequestHash;
    }
    static string Run(string action,string id) {
        if(action=="diagnose-write") return "write_disabled";
        if(action=="diagnose") return Diagnostics.Read();
        if(action=="listen" || action=="observe" || action=="meter" || action=="halt") return Activity.Run(action,id);
        if(action=="capability" || action=="inspect" || action=="activate" || action=="expand") return Panel(action);
        if(action=="prepare") {
            string task=Console.In.ReadToEnd();
            if(String.IsNullOrWhiteSpace(task) || task.Length>800 || task.Trim()!=task ||
               task.StartsWith("-") || Array.Exists(task.ToCharArray(),Char.IsControl)) return "invalid";
            Directory.CreateDirectory(Ticket.Root);
            if((File.GetAttributes(Ticket.Root)&FileAttributes.ReparsePoint)!=0) return "invalid";
            using(var store=new TaskStore(TaskStore.Locate())) {
                string request;
                var item=Ticket.Create(task,store,false,out request);
                item.Save(true);
                return item.Id+" "+Convert.ToBase64String(Encoding.UTF8.GetBytes(request));
            }
        }
        var t=Ticket.Load(id);
        if(action=="progress") {
            using(var store=new TaskStore(TaskStore.Locate())) {
                var match=t.Match(store.Read(t));
                if(match==null) return "missing";
                return match.id.ToString(System.Globalization.CultureInfo.InvariantCulture)+" "+
                    store.Progress(match.id).ToString(System.Globalization.CultureInfo.InvariantCulture);
            }
        }
        if(action=="verify") return Owned(t,Console.In.ReadToEnd())?"match":"mismatch";
        using(var gate=File.Open(Path.Combine(Ticket.Root,"send.lock"),FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None))
        using(var db=new TaskStore(TaskStore.Locate())) {
            t=Ticket.Load(id);
            var row=t.Match(db.Read(t));
            var draft=new Draft(t,Ticket.Root);
            if(action=="complete") {
                string answer;
                // Match and decode independently under the send lock. No editor writes.
                return draft.Complete(t.Decode(row,out answer));
            }
            Native.SetProcessDpiAwarenessContext((IntPtr)(-4));
            int pid=Native.ClientPid();
            if(pid==0 || Native.UIAccess(pid)!=true || !Native.HasDesktop()) return "unavailable";
            var client=new Client(pid);
            string marker="Skydive draft test "+t.Tag;
            if(action=="restore") {
                if(!draft.Exists) return "no_backup";
                if(row!=null) {
                    string answer;
                    var state=t.Decode(row,out answer);
                    if(state=="pending") return "restore_pending";
                }
                return client.Restore(draft,t.RequestHash);
            }
            if(action=="clear") {
                if(row!=null) return "already_submitted";
                return client.ClearOwned(t.RequestHash)?"cleared":"preserved";
            }
            if(action=="finish") {
                string answer;
                if(row==null) return "preserved";
                var state=t.Decode(row,out answer);
                if(state!="result" && state!="failed") return "preserved";
                if(draft.Exists) {
                    bool probe=draft.Load()==marker;
                    string restored=client.Restore(draft,t.RequestHash);
                    if(probe && restored=="restored")
                        return client.ClearOwned(Ticket.Hash(marker))?"test_restored_and_cleared":"test_restored";
                    return restored;
                }
                if(!client.Read().HasDraft) return "empty";
                return client.ClearOwned(t.RequestHash)?"cleared":"preserved";
            }
            if((action!="submit" && action!="probe") || row!=null) return "denied";
            var text=Console.In.ReadToEnd();
            if(!Owned(t,text)) return "mismatch";
            if(priorInput.HasValue && Native.InputTime()!=priorInput) return "user_active";
            if(action=="probe" && !client.SeedIfEmpty(marker)) return "not_ready";
            IntPtr previous=Native.Foreground();
            int owner=Native.Pid(previous);
            uint? stamp=Native.InputTime();
            // The broker may have expanded the panel in an earlier adapter call.
            if(owner==pid && prior!=IntPtr.Zero) {
                previous=prior; owner=priorOwner; stamp=priorInput;
            }
            string stage;
            try { stage=client.EnterOnce(text,draft); }
            finally { Native.ReturnFocus(pid,previous,owner,stamp); }
            if(Focus.RestoreAfterWrite(stage) && draft.Exists)
                return client.Restore(draft,t.RequestHash)=="restored"?"not_sent_restored":"not_sent_restore_pending";
            return stage;
        }
    }
    static IntPtr prior;
    static int priorOwner;
    static uint? priorInput;
    [MTAThread]
    public static int Main(string[] args) {
        Console.InputEncoding=new UTF8Encoding(false,true);
        try {
            if(args.Length==5) {
                prior=new IntPtr(long.Parse(args[2]));
                priorOwner=int.Parse(args[3]);
                priorInput=uint.Parse(args[4]);
            }
            Console.WriteLine(Run(args[0],args[1]));
            return 0;
        }
        catch(Exception e) { Console.WriteLine("error_"+e.GetType().Name); return 2; }
    }
}
