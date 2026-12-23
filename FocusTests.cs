using System;

internal static class FocusTests {
    static void Scenario(int readyAt,int changedAt,int readsExpected,int requestsExpected) {
        int reads=0, requests=0;
        var result=Focus.Acquire("0", editor=>{
            if(editor!=reads.ToString()) throw new Exception("Stale focus target");
            requests++;
        }, ()=>(++reads).ToString(), editor=>reads!=changedAt,
           editor=>reads==readyAt, ms=>{});
        if(reads!=readsExpected || requests!=requestsExpected ||
           result!=(readyAt==reads && changedAt!=reads ? reads.ToString() : null))
            throw new Exception("Unexpected focus recovery");
    }
    static void CheckEditor() {
        Func<bool> unexpectedField=()=>{ throw new Exception("Compared stale field"); };
        Func<string> unexpectedValue=()=>{ throw new Exception("Read unrelated value"); };
        if(Focus.Check("working",true,false,false,unexpectedField,unexpectedValue,"old")!="editor_busy" ||
           Focus.Check("unknown",true,false,false,unexpectedField,unexpectedValue,"old")!="editor_unavailable" ||
           Focus.Check("idle",true,false,false,unexpectedField,unexpectedValue,"old")!="editor_collapsed" ||
           Focus.Check("idle",false,false,true,unexpectedField,unexpectedValue,"old")!="editor_unavailable" ||
           Focus.Check("idle",false,true,false,unexpectedField,unexpectedValue,"old")!="editor_replaced" ||
           Focus.Check("idle",false,true,true,()=>false,unexpectedValue,"old")!="editor_replaced" ||
           Focus.Check("idle",false,true,true,()=>true,()=>null,"old")!="editor_unavailable" ||
           Focus.Check("idle",false,true,true,()=>true,()=>"new","old")!="draft_text_changed" ||
           Focus.Check("idle",false,true,true,()=>true,()=>"","old")!="draft_text_changed" ||
           Focus.Check("idle",false,true,true,()=>true,()=>"old","old")!=null)
            throw new Exception("Incorrect editor diagnosis");
        foreach(string code in new[]{"no_focus","draft_text_changed","editor_replaced","editor_collapsed",
                                     "editor_unavailable","editor_busy","posted","unknown"})
            if(Focus.RestoreAfterWrite(code)) throw new Exception("Unsafe restore");
        if(!Focus.RestoreAfterWrite("not_sent_cleared") || !Focus.RestoreAfterWrite("not_sent_preserved"))
            throw new Exception("Lost recovery");
    }
    public static void Main() {
        CheckEditor();
        int pauses=0;
        if(!Focus.WaitIdle(()=>pauses==3,ms=>pauses++) || pauses!=3) throw new Exception("Idle wait");
        pauses=0;
        if(Focus.WaitIdle(()=>false,ms=>pauses++) || pauses!=100) throw new Exception("Busy timeout");
        Scenario(1,0,1,1);
        Scenario(3,0,3,1);
        Scenario(5,0,5,2);
        Scenario(4,4,4,1);
        Scenario(0,0,8,2);
    }
}
