// Compile the production Client, Focus and Draft against an in-memory UI.
// No desktop API, real ticket store or keyboard is available to this fixture.
using System;
using System.Collections.Generic;
using UIA;

namespace UIA {
    internal struct tagPOINT { internal int x,y; }
    internal struct Bounds { internal int left,top,right,bottom; }
    internal enum TreeScope { TreeScope_Descendants }
    internal class IUIAutomationInvokePattern { internal void Invoke() {
        if(++Native.Invocations!=1 || IUIAutomation.Editor.Value.CurrentValue!="fresh request")
            throw new Exception("Duplicate or incorrect invocation");
        IUIAutomation.Editor.Value.CurrentValue="later user input";
        if(Native.Uncertain) throw new InvalidOperationException("delivery uncertain");
    } }
    internal class IUIAutomationValuePattern {
        internal int CurrentIsReadOnly=0;
        internal string CurrentValue="previous draft";
        internal int Writes;
        internal void SetValue(string value) { Writes++; CurrentValue=value; }
    }
    internal class IUIAutomationElement {
        internal int CurrentProcessId=42, CurrentIsOffscreen=0, CurrentControlType=50004;
        internal int CurrentIsPassword=0, CurrentIsEnabled=1, CurrentHasKeyboardFocus=0;
        internal string CurrentAutomationId="TaskText", CurrentName="";
        internal Bounds CurrentBoundingRectangle=new Bounds {left=0,top=0,right=80,bottom=40};
        internal IUIAutomationValuePattern Value=new IUIAutomationValuePattern();
        internal object GetCurrentPattern(int id) { if(id==10000) return new IUIAutomationInvokePattern(); return Value; }
        internal void SetFocus() {
            Native.FocusCalls++; CurrentHasKeyboardFocus=1;
            if(Native.Resume) Native.Stamp++;
        }
        internal class Children { internal int Length=IUIAutomation.Send==null?0:1;
            internal IUIAutomationElement GetElement(int i) { return IUIAutomation.Send; } }
        internal Children FindAll(TreeScope scope,object cond) {
            return new Children();
        }
    }
    internal class IUIAutomation {
        internal static IUIAutomationElement Send;
        internal static IUIAutomationElement Editor=new IUIAutomationElement();
        internal static Action OnRead;
        internal IUIAutomationElement ElementFromHandle(IntPtr h) {
            if(OnRead!=null) OnRead();
            return Editor;
        }
        internal IUIAutomationElement ElementFromPoint(tagPOINT pt) { throw new Exception(); }
        internal IUIAutomationElement GetFocusedElement() { return Editor; }
        internal int CompareElements(IUIAutomationElement a,IUIAutomationElement b) { return a==b?1:0; }
        internal object CreateTrueCondition() { return null; }
    }
    internal class IUIAutomation2 : IUIAutomation { internal int ConnectionTimeout,TransactionTimeout; }
    internal class CUIAutomation8 : IUIAutomation2 {}
}
internal static class Native {
    internal struct Rect { internal int Left,Top,Right,Bottom; }
    internal static int Pid(IntPtr h) { return 42; }
    internal static bool IsOfficial(int pid) { return pid==42; }
    internal static string Title(IntPtr h) { return "fixture"; }
    internal static string Class(IntPtr h) { return "fixture"; }
    internal static List<IntPtr> Windows(int pid) { return new List<IntPtr>{(IntPtr)1}; }
    internal static bool GetWindowRect(IntPtr h,out Rect r) { r=new Rect {Left=0,Top=0,Right=0,Bottom=0}; return false; }
    internal static int Posts, Invocations, FocusCalls;
    internal static uint Stamp=1;
    internal static bool Resume, Uncertain, Idle=true;
    internal static uint? InputTime() { return Stamp; }
    internal static bool Quiet() { return Idle; }
    internal static bool InBackground=true;
    internal static bool Background(int pid) { return InBackground; }
    internal static IntPtr Foreground() { return (IntPtr)2; }
    internal static IntPtr FocusHandle=(IntPtr)3;
    internal static IntPtr KeyboardFocus() { return FocusHandle; }
    internal static bool HasDesktop() { return true; }
    internal static int ClientPid() { return 42; }
    internal static bool? UIAccess(int pid) { return true; }
    internal static void SetProcessDpiAwarenessContext(IntPtr context) {}
    internal static bool Submit(int pid,IntPtr h,uint? stamp) {
        if(++Posts!=1 || IUIAutomation.Editor.Value.CurrentValue!="fresh request")
            throw new Exception("Unexpected simulated submission");
        IUIAutomation.Editor.Value.CurrentValue="later user input";
        return true;
    }
}
internal static class EditorTests {
    public static void Main() {
        var ticket=new Ticket {Id="ZK100002",Profile="fixture",RequestHash=Ticket.Hash("fresh request")};
        var draft=new Draft(ticket,Environment.CurrentDirectory);
        var value=IUIAutomation.Editor.Value;
        if(new Client(42).EnterOnce("fresh request",draft)!="posted" ||
           Native.Posts!=1 || value.Writes!=1 || draft.Load()!="previous draft" ||
           draft.Complete("result")!="discarded" || draft.Exists ||
           value.CurrentValue!="later user input") throw new Exception("Draft replacement failed");
        if(Native.FocusCalls!=1) throw new Exception("Unexpected focus count");
        Native.Resume=true;
        IUIAutomation.Editor=new IUIAutomationElement();
        IUIAutomation.Editor.Value.CurrentValue="";
        if(new Client(42).EnterOnce("fresh request",draft)!="user_active" ||
           IUIAutomation.Editor.Value.Writes!=0 || Native.Posts!=1)
            throw new Exception("Input during focus was ignored");
        Native.Resume=false;
        Native.Idle=false;
        Native.FocusCalls=0;
        IUIAutomation.Send=new IUIAutomationElement {CurrentControlType=50000,
            CurrentAutomationId="SendButton",CurrentName="Send"};
        IUIAutomation.Editor=new IUIAutomationElement();
        if(new Client(42).EnterOnce("fresh request",draft)!="posted" ||
           Native.Invocations!=1 || Native.Posts!=1 || Native.FocusCalls!=0 ||
           IUIAutomation.Editor.Value.Writes!=1 || draft.Complete("result")!="discarded" ||
           IUIAutomation.Editor.Value.CurrentValue!="later user input")
            throw new Exception("Background submission failed");
        Native.Uncertain=true; Native.Invocations=0;
        IUIAutomation.Editor.Value.CurrentValue="";
        try {
            new Client(42).EnterOnce("fresh request",draft);
            throw new Exception("Swallowed uncertain invocation");
        } catch(InvalidOperationException) {}
        if(Native.Invocations!=1 || Native.Posts!=1 || Native.FocusCalls!=0)
            throw new Exception("Repeated uncertain invocation");
        DiagnosticTests.Run();
        Console.WriteLine("idle_posts=1 background_invokes=1 background_focus=0 resumed_writes=0 uncertain_retries=0");
    }
}
