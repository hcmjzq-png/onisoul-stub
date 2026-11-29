using System;
using System.Collections;
using System.Reflection;

namespace UnityEngine
{
    public class Object
    {
        public static Hashtable Active = new Hashtable();
        public static Object FindObjectOfType(Type t) { return Active[t] as Object; }
        public static void DontDestroyOnLoad(Object o) {}
        public static void Destroy(Object o) {}
        public int GetInstanceID() { return GetHashCode(); }
    }
    public class Transform { public GameObject gameObject; public Transform parent; }
    public class GameObject : Object
    {
        public Transform transform;
        public GameObject(string name) { transform = new Transform(); transform.gameObject = this; }
        public Component AddComponent(Type t) { return (Component)Activator.CreateInstance(t); }
    }
    public class Component : Object { public Transform transform; public GameObject gameObject; }
    public class MonoBehaviour : Component {}
    public class WWW { public bool isDone; public string error, text; public WWW(string url) {} public void Dispose() {} }
    public enum KeyCode { F8, Escape, F9, LeftShift, RightShift }
    public static class Input
    {
        public static KeyCode? press;
        public static bool shift;
        public static bool GetKeyDown(KeyCode k) { return press == k; }
        public static bool GetKey(KeyCode k) { return shift && k == KeyCode.LeftShift; }
    }
    public static class Time { public static float timeScale = 1, realtimeSinceStartup; }
    public static class Screen { public static int width = 1280, height = 720; }
    public static class Mathf { public static float Min(float a, float b) { return Math.Min(a,b); } public static float Clamp(float x,float a,float b){return Math.Max(a,Math.Min(x,b));} }
    public struct Vector2 { public static Vector2 zero; }
    public struct Rect { public float x, y, width, height; public Rect(float a,float b,float w,float h){x=a;y=b;width=w;height=h;} }
    public struct Color { public Color(float a,float b,float c,float d){} }
    public enum TextureFormat { ARGB32 }
    public class Texture2D : Object { public Texture2D(int a,int b,TextureFormat f,bool m){} public void SetPixel(int a,int b,Color c){} public void Apply(){} }
    public class GUIStyleState { public Texture2D background; }
    public class GUIStyle { public GUIStyleState normal, onNormal; public GUIStyle(GUIStyle s){} }
    public class GUISkin { public GUIStyle window; }
    public static class GUI { public static bool enabled; public static int depth; public static GUISkin skin; public static Rect Window(int n,Rect r,Action<int> cb,string s,GUIStyle style){return r;} public static void DragWindow(Rect r){} }
    public class GUILayoutOption {}
    public static class GUILayout
    {
        public static string click;
        public static void BeginHorizontal(){} public static void EndHorizontal(){}
        public static void Label(string s,params GUILayoutOption[] o){}
        public static bool Button(string s,params GUILayoutOption[] o){return GUI.enabled && s==click;}
        public static int Toolbar(int v,string[] s){return v;}
        public static Vector2 BeginScrollView(Vector2 v,params GUILayoutOption[] o){return v;}
        public static void EndScrollView(){}
        public static bool Toggle(bool v,string s){return v;}
        public static string TextField(string s){return s;}
        public static string TextArea(string s,params GUILayoutOption[] o){return s;}
        public static GUILayoutOption Width(float n){return null;} public static GUILayoutOption Height(float n){return null;} public static GUILayoutOption MinHeight(float n){return null;}
    }
    public enum LogType { Log }
    public class Application { public delegate void LogCallback(string a,string b,LogType c); public static void RegisterLogCallback(LogCallback callback){} }
    public static class Debug { public static void Log(string s){} }
}

public class UIManager : UnityEngine.Component { public bool blockInput; }
public class StreamingSceneChanger : UnityEngine.Component { public string SceneName { get; set; } }
public class WebApiClient : UnityEngine.Component
{
    public string Token { get { return "test-token"; } }
    public delegate void Responder(object reply);
    public enum ResponseFormat { Json }
    public Hashtable last;
    private void httpCall(string api, Hashtable args, Responder cb, ResponseFormat fmt)
    {
        if (api != "debug/localPlayerTools" || fmt != ResponseFormat.Json) throw new Exception("Unexpected request");
        last = (Hashtable)args.Clone();
    }
}

public class PlayerDebugHarness
{
    static readonly Type type = typeof(OniDebugSurface);
    const BindingFlags flags = BindingFlags.Instance | BindingFlags.NonPublic;
    static object Get(OniDebugSurface panel, string name) { return type.GetField(name, flags).GetValue(panel); }
    static void Set(OniDebugSurface panel, string name, object value) { type.GetField(name, flags).SetValue(panel,value); }
    static void Call(OniDebugSurface panel, string name, params object[] args) { type.GetMethod(name,flags).Invoke(panel,args); }
    static void Check(bool result, string reason) { if (!result) throw new Exception(reason); }
    static void Step(OniDebugSurface panel, UnityEngine.KeyCode key) { UnityEngine.Input.press=key; Call(panel,"Update"); UnityEngine.Input.press=null; }

    public static int Main()
    {
        OniDebugSurface panel = new OniDebugSurface();
        var ui = new UIManager();
        var scene = new StreamingSceneChanger { SceneName = "politic" };
        var api = new WebApiClient();
        UnityEngine.Object.Active[typeof(UIManager)] = ui;
        UnityEngine.Object.Active[typeof(StreamingSceneChanger)] = scene;
        UnityEngine.Object.Active[typeof(WebApiClient)] = api;
        Set(panel,"retryAt",100f);
        Set(panel,"authorized",true);
        Set(panel,"window",new UnityEngine.Rect(0,0,650,510));
        Check(!(bool)Get(panel,"visible"),"F8 must start hidden");
        Step(panel,UnityEngine.KeyCode.F8);
        Check((bool)Get(panel,"visible") && ui.blockInput,"F8 did not block the game below");
        Call(panel,"Ask","storyReset","确定清空？");
        Step(panel,UnityEngine.KeyCode.Escape);
        Check((bool)Get(panel,"visible") && Get(panel,"confirmAction")==null && api.last==null,"Esc failed to cancel safely");
        Call(panel,"Ask","storyReset","确定清空？");
        UnityEngine.GUI.enabled=true;
        UnityEngine.GUILayout.click="确认执行";
        Call(panel,"Draw",7808);
        UnityEngine.GUILayout.click=null;
        Check(api.last!=null && (bool)api.last["confirmed"] && (string)api.last["action"]=="storyReset" && (string)api.last["token"]=="test-token","Confirmation did not use the existing local session");
        string nonce=(string)api.last["requestId"];
        panel.PlayerActionReply(new Hashtable{{"requestId","old reply"},{"message","Wrong request"}});
        Check((string)Get(panel,"pendingAction")==nonce,"An unrelated reply cleared the current operation");
        panel.PlayerActionReply(new Hashtable{{"requestId",nonce},{"succeeded",false},{"message","请先回主城。"}});
        Check(Get(panel,"pendingAction")==null && (string)Get(panel,"message")=="请先回主城。","A refused request lost its feedback");
        Step(panel,UnityEngine.KeyCode.Escape);
        Check(!(bool)Get(panel,"visible") && !ui.blockInput,"Closing did not return game controls");
        scene.SceneName="battle"; api.last=null;
        Call(panel,"SendPlayerAction","refill",false);
        Check(api.last==null,"Town shortcut ran during a battle");
        UnityEngine.Input.press=UnityEngine.KeyCode.F9;
        Check(!OniDebugSurface.ChatToggleKey(UnityEngine.KeyCode.F9),"F9 still opens chat");
        UnityEngine.Input.shift=true;
        Check(OniDebugSurface.ChatToggleKey(UnityEngine.KeyCode.F9),"Shift+F9 no longer opens chat");
        return 0;
    }
}
