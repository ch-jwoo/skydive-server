using System;
using System.Linq;
using System.IO;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

[assembly:DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
// Only open the installed application's task store in SQLITE_OPEN_READONLY.
// No permissions, schema, history, or account data are modified.
internal sealed class TaskStore : IDisposable {
    const string Lib="winsqlite3.dll";
    [DllImport(Lib,CallingConvention=CallingConvention.Cdecl)] static extern int sqlite3_open_v2(byte[] file,out IntPtr db,int flags,IntPtr vfs);
    [DllImport(Lib,CallingConvention=CallingConvention.Cdecl)] static extern int sqlite3_db_readonly(IntPtr db,string name);
    [DllImport(Lib,CallingConvention=CallingConvention.Cdecl)] static extern int sqlite3_close(IntPtr db);
    [DllImport(Lib,CallingConvention=CallingConvention.Cdecl)] static extern int sqlite3_busy_timeout(IntPtr db,int ms);
    [DllImport(Lib,CallingConvention=CallingConvention.Cdecl)] static extern int sqlite3_prepare_v2(IntPtr db,byte[] sql,int n,out IntPtr stmt,IntPtr tail);
    [DllImport(Lib,CallingConvention=CallingConvention.Cdecl)] static extern int sqlite3_step(IntPtr stmt);
    [DllImport(Lib,CallingConvention=CallingConvention.Cdecl)] static extern int sqlite3_finalize(IntPtr stmt);
    [DllImport(Lib,CallingConvention=CallingConvention.Cdecl)] static extern long sqlite3_column_int64(IntPtr stmt,int i);
    [DllImport(Lib,CallingConvention=CallingConvention.Cdecl)] static extern IntPtr sqlite3_column_blob(IntPtr stmt,int i);
    [DllImport(Lib,CallingConvention=CallingConvention.Cdecl)] static extern int sqlite3_column_bytes(IntPtr stmt,int i);
    [DllImport(Lib,CallingConvention=CallingConvention.Cdecl)] static extern int sqlite3_bind_int64(IntPtr stmt,int i,long value);
    [DllImport(Lib,CallingConvention=CallingConvention.Cdecl)] static extern int sqlite3_bind_text(IntPtr stmt,int i,byte[] value,int size,IntPtr destructor);
    static readonly UTF8Encoding Utf8=new UTF8Encoding(false,true);
    internal readonly string Profile;
    IntPtr db;
    static bool Regular(string path) { return (File.GetAttributes(path)&FileAttributes.ReparsePoint)==0; }
    internal static string Locate() {
        string root=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),".codex","skydive","tasks");
        if(!Directory.Exists(root) || !Regular(root)) throw new IOException("没有找到 Skydive 任务库，请先完成设置。");
        var files=Directory.GetDirectories(root,"com.openai.skydive.*").Where(Regular)
            .SelectMany(dir=>Directory.GetDirectories(dir)).Where(Regular)
            .Select(p=>Path.Combine(p,"primary.sqlite3")).Where(File.Exists).Where(Regular).ToList();
        if(files.Count!=1) throw new IOException("需要唯一的 Skydive 任务库，当前检测到 "+files.Count+" 个。");
        return files[0];
    }
    internal TaskStore(string file) {
        Profile=Ticket.Hash(Path.GetFullPath(file));
        foreach(var suffix in new[]{"","-wal","-shm"}) {
            if(!File.Exists(file+suffix) || !Regular(file+suffix)) throw new IOException("Skydive 任务库未处于活动状态。请打开 Skydive。");
        }
        try {
            Check(sqlite3_open_v2(Utf8.GetBytes(file+"\0"),out db,1,IntPtr.Zero));
            if(sqlite3_db_readonly(db,"main")!=1) throw new IOException("无法以只读方式打开任务库。");
            Check(sqlite3_busy_timeout(db,800));
            Execute("PRAGMA query_only=ON");
            Execute("PRAGMA trusted_schema=OFF");
            if(Scalar("PRAGMA user_version")!=4 ||
               Scalar("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='tasks'")!=1)
                throw new IOException("不支持的 Skydive 数据库结构。需要 schema 4。");
            // Refuse unexpected layouts before any dispatch.
            if(Scalar("SELECT count(*) FROM pragma_table_info('tasks') WHERE (name='id' AND type='INTEGER' AND pk=1) OR (name='record' AND type='BLOB')")!=2)
                throw new IOException("未识别的任务字段。");
        } catch { Dispose(); throw; }
    }
    // Return only an aggregate for the matched task. Never load history text or blobs.
    internal long Progress(long taskId) {
        const string sql = "SELECT COALESCE(SUM(max(1,h.revision)),0) FROM history_items h " +
            "WHERE h.kind IN ('reasoning','command','command_result') AND EXISTS " +
            "(SELECT 1 FROM json_each(CAST(h.record AS TEXT),'$.task_ids') j " +
            "WHERE j.type='integer' AND j.value=?1)";
        var stmt=Prepare(sql);
        try {
            Check(sqlite3_bind_int64(stmt,1,taskId));
            if(sqlite3_step(stmt)!=100) throw new IOException("Progress unavailable");
            return sqlite3_column_int64(stmt,0);
        } finally { sqlite3_finalize(stmt); }
    }
    internal bool Unfinished() {
        return Scalar("SELECT EXISTS(SELECT 1 FROM tasks WHERE json_extract(CAST(record AS TEXT),'$.state') IS NOT 'done')")!=0;
    }
    internal string ActivityMark() {
        // History IDs are opaque text. Include revisions of existing rows too.
        const string relevant=" FROM history_items WHERE kind IN ('command','command_result','user_text')";
        return Profile+"|"+HighWater()+"|"+Scalar("SELECT COALESCE(MAX(rowid),0)"+relevant)
            +"|"+Scalar("SELECT COALESCE(SUM(max(1,revision)),0)"+relevant);
    }
    internal long HighWater() { return Scalar("SELECT IFNULL(MAX(id),0) FROM tasks"); }
    static void Check(int rc) { if(rc!=0) throw new IOException("只读任务库操作失败，SQLite "+rc); }
    IntPtr Prepare(string sql) {
        IntPtr s;
        Check(sqlite3_prepare_v2(db,Utf8.GetBytes(sql+"\0"),-1,out s,IntPtr.Zero));
        return s;
    }
    void Execute(string sql) {
        var s=Prepare(sql);
        try { int rc=sqlite3_step(s); if(rc!=101 && rc!=100) Check(rc); }
        finally { sqlite3_finalize(s); }
    }
    long Scalar(string sql) {
        var s=Prepare(sql);
        try {
            int rc=sqlite3_step(s);
            if(rc!=100) Check(rc);
            return sqlite3_column_int64(s,0);
        } finally { sqlite3_finalize(s); }
    }
    internal List<TaskRow> Read(Ticket ticket) {
        if(ticket.Profile!=Profile || Scalar("PRAGMA user_version")!=4 || ticket.Before>HighWater()) throw new IOException("任务库已更换或回退。");
        var list=new List<TaskRow>();
        // Only decode records containing this ticket's random marker.
        var s=Prepare("SELECT id,record FROM tasks WHERE id>?1 AND instr(CAST(record AS TEXT),?2)>0 ORDER BY id LIMIT 257");
        try {
            Check(sqlite3_bind_int64(s,1,ticket.Before));
            var marker=Utf8.GetBytes(ticket.Tag);
            Check(sqlite3_bind_text(s,2,marker,marker.Length,new IntPtr(-1)));
            int rc;
            while((rc=sqlite3_step(s))==100) {
                if(list.Count>=256) throw new IOException("候选任务过多，无法可靠匹配。");
                long id=sqlite3_column_int64(s,0);
                int n=sqlite3_column_bytes(s,1);
                if(n<=0 || n>1024*1024) throw new IOException("任务记录大小异常。");
                var bytes=new byte[n]; Marshal.Copy(sqlite3_column_blob(s,1),bytes,0,n);
                var row=new JavaScriptSerializer().Deserialize<TaskRow>(Utf8.GetString(bytes));
                if(row==null || id!=row.id) throw new IOException("任务编号不一致。");
                list.Add(row);
            }
            if(rc!=101) Check(rc);
        } finally { sqlite3_finalize(s); }
        return list;
    }
    public void Dispose() { if(db!=IntPtr.Zero) { sqlite3_close(db); db=IntPtr.Zero; } }
}

internal sealed class TaskRow {
    public long id { get;set; }
    public string submission_id { get;set; }
    public string title { get;set; }
    public string request { get;set; }
    public string state { get;set; }
    public string source { get;set; }
    public string reason { get;set; }
}
