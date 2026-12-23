// Offline fixture. Only synthetic data in a temporary directory.
using System;
using System.IO;
using System.Security.Cryptography;

internal static class DraftTests {
    static void Check(bool condition) {
        if(!condition) throw new Exception("Draft test failed");
    }
    public static void Main() {
        var t=new Ticket { Id="ZK100001", Profile="test-profile", RequestHash="test-hash" };
        var d=new Draft(t,Environment.CurrentDirectory);
        string original="한글 draft\r\nsecond line 🪂";
        d.Save(original);
        Check(d.Exists && d.Load()==original);
        bool refused=false;
        try { d.Save("different"); } catch(IOException) { refused=true; }
        Check(refused);
        t.RequestHash="different";
        refused=false;
        try { new Draft(t,Environment.CurrentDirectory).Load(); }
        catch(CryptographicException) { refused=true; }
        Check(refused);
        foreach(string state in new[]{"unconfirmed","pending","failed","unverified"})
            Check(d.Complete(state)=="preserved" && d.Load()==original);
        refused=false;
        try { new Draft(t,Environment.CurrentDirectory).Complete("result"); }
        catch(CryptographicException) { refused=true; }
        Check(refused && d.Exists);
        Check(d.Complete("result")=="discarded" && !d.Exists);
        Check(d.Complete("result")=="no_backup");
        d.Save(original);
        Check(d.Confirm("edited")=="restore_pending" && d.Exists);
        Check(d.Confirm(original)=="restored" && !d.Exists);
    }
}
