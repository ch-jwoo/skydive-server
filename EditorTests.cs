// Compile the production Client, Focus and Draft against an in-memory UI.
// No desktop API, real ticket store or keyboard is available to this fixture.
using System;
using System.Collections.Generic;
using UIA;

namespace UIA {
    internal struct tagPOINT { internal int x,y; }
    internal struct Bounds { internal int left,top,right,bottom; }
    internal enum TreeScope { TreeScope_Descendants }
    internal class IUIAutomationInvokePattern { internal void Invoke() { throw new Exception(); } }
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
        internal object GetCurrentPattern(int id) { return Value; }
        internal void SetFocus() { CurrentHasKeyboardFocus=1; }
        internal class Children { internal int Length=0; internal IUIAutomationElement GetElement(int i) { throw new Exception(); } }
        internal Children FindAll(TreeScope scope,object cond) {
            return new Children();
        }
    }
    internal class IUIAutomation {
        internal static IUIAutomationElement Editor=new IUIAutomationElement();
        internal IUIAutomationElement ElementFromHandle(IntPtr h) { return Editor; }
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
    internal static int Posts;
    internal static bool Submit(int pid,IntPtr h) {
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
        Console.WriteLine("writes=1 posts=1 old_backup=discarded later_input=preserved");
    }
}
