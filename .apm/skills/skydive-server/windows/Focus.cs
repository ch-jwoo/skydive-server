using System;
using System.Diagnostics;

internal static class Focus {
    internal static bool WaitIdle(Func<bool> quiet,Action<int> sleep) {
        for(int i=0;i<100;i++) {
            if(quiet()) return true;
            sleep(100);
        }
        return quiet();
    }

    // Only compare text after proving the same editable control is still present.
    internal static string Check(string state,bool collapsed,bool editable,bool sameRoot,
        Func<bool> sameField,Func<string> readValue,string expected) {
        if(state=="active" || state=="working") return "editor_busy";
        if(state!="idle") return "editor_unavailable";
        if(collapsed) return "editor_collapsed";
        if(!editable) return "editor_unavailable";
        if(!sameRoot || !sameField()) return "editor_replaced";
        string current=readValue();
        if(current==null) return "editor_unavailable";
        return current==expected ? null : "draft_text_changed";
    }

    internal static bool RestoreAfterWrite(string stage) {
        return stage=="not_sent_cleared" || stage=="not_sent_preserved";
    }

    // UIA may expose the editor before the panel finishes opening.
    // Retry focus only. Never write or post a key from this loop.
    internal static T Acquire<T>(T editor, Action<T> request, Func<T> read,
        Predicate<T> unchanged, Predicate<T> focused, Action<int> sleep) where T : class {
        var elapsed=Stopwatch.StartNew();
        for(int i=0;i<8 && elapsed.ElapsedMilliseconds<2000;i++) {
            if(i==0 || i==4) request(editor);
            sleep(i==0 ? 240 : 150);
            editor=read();
            if(!unchanged(editor)) return null;
            if(focused(editor)) return editor;
        }
        return null;
    }
}
