using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;

// A receipt stays local and is usable only for this user and ticket.
internal sealed class Draft {
    readonly string path;
    readonly byte[] entropy;
    static readonly UTF8Encoding Utf8=new UTF8Encoding(false,true);

    internal Draft(Ticket t,string root) {
        if(!Ticket.ValidId(t.Id)) throw new InvalidDataException();
        path=Path.Combine(root,t.Id+".draft");
        entropy=Utf8.GetBytes("skydive-server/draft/v1/"+t.Profile+"/"+t.Id+"/"+t.RequestHash);
    }
    internal bool Exists { get { return File.Exists(path); } }
    internal string Load() {
        var info=new FileInfo(path);
        if((info.Attributes&FileAttributes.ReparsePoint)!=0 || info.Length>1048576)
            throw new InvalidDataException();
        return Utf8.GetString(ProtectedData.Unprotect(File.ReadAllBytes(path),entropy,DataProtectionScope.CurrentUser));
    }
    internal void Save(string original) {
        if(String.IsNullOrEmpty(original)) throw new InvalidDataException();
        var data=ProtectedData.Protect(Utf8.GetBytes(original),entropy,DataProtectionScope.CurrentUser);
        using(var f=new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
            f.Write(data,0,data.Length);
            f.Flush(true);
        }
        if(Load()!=original) throw new InvalidDataException();
    }
    // Successful default submissions never restore text into the editor.
    internal string Complete(string state) {
        if(state!="result") return "preserved";
        if(!Exists) return "no_backup";
        Load(); // Verify the user, ticket, profile and request before deletion.
        File.Delete(path);
        return "discarded";
    }
    internal string Confirm(string value) {
        if(Load()!=value) return "restore_pending";
        File.Delete(path);
        return "restored";
    }
}
