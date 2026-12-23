using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Runtime.InteropServices;
using UIA;

internal sealed class Snapshot {
    internal string State="unknown";
    internal bool HasDraft, Stopped, Working, Setup, Ambiguous, HasEditor, ReadOnly, Incomplete, Blocked;
    internal bool Taskbar, Window, OtherEdit;
    internal string Diagnosis {
        get {
            if(State!="unknown" && State!="idle") return State;
            if(Incomplete) return "incomplete_tree";
            if(Ambiguous) return "ambiguous_controls";
            if(HasEditor) return ReadOnly?"readonly":"editable";
            if(OtherEdit) return "unrecognized_editor";
            if(OpenButton!=null) return "panel_collapsed";
            if(!Window) return Taskbar?"taskbar_only":"window_missing";
            return "composer_missing";
        }
    }
    internal IntPtr Root;
    internal IntPtr MainWindow;
    internal IUIAutomationElement StopButton, SendButton;
    internal IntPtr SendRoot;
    internal bool MultipleSend;
    internal bool CanInvoke {
        get { return State=="idle" && Field!=null && Value!=null && !ReadOnly &&
            SendButton!=null && !MultipleSend && !OtherEdit && SendRoot==Root &&
            SendButton.GetCurrentPattern(10000) is IUIAutomationInvokePattern; }
    }
    internal IUIAutomationElement Field, OpenButton;
    internal IUIAutomationValuePattern Value;

    internal void Classify() {
        State = Setup ? "setup_required" : Working ? "working" : Stopped ? "active" : Blocked ? "access_denied" :
            Incomplete || Ambiguous ? "unknown" : HasEditor || OpenButton!=null ? "idle" : "unknown";
    }
    internal bool Ready {
        get { return State=="idle" && !HasDraft && !ReadOnly && (Value!=null || (!HasEditor && OpenButton!=null)); }
    }
}

internal sealed class Client {
    readonly IUIAutomation api=new CUIAutomation8();
    readonly int pid;
    public Client(int id) {
        pid=id;
        var v2=api as IUIAutomation2;
        if (v2!=null) { v2.ConnectionTimeout=1200; v2.TransactionTimeout=1600; }
    }
    internal static bool IsSetup(string title) {
        return String.Equals(title,"Set Up Skydive",StringComparison.OrdinalIgnoreCase) ||
            title=="设置 Skydive" || title=="設定 Skydive";
    }
    static bool IsVisible(IUIAutomationElement e) {
        if (e.CurrentIsOffscreen!=0) return false;
        var rect=e.CurrentBoundingRectangle;
        return rect.right>rect.left && rect.bottom>rect.top;
    }
    internal static bool Editor(int type,string id,string name) {
        return type==50004 && (id=="TaskText" || name=="Control computer" || name=="控制电脑" || name=="控制计算机");
    }
    void Inspect(IUIAutomationElement e,IntPtr root,Snapshot s) {
        if(e.CurrentProcessId!=pid || !IsVisible(e)) return;
        string id=e.CurrentAutomationId, name=e.CurrentName??"";
        int type=e.CurrentControlType;
        if(id=="SavedDraft" && name.Length>0) s.HasDraft=true;
        if(type==50000 && (id=="StopAction" || id=="Stop" || name=="Stop Skydive" || name=="停止 Skydive")) {
            if(s.StopButton!=null && api.CompareElements(s.StopButton,e)==0) s.Ambiguous=true;
            s.StopButton=e;
        }
        if(id=="StopHint" || id=="StopAction" || (type==50000 &&
            (id=="Stop" || name=="Stop Skydive" || name=="停止 Skydive"))) s.Stopped=true;
        if(name=="Working" || name=="正在工作" || name=="工作中") s.Working=true;
        if(type==50000 && (id=="Rest" || name=="Control computer" || name=="控制电脑") && e.CurrentIsEnabled!=0)
        {
            if(s.OpenButton!=null && api.CompareElements(s.OpenButton,e)==0) s.Ambiguous=true;
            s.OpenButton=e;
        }
        // Only a uniquely identified submit control in the editor's own window.
        if(type==50000 && (id=="Send" || id=="Submit" || id=="SendButton" ||
           id=="SubmitButton" || id=="SendTask" || id=="SubmitTask" || id=="TaskSend" ||
           id=="SendAction" || id=="SubmitAction") &&
           (name=="Send" || name=="Submit" || name=="Send task" || name=="Submit task" ||
            name=="Send message" || name=="Submit request" ||
            name=="보내기" || name=="전송" || name=="제출" || name=="发送" || name=="提交")) {
            if(s.SendButton!=null && api.CompareElements(s.SendButton,e)==0) s.MultipleSend=true;
            s.SendButton=e;
            s.SendRoot=root;
        }
        if(type!=50004) return;
        if(!Editor(type,id,name) || e.CurrentIsPassword!=0) { s.OtherEdit=true; return; }
        if (s.Field!=null && api.CompareElements(s.Field,e)==0) { s.Ambiguous=true; return; }
        s.HasEditor=true; s.Field=e; s.Root=root;
        s.Value=e.GetCurrentPattern(10002) as IUIAutomationValuePattern;
        s.ReadOnly=e.CurrentIsEnabled==0 || s.Value==null || s.Value.CurrentIsReadOnly!=0;
        if (s.Value!=null && s.Value.CurrentValue!="") s.HasDraft=true;
    }
    internal IEnumerable<IUIAutomationElement> Nodes(IntPtr root) {
        if(Native.Pid(root)!=pid) yield break;
        var start=api.ElementFromHandle(root);
        if(start==null || start.CurrentProcessId!=pid) yield break;
        yield return start;
        var children=start.FindAll(TreeScope.TreeScope_Descendants,api.CreateTrueCondition());
        for(int i=0;i<Math.Min(children.Length,320);++i) {
            var e=children.GetElement(i);
            if(e.CurrentProcessId==pid) yield return e;
        }
    }
    internal Snapshot Read() {
        var s=new Snapshot();
        if(pid==0 || !Native.IsOfficial(pid)) { s.State="closed"; return s; }
        var wins=Native.Windows(pid);
        foreach (var h in wins) if(IsSetup(Native.Title(h))) {s.Setup=true; s.Classify(); return s;}
        foreach(var h in wins) {
            string cls=Native.Class(h);
            if(cls.StartsWith("OpenAI.Skydive.Taskbar.",StringComparison.Ordinal)) {
                s.Taskbar=true;
                continue;
            }
            if (cls=="tooltips_class32" || cls=="#32768" || cls=="IME") continue;

            if(cls=="OpenAI.Skydive.Overlay") continue;
            s.Window=true;
            if(cls=="WinUIDesktopWin32WindowClass" && Native.Title(h)=="Skydive") {
                if(s.MainWindow!=IntPtr.Zero) s.Ambiguous=true;
                s.MainWindow=h;
            }
            try {
                var nodes=Nodes(h).ToList();
                if(nodes.Count>320) s.Incomplete=true;
                foreach(var e in nodes) Inspect(e,h,s);
                if(nodes.Count==1 && cls=="WinUIDesktopWin32WindowClass" && Native.Title(h)=="Skydive" &&
                    !new System.Security.Principal.WindowsPrincipal(System.Security.Principal.WindowsIdentity.GetCurrent()).IsInRole(
                         System.Security.Principal.WindowsBuiltInRole.Administrator)) s.Blocked=true;
                Native.Rect r;
                if (!s.HasEditor && s.OpenButton==null && Native.GetWindowRect(h,out r) &&
                    r.Right-r.Left>50 && r.Bottom-r.Top>15 && r.Bottom-r.Top<650) {
                    var pt=new tagPOINT {x=(r.Left+r.Right)/2,y=(r.Top+r.Bottom)/2};
                    var hit=api.ElementFromPoint(pt);
                    if (hit!=null && hit.CurrentProcessId==pid) Inspect(hit,h,s);
                }
            } catch (UnauthorizedAccessException) { s.Blocked=true; }
            catch (COMException) { s.Incomplete=true; }
        }
        s.Classify();
        return s;
    }
    bool Focused(Snapshot s) {
        var focus=api.GetFocusedElement();
        return focus!=null && focus.CurrentProcessId==pid && s.Field!=null &&
            s.Field.CurrentHasKeyboardFocus!=0 && api.CompareElements(s.Field,focus)!=0;
    }
    // Server extension: never clear a field based on a prefix or a task name.
    Snapshot Expand() {
        var s=Read();
        if(s.State!="idle") return s;
        if(s.Field==null && s.OpenButton!=null) {
            var open=s.OpenButton.GetCurrentPattern(10000) as IUIAutomationInvokePattern;
            if(open==null || !Native.Quiet()) return s;
            open.Invoke();
            for(int i=0;i<25 && s.Field==null;++i) {
                Thread.Sleep(120);
                s=Read();
                if(s.Working || s.Stopped || s.Blocked) break;
            }
        }
        return s;
    }
    static bool Editable(Snapshot s) {
        return s.State=="idle" && !s.ReadOnly && s.Field!=null && s.Value!=null;
    }
    internal bool ClearOwned(string hash) {
        var s=Read();
        if(!s.HasDraft || s.State!="idle") return false;
        s=Expand();
        if(!Editable(s) || !s.HasDraft || Ticket.Hash(s.Value.CurrentValue)!=hash) return false;
        Thread.Sleep(150);
        var t=Read();
        if(!Editable(t) || t.Root!=s.Root || api.CompareElements(s.Field,t.Field)==0 ||
           Ticket.Hash(t.Value.CurrentValue)!=hash) return false;
        if(!Native.Quiet()) return false;
        t.Value.SetValue("");
        Thread.Sleep(200);
        return Read().Ready;
    }
    bool Same(Snapshot a,Snapshot b,string text) {
        return Editable(a) && Editable(b) && a.Root==b.Root &&
            api.CompareElements(a.Field,b.Field)!=0 && b.Value.CurrentValue==text;
    }
    internal string Restore(Draft draft,string requestHash) {
        if(!draft.Exists) return "no_backup";
        var original=draft.Load();
        var s=Read();
        for(int i=0;i<40 && s.State!="idle";i++) {
            Thread.Sleep(200);
            s=Read();
        }
        if(s.State!="idle") return "restore_pending";
        s=Expand();
        if(!Editable(s)) return "restore_pending";
        string current=s.Value.CurrentValue;
        if(current!=original && current!="" && Ticket.Hash(current)!=requestHash) return "restore_pending";
        if(current=="" && s.HasDraft) return "restore_pending";
        Thread.Sleep(250);
        var t=Read();
        if(!Same(s,t,current) || (current=="" && t.HasDraft)) return "restore_pending";
        if(current!=original && !Native.Quiet()) return "restore_pending";
        if(current!=original) t.Value.SetValue(original);
        Thread.Sleep(250);
        var after=Read();
        return Same(t,after,original) ? draft.Confirm(after.Value.CurrentValue) : "restore_pending";
    }
    internal bool SeedIfEmpty(string marker) {
        var s=Expand();
        if(!Editable(s)) return false;
        if(s.HasDraft) return true;
        Thread.Sleep(250);
        var t=Read();
        if(!t.Ready || !Same(s,t,"")) return false;
        if(!Native.Quiet()) return false;
        t.Value.SetValue(marker);
        Thread.Sleep(300);
        return Same(t,Read(),marker);
    }
    string CheckEditor(Snapshot first,Snapshot next,string expected) {
        try {
            return Focus.Check(next.State,next.Diagnosis=="panel_collapsed",Editable(next),
                first.Root==next.Root,()=>api.CompareElements(first.Field,next.Field)!=0,
                ()=>next.Value.CurrentValue,expected);
        } catch(COMException) { return "editor_unavailable"; }
    }
    internal string EnterOnce(string text,Draft draft) {
        var s=Read();
        if(s.State!="idle") return "not_ready";
        bool hadDraft=s.HasDraft;
        if(s.Field==null) s=Expand();
        if(!Editable(s)) return "not_empty";
        string original=s.Value.CurrentValue;
        if(original==null || (original=="" && (hadDraft || s.HasDraft))) return "not_empty";
        if(original!="") {
            // Never include draft contents in the submitted text.
            Thread.Sleep(800);
            string problem=CheckEditor(s,Read(),original);
            if(problem!=null) return problem;
        }
        bool direct=s.CanInvoke;
        bool background=direct && Native.Background(pid);
        if(!background && !Focus.WaitIdle(Native.Quiet,Thread.Sleep)) return "user_active";
        uint? stamp=Native.InputTime();
        if(!stamp.HasValue) return "user_active";
        Func<bool> safe=()=>background ? Native.Background(pid) :
            Native.Quiet() && Native.InputTime()==stamp;
        // Recheck after waiting. Never focus a newly substituted editor.
        var target=Read();
        string refusal=CheckEditor(s,target,original);
        if(refusal!=null) return refusal;
        if(!safe()) return "user_active";
        if(!direct) {
            target=Focus.Acquire(target, t=>{
                if(safe()) t.Field.SetFocus();
            }, Read, t=>{
                refusal=CheckEditor(s,t,original);
                return safe() && refusal==null && (original!="" || t.Ready);
            }, Focused, Thread.Sleep);
            if(target==null) return !safe()?"user_active":(refusal ?? "no_focus");
        }
        if(original!="") draft.Save(original);
        target=Read();
        refusal=CheckEditor(s,target,original);
        if(refusal==null && original=="" && !target.Ready) refusal="not_empty";
        if(refusal==null && direct && (!target.CanInvoke ||
           api.CompareElements(s.SendButton,target.SendButton)==0)) refusal="editor_replaced";
        if(refusal==null && !direct && !Focused(target)) refusal="no_focus";
        if(!safe()) refusal="user_active";
        if(refusal!=null) {
            if(original!="") draft.Confirm(original);
            return refusal;
        }
        target.Value.SetValue(text);
        for(int i=0;i<16;i++) {
            Thread.Sleep(150);
            var t=Read();
            if(!safe()) return "input_resumed";
            if(CheckEditor(s,t,text)!=null) return "editor_changed_after_write";
            if(direct) {
                if(!t.CanInvoke || api.CompareElements(s.SendButton,t.SendButton)==0) break;
                if(t.SendButton.CurrentIsEnabled==0) continue;
                var send=t.SendButton.GetCurrentPattern(10000) as IUIAutomationInvokePattern;
                if(send==null) break;
                if(t.Value.CurrentValue!=text || !safe()) return "editor_changed_after_write";
                // A provider exception can occur after delivery. Never fall back to Enter.
                send.Invoke();
                return "posted";
            }
            if(Focused(t) && Native.Submit(pid,t.Root,stamp)) {
                Thread.Sleep(150);
                return "posted";
            }
        }
        if(!safe()) return "input_resumed";
        return ClearOwned(Ticket.Hash(text)) ? "not_sent_cleared" : "not_sent_preserved";
    }
}
