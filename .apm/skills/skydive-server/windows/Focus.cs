using System;
using System.Diagnostics;

internal static class Focus {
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
