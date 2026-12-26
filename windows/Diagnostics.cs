using System;
using System.Runtime.InteropServices;
using System.Threading;
using System.Web.Script.Serialization;
using UIA;

// Only aggregate properties of Skydive controls, never names, values or handles.
internal sealed class ControlCounts {
    public int hidden_edits, hidden_buttons, other_buttons, id_only, name_only;
    public bool editor, value_pattern, editor_enabled, other_edit, send;
    public bool writable, draft, expand, invoke, enabled, same_root, multiple, direct, background, focused;
    public string diagnosis;
    internal static bool SendId(string id) {
        return (id=="Send" || id=="Submit" || id=="SendButton" ||
           id=="SubmitButton" || id=="SendTask" || id=="SubmitTask" || id=="TaskSend" ||
           id=="SendAction" || id=="SubmitAction");
    }
    internal static bool SendName(string name) {
        return (name=="Send" || name=="Submit" || name=="Send task" || name=="Submit task" ||
            name=="Send message" || name=="Submit request" ||
            name=="보내기" || name=="전송" || name=="제출" || name=="发送" || name=="提交");
    }
    internal void Observe(IUIAutomationElement e) {
        int type=e.CurrentControlType;
        if(type!=50004 && type!=50000) return;
        var rect=e.CurrentBoundingRectangle;
        if(e.CurrentIsOffscreen!=0 || rect.right<=rect.left || rect.bottom<=rect.top) {
            if(type==50004) hidden_edits++; else hidden_buttons++;
        } else if(type==50000) {
            bool id=SendId(e.CurrentAutomationId), name=SendName(e.CurrentName);
            if(id && !name) id_only++;
            else if(!id && name) name_only++;
            else if(!id) other_buttons++;
        }
    }
}

internal static class Diagnostics {
    sealed class Report {
        public ControlCounts before;
        public bool foreground_changed, focus_changed, focus_unknown, input_changed;
        public string reason;
    }

    // Poll even while a synchronous UIA call is in progress. This is sampling,
    // not a keyboard hook or a guarantee against sub-sample focus changes.
    sealed class Watch : IDisposable {
        readonly IntPtr foreground=Native.Foreground(), focus=Native.KeyboardFocus();
        readonly uint? stamp=Native.InputTime();
        readonly Thread thread;
        volatile bool stop;
        internal volatile bool moved, changed, unknown, input;
        internal Watch() {
            Sample();
            thread=new Thread(delegate() { while(!stop) { Sample(); Thread.Sleep(15); } });
            thread.IsBackground=true;
            thread.Start();
        }
        internal void Sample() {
            var f=Native.Foreground();
            var k=Native.KeyboardFocus();
            if(!stamp.HasValue || Native.InputTime()!=stamp) input=true;
            if(f!=foreground) moved=true;
            if(k!=focus) changed=true;
            if(f==IntPtr.Zero || k==IntPtr.Zero) unknown=true;
        }
        internal bool Interrupted {
            get { Sample(); return moved || changed || unknown || input; }
        }
        internal void Copy(Report report) {
            Sample();
            report.input_changed=input;
            report.foreground_changed=moved;
            report.focus_changed=changed;
            report.focus_unknown=unknown;
        }
        public void Dispose() { stop=true; thread.Join(); }
    }

    // Submission still uses the original Client.Read unchanged. Count the
    // filter misses separately, without retrieving any editor content here.
    static void Observe(int pid,Report report,Watch watch) {
        var client=new Client(pid);
        var s=client.Read();
        if(s.Blocked) throw new UnauthorizedAccessException();
        if(s.Incomplete) { report.reason="incomplete_tree"; return; }
        if(watch.Interrupted) return;
        var c=new ControlCounts();
        c.diagnosis=s.Diagnosis;
        c.editor=s.Field!=null;
        c.value_pattern=s.Value!=null;
        c.editor_enabled=c.editor && s.Field.CurrentIsEnabled!=0;
        c.other_edit=s.OtherEdit;
        c.send=s.SendButton!=null;
        c.writable=s.State=="idle" && c.editor && c.value_pattern && !s.ReadOnly;
        c.draft=s.HasDraft;
        c.expand=s.OpenButton!=null;
        c.multiple=s.MultipleSend;
        c.background=Native.Background(pid);
        c.focused=c.editor && s.Field.CurrentHasKeyboardFocus!=0;
        if(c.send) {
            c.same_root=s.SendRoot==s.Root;
            c.enabled=s.SendButton.CurrentIsEnabled!=0;
            c.invoke=s.SendButton.GetCurrentPattern(10000) is IUIAutomationInvokePattern;
        }
        c.direct=s.CanInvoke;
        foreach(var h in Native.Windows(pid)) {
            if(watch.Interrupted) return;
            string cls=Native.Class(h);
            if(cls.StartsWith("OpenAI.Skydive.Taskbar.",StringComparison.Ordinal) ||
               cls=="tooltips_class32" || cls=="#32768" || cls=="IME" ||
               cls=="OpenAI.Skydive.Overlay") continue;
            int count=0;
            foreach(var node in client.Nodes(h)) {
                if(watch.Interrupted) return;
                if(++count>320) { report.reason="incomplete_tree"; return; }
                c.Observe(node);
            }
        }
        report.before=c;
        report.reason="observed";
    }

    internal static string Read() {
        Native.SetProcessDpiAwarenessContext((IntPtr)(-4));
        int pid=Native.ClientPid();
        if(pid==0) return "closed";
        if(Native.UIAccess(pid)!=true) return "access_denied";
        if(!Native.HasDesktop()) return "desktop_locked";
        var report=new Report();
        var watch=new Watch();
        using(watch) {
            try {
                if(!watch.Interrupted) Observe(pid,report,watch);
            } catch(UnauthorizedAccessException) { return "access_denied"; }
              catch(COMException e) {
                return e.ErrorCode==unchecked((int)0x80070005)?"access_denied":"inspection_failed";
            }
        }
        watch.Copy(report);
        if(report.input_changed) report.reason="input_resumed";
        else if(report.foreground_changed || report.focus_changed || report.focus_unknown)
            report.reason="focus_unstable";
        return new JavaScriptSerializer().Serialize(report);
    }
}
