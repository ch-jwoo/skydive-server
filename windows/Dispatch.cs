using System;
using System.IO;
using System.Text;

internal static class Dispatch {
    internal static bool Owned(Ticket t,string text) {
        return !String.IsNullOrEmpty(text) && Ticket.Hash(text)==t.RequestHash;
    }
    static string Run(string action,string id) {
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
        if(action=="verify") return Owned(t,Console.In.ReadToEnd())?"match":"mismatch";
        Native.SetProcessDpiAwarenessContext((IntPtr)(-4));
        int pid=Native.ClientPid();
        if(pid==0 || Native.UIAccess(pid)!=true || !Native.HasDesktop()) return "unavailable";
        using(var gate=File.Open(Path.Combine(Ticket.Root,"send.lock"),FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None))
        using(var db=new TaskStore(TaskStore.Locate())) {
            t=Ticket.Load(id);
            var row=t.Match(db.Read(t));
            var client=new Client(pid);
            if(action=="clear") {
                if(row!=null) return "already_submitted";
                return client.ClearOwned(t.RequestHash)?"cleared":"preserved";
            }
            if(action=="finish") {
                string answer;
                if(row==null || t.Decode(row,out answer)!="result") return "preserved";
                return client.ClearOwned(t.RequestHash)?"cleared":"preserved";
            }
            if(action!="submit" || row!=null) return "denied";
            var text=Console.In.ReadToEnd();
            if(!Owned(t,text)) return "mismatch";
            return client.EnterOnce(text);
        }
    }
    [MTAThread]
    public static int Main(string[] args) {
        Console.InputEncoding=new UTF8Encoding(false,true);
        try { Console.WriteLine(Run(args[0],args[1])); return 0; }
        catch(Exception e) { Console.WriteLine("error_"+e.GetType().Name); return 2; }
    }
}
