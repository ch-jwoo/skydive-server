using System;
using System.IO;
using System.Collections.Generic;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

internal sealed class Ticket {
    public string Id {get;set;}
    public string Profile {get;set;}
    public string RequestHash {get;set;}
    public string Tag {get;set;}
    public long Before {get;set;}
    public long Row {get;set;}
    public string Submission {get;set;}
    public bool Url {get;set;}
    internal static readonly string Root=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"SkydiveAXCLI","tickets-v1");
    internal static string Hash(string text) {
        using(var h=SHA256.Create()) return Convert.ToBase64String(h.ComputeHash(new UTF8Encoding(false,true).GetBytes(text)));
    }
    internal static string FileName(string id) {
        if(!ValidId(id)) throw new InvalidDataException("无效任务编号");
        return Path.Combine(Root,id+".bin");
    }
    internal static bool ValidId(string id) { return id!=null && Regex.IsMatch(id,@"\AZK[0-9]{6}\z"); }
    internal static Ticket Create(string task,TaskStore store,bool url,out string request) {
        var random=new Random();
        string id;
        do { id="ZK"+random.Next(100000,1000000); } while(File.Exists(FileName(id)));
        string tag=Guid.NewGuid().ToString("N").Substring(0,16).ToUpperInvariant();
        request=task+" Finish by setting the task title to exactly 'OK "+(url?"<original URL>":"<answer>")+" "+tag+
            "'. Replace the angle-bracket placeholder with the exact single-line answer. On failure set title 'NO <reason> "+tag+
            "'. Use the task title only. Do not draw, speak, type or paste the reply into any app.";
        return new Ticket { Id=id, Before=store.HighWater(), Profile=store.Profile, Tag=tag, RequestHash=Hash(request), Url=url };
    }
    internal void Save(bool first) {
        var path=FileName(Id);
        string temp=path+"."+Guid.NewGuid().ToString("N")+".tmp";
        var json=Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(this));
        var data=ProtectedData.Protect(json,null,DataProtectionScope.CurrentUser);
        try {
            using(var fd=File.Open(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None)) fd.Write(data,0,data.Length);
            if(first) File.Move(temp,path); else File.Replace(temp,path,null);
        } finally { if(File.Exists(temp)) File.Delete(temp); }
    }
    internal static Ticket Load(string id) {
        string path=FileName(id);
        if(!File.Exists(path)) throw new IOException("没有与该编号对应的本地派发凭据。");
        var fi=new FileInfo(path);
        if((fi.Attributes&FileAttributes.ReparsePoint)!=0 || fi.Length>16384) throw new IOException("无效派发凭据。");
        var bytes=ProtectedData.Unprotect(File.ReadAllBytes(path),null,DataProtectionScope.CurrentUser);
        var t=new JavaScriptSerializer().Deserialize<Ticket>(Encoding.UTF8.GetString(bytes));
        if(t==null || t.Id!=id || t.Before<0 || t.Tag==null || !Regex.IsMatch(t.Tag,@"\A[A-F0-9]{16}\z") ||
            String.IsNullOrEmpty(t.RequestHash) || String.IsNullOrEmpty(t.Profile)) throw new IOException("派发凭据不匹配。");
        return t;
    }
    internal TaskRow Match(IEnumerable<TaskRow> rows) {
        var matches=rows.Where(r=>r.id>Before && r.request!=null && Hash(r.request)==RequestHash).ToArray();
        if(matches.Length>1) throw new InvalidDataException("出现多条匹配任务，已拒绝选取。");
        if(matches.Length==0) {
            if(Row>0) throw new InvalidDataException("已绑定的任务缺失或发生变化。");
            return null;
        }
        var current=matches[0];
        Guid g;
        if(current.source!="typed" || !Guid.TryParseExact(current.submission_id,"D",out g) || g==Guid.Empty)
            throw new InvalidDataException("无效的任务来源或提交编号。");
        if(Row!=0 && (Row!=current.id || Submission!=current.submission_id))
            throw new InvalidDataException("提交编号已变更，拒绝回传。");
        return current;
    }
    internal string Decode(TaskRow row,out string text) {
        text=null;
        if(row==null) return "unconfirmed";
        if(row.state!="done") return new[]{"failed","cancelled","canceled","stopped","error"}.Contains(row.state) ? "failed" : "pending";
        if(new[]{"failed","cancelled","canceled","stopped","error","interrupted"}.Contains(row.reason)) return "failed";
        string title=row.title??"";
        string end=" "+Tag;
        if(!title.EndsWith(end,StringComparison.Ordinal) || title.Length<=3+end.Length || title.Length>65536 ||
            title.Any(Char.IsControl) || title.Contains('\u2028') || title.Contains('\u2029')) return "unverified";
        bool ok=title.StartsWith("OK ",StringComparison.Ordinal);
        if(!ok && !title.StartsWith("NO ",StringComparison.Ordinal)) return "unverified";
        string raw=title.Substring(3,title.Length-3-end.Length);
        if(String.IsNullOrWhiteSpace(raw) || raw.Trim()!=raw || raw.Contains(Tag) ||
            raw=="<answer>" || raw=="<original URL>" || raw=="<reason>") return "unverified";
        if(ok && Url) {
            Uri parsed;
            if(raw.Any(Char.IsWhiteSpace) || raw.Contains("\\") || !Uri.TryCreate(raw,UriKind.Absolute,out parsed) ||
               (parsed.Scheme!="https" && parsed.Scheme!="http") || String.IsNullOrEmpty(parsed.Host)) return "unverified";
        }
        text=raw;
        return ok?"result":"failed";
    }
}
