// Compile the actual compatibility source against inert GUI signatures only.
// No client, scene, network, assets or game instance is started by this harness.
using System;
using System.Collections;
using System.Reflection;

namespace UnityEngine
{
    public class Object { public static Object FindObjectOfType(Type t) { return null; } public static void DontDestroyOnLoad(Object o) {} }
    public class Component : Object {}
    public class MonoBehaviour : Component { public void StopAllCoroutines() {} }
    public class GameObject : Object { public bool active; public GameObject(string s) {} public Component AddComponent(Type t) { return null; } }
    public struct Rect { public float width; public Rect(float x,float y,float w,float h) { width=w; } }
    public enum KeyCode { Escape }
    public static class Input { public static bool GetKeyDown(KeyCode c) { return false; } }
    public static class Time { public static float realtimeSinceStartup; }
    public static class Screen { public static int width; }
    public static class Debug { public static void Log(object s) {} }
    public static class GUI {
        public static bool enabled; public static int depth;
        public static bool Button(Rect r,string s) { return false; }
        public static Rect Window(int id,Rect r,Action<int> a,string s) { return r; }
        public static void DragWindow(Rect r) {}
    }
    public static class GUILayout {
        public static void Label(string s) {} public static bool Button(string s) { return false; }
        public static void BeginHorizontal() {} public static void EndHorizontal() {}
    }
}

class EnvelopeHarness
{
    static FieldInfo Field(string name) { return typeof(OniGiganticCompat).GetField(name,BindingFlags.Instance|BindingFlags.NonPublic); }
    static void Check(Hashtable reply,string expected)
    {
        var helper=new OniGiganticCompat();
        string entry="giganticRaidBoss/entryGiganticRaidBoss";
        Field("pendingApi").SetValue(helper,entry);
        Field("busy").SetValue(helper,true);
        Field("info").SetValue(helper,new Hashtable());
        typeof(OniGiganticCompat).GetMethod("OnReply",BindingFlags.Instance|BindingFlags.NonPublic).Invoke(helper,new object[]{reply});
        if((string)Field("message").GetValue(helper)!=expected)throw new Exception("Player lost the rejection reason");
        if((string)Field("pendingApi").GetValue(helper)!=entry)throw new Exception("Rejected entry followed with a success read");
        if((bool)Field("busy").GetValue(helper))throw new Exception("Rejection left helper busy");
        if(reply!=null && !reply.ContainsKey("warning") && Field("info").GetValue(helper)!=null)throw new Exception("Stale attack controls retained");
    }
    public static int Main()
    {
#if ONI_GIGANTIC_NATIVE_SCENE
        // These execute the actual helper entry points. No Unity singleton,
        // token, scene changer or GUI can run in this harness.
        if(OniGiganticCompat.OpenFromTown())throw new Exception("Native town entry was intercepted");
        if(OniGiganticCompat.InterceptScene("giganticRaidBoss"))throw new Exception("Native scene was intercepted");
        if(OniGiganticCompat.InterceptScene("politic"))throw new Exception("Unrelated scene was intercepted");
        Console.WriteLine("native scene and original town/result paths preserved");
#endif
        Check(new Hashtable{{"succeeded",false},{"recoverable",true},{"message","需要完成主城引导"}},"需要完成主城引导");
        Check(new Hashtable{{"succeeded",false},{"message","活动已结束"}},"活动已结束");
        Check(new Hashtable{{"recoverable",true},{"message","状态已更新，请刷新后重试"}},"状态已更新，请刷新后重试");
        Check(new Hashtable{{"errorReason","认证已过期"}},"认证已过期");
        Check(new Hashtable{{"succeeded",false}},"大合战操作未完成，请刷新后重试。");
        Check(new Hashtable{{"warning","gigantic phase changed; refresh"}},"gigantic phase changed; refresh");
        Console.WriteLine("6 actual OnReply envelope cases passed");
        return 0;
    }
}
