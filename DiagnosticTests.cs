using System;
using UIA;

// Exercise the same read-only path against the synthetic UIA tree. A focus
// transition or input during a synchronous query must invalidate the report.
internal static class DiagnosticTests {
    internal static void Run() {
        Native.Invocations=Native.Posts=Native.FocusCalls=0;
        IUIAutomation.Editor=new IUIAutomationElement();
        var value=IUIAutomation.Editor.Value;
        Console.WriteLine(Diagnostics.Read());
        IUIAutomation.Editor.CurrentIsOffscreen=1;
        IUIAutomation.Send=new IUIAutomationElement { CurrentControlType=50000, CurrentAutomationId="Rest" };
        Console.WriteLine(Diagnostics.Read());
        IUIAutomation.OnRead=delegate { Native.FocusHandle=(IntPtr)4; };
        Console.WriteLine(Diagnostics.Read());
        IUIAutomation.OnRead=delegate { Native.Stamp++; };
        Console.WriteLine(Diagnostics.Read());
        IUIAutomation.OnRead=null;
        Native.FocusHandle=IntPtr.Zero;
        Console.WriteLine(Diagnostics.Read());
        if(value.Writes!=0 || value.CurrentValue!="previous draft" ||
           Native.Posts!=0 || Native.FocusCalls!=0 || Native.Invocations!=0)
            throw new Exception("Diagnostic modified the desktop");
    }
}
