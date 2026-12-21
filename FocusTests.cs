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
    public static void Main() {
        Scenario(1,0,1,1);
        Scenario(3,0,3,1);
        Scenario(5,0,5,2);
        Scenario(4,4,4,1);
        Scenario(0,0,8,2);
    }
}
