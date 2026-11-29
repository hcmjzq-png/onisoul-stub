// A deterministic engine boundary fixture; executes the real injected helper.
using System;
using System.Collections.Generic;
using UnityEngine;
namespace UnityEngine {
    public class Object {
        public static int findMany,findOne;
        public static Object[] active = new Object[0];
        public static Object FindObjectOfType(Type type) { findOne++; return null; }
        public static Object[] FindObjectsOfType(Type type) { findMany++; var result=new List<Object>();foreach(var item in active)if(type.IsInstanceOfType(item))result.Add(item);var array=Array.CreateInstance(type,result.Count);for(int i=0;i<result.Count;i++)array.SetValue(result[i],i);return (Object[])array; }
    }
    public class GameObject : Object {
        public Transform transform=new Transform();
        public string name; public bool activeSelf=true; public bool active { get{return activeSelf;}set{activeSelf=value;} }
        public List<Component> components=new List<Component>();
        public T AddComponent<T>() where T:Component,new(){T value=new T();value.gameObject=this;components.Add(value);return value;}
    }
    public class Component : Object {
        public static int childScans;
        public GameObject gameObject; public string name {get{return gameObject.name;}}
        public Transform transform {get{return gameObject.transform;}}
        public Camera camera {get{return GetComponent<Camera>();}}
        public T GetComponent<T>() where T:class {foreach(var c in gameObject.components)if(c is T)return c as T;return null;}
        public T[] GetComponentsInChildren<T>(bool inactive) where T:class {childScans++; var values=new List<T>();foreach(var c in gameObject.components)if(c is T)values.Add(c as T);return values.ToArray();}
    }
    public class MonoBehaviour : Component {}
    public class Transform {public Vector3 localScale=new Vector3(1,1,1);}
    public class Camera : Component {public float orthographicSize;public bool isOrthoGraphic=true;public bool enabled=true;}
    public class Collider : Component {public bool enabled=true;}
    public static class Screen {public static int width=1280,height=720;}
    public static class Application {static string scene="title";public static int sceneReads;public static string loadedLevelName{get{sceneReads++;return scene;}set{scene=value;}}}
    public static class PlayerPrefs {public static Dictionary<string,int> data=new Dictionary<string,int>();public static int saves;public static int GetInt(string key,int fallback){return data.ContainsKey(key)?data[key]:fallback;}public static void SetInt(string key,int value){data[key]=value;}public static void Save(){saves++;}}
    public enum KeyCode {F9, LeftShift, RightShift}
    public static class Input {public static bool f9,shift=true;public static bool GetKeyDown(KeyCode key){bool value=f9;f9=false;return value;}public static bool GetKey(KeyCode key){return shift && key==KeyCode.LeftShift;}}
    public struct Vector3 {public float x,y,z;public Vector3(float a,float b,float c){x=a;y=b;z=c;}}
    public struct Quaternion {public static Quaternion identity {get{return new Quaternion();}}}
    public struct Matrix4x4 {public float scale; public static Matrix4x4 TRS(Vector3 p,Quaternion q,Vector3 s){return new Matrix4x4{scale=s.x};}public static Matrix4x4 operator*(Matrix4x4 a,Matrix4x4 b){return new Matrix4x4{scale=a.scale*b.scale};}}
    public static class GUI {public static Matrix4x4 matrix=new Matrix4x4{scale=1};}
    public struct Rect {public float x,y,width,height;public Rect(float a,float b,float c,float d){x=a;y=b;width=c;height=d;}}
    public static class Mathf {public static float Min(float a,float b){return Math.Min(a,b);}public static float Clamp(float n,float min,float max){return Math.Max(min,Math.Min(max,n));}}
}
public class GlobalCamera:Component {public static int registrations,removals;public int registered,removed;public void registUIManagerCamera(){registered++;registrations++;UnityEngine.Object.FindObjectOfType(typeof(GlobalCamera));}public void unregistUIManagerCamera(){removed++;removals++;UnityEngine.Object.FindObjectOfType(typeof(GlobalCamera));}}
public class FullScreenChanger:Component {public delegate void CallBack();public bool isFullScreen;}
public class PoliticMapCamera:Component {public float orthoMin_=300,orthoMax_=450;}
public class Option:Component {public GameObject fullScreenMask_;}
public class WindowMaskColor:Component {}
public class WindowMaskPanel:Component {}
public class EZScreenPlacement:UnityEngine.Object {public Camera RenderCamera;public int calls;public void SetCamera(Camera camera){calls++;}}
public static class RuntimeTest {
    static int assertions,steadyFrames;
    static void Eq(float actual,float expected,string name){assertions++;if(Math.Abs(actual-expected)>0.001)throw new Exception(name+": "+actual+" != "+expected);}
    static Camera Cam(string name,float size){var go=new GameObject{name=name};var camera=go.AddComponent<Camera>();camera.orthographicSize=size;return camera;}
    static void Scene(string name){Application.loadedLevelName=name;OniWidescreen52.Dirty();} // native getSceneCamera event
    static void Stable(OniWidescreen52 driver,string name){
        int many=UnityEngine.Object.findMany,one=UnityEngine.Object.findOne,children=Component.childScans,reg=GlobalCamera.registrations,unreg=GlobalCamera.removals,reads=Application.sceneReads;
        for(int i=0;i<120;i++){driver.LateUpdate();steadyFrames++;}
        Eq(UnityEngine.Object.findMany,many,name+" zero FindObjectsOfType");Eq(UnityEngine.Object.findOne,one,name+" zero FindObjectOfType");Eq(Component.childScans,children,name+" zero GetComponentsInChildren");Eq(GlobalCamera.registrations,reg,name+" zero registrations");Eq(GlobalCamera.removals,unreg,name+" zero unregistrations");
        Eq(Application.sceneReads,reads,name+" zero scene-name string reads");
    }
    static void StartOrder(OniWidescreen52 driver,bool startFirst,bool zoomOut){
        Scene("politic");Screen.width=1920;Screen.height=1080;
        var camera=Cam("MapCamera",300);var map=camera.gameObject.AddComponent<PoliticMapCamera>();
        if(startFirst && zoomOut)camera.orthographicSize=map.orthoMax_; // original Start selected max=450
        OniWidescreen52.SetCamera(camera,360);
        if(!startFirst){map.orthoMin_=camera.orthographicSize;map.orthoMax_=map.orthoMin_*1.5f;if(zoomOut)camera.orthographicSize=map.orthoMax_;}
        for(int round=0;round<3;round++){
            OniWidescreen52.Map(map);Eq(map.orthoMin_,540,"Start order high min");Eq(map.orthoMax_,810,"Start order high max");
            Screen.width=1280;Screen.height=720;OniWidescreen52.Map(map);Eq(map.orthoMin_,300,"Start order 720 min");Eq(map.orthoMax_,450,"Start order 720 max");
            Eq(camera.orthographicSize,zoomOut?450:300,"Start order retains zoom preference");Screen.width=1920;Screen.height=1080;
        }
    }
    public static int Main(){try{return Run();}catch(Exception error){Console.Error.WriteLine(error.Message);return 1;}}
    static int Run(){
        var driver=new OniWidescreen52();var global=Cam("GlobalCamera",360);var chat=Cam("ChatCamera",360);var battle=Cam("Battle",360.05f);
        var g=chat.gameObject.AddComponent<GlobalCamera>();var click=chat.gameObject.AddComponent<Collider>();var disabled=chat.gameObject.AddComponent<Collider>();disabled.enabled=false;
        var placement=new EZScreenPlacement{RenderCamera=global};UnityEngine.Object.active=new UnityEngine.Object[]{global,chat,battle,placement};
        OniWidescreen52.SetCamera(battle,360);driver.LateUpdate();Eq(battle.orthographicSize,360,"720 original setter");Eq(placement.calls,0,"720 no reposition");Eq(chat.enabled?1:0,0,"default hidden");Eq(click.enabled?1:0,0,"click disabled");Eq(chat.gameObject.active?1:0,1,"IRC object stays active");
        Stable(driver,"720 hidden");
        Screen.width=1920;Screen.height=1080;Scene("politic");var ui=Cam("UICamera",360);var map=Cam("MapCamera",300);var mapController=map.gameObject.AddComponent<PoliticMapCamera>();
        var maskColor=new GameObject().AddComponent<WindowMaskColor>();var maskPanel=new GameObject().AddComponent<WindowMaskPanel>();
        UnityEngine.Object.active=new UnityEngine.Object[]{global,chat,ui,map,placement,maskColor,maskPanel};driver.LateUpdate();Eq(ui.orthographicSize,540,"politic UI");Eq(global.orthographicSize,540,"politic global");Eq(mapController.orthoMin_,540,"map min");Eq(mapController.orthoMax_,810,"map max");Eq(map.orthographicSize,540,"map zoom clamped");Eq(maskColor.transform.localScale.x,1.5f,"town modal fade covers viewport");Eq(maskPanel.transform.localScale.y,1.5f,"town modal click mask covers viewport");
        map.orthographicSize=700;driver.LateUpdate();Eq(map.orthographicSize,700,"user zoom preserved");Eq(placement.calls,1,"placement idempotent");
        Stable(driver,"1080 hidden");
        var lateClick=chat.gameObject.AddComponent<Collider>();int before=g.removed;g.registUIManagerCamera();OniWidescreen52.GlobalsRegistered();driver.LateUpdate();Eq(g.removed,before+1,"native setup unregisters exactly once");Eq(lateClick.enabled?1:0,0,"native setup caches new hidden collider");Stable(driver,"native setup hidden");
        var old=OniWidescreen52.BeginGUI();Eq(GUI.matrix.scale,1,"politic no double scale");OniWidescreen52.EndGUI(old);
        Screen.width=1;Screen.height=1;driver.LateUpdate();OniWidescreen52.Map(mapController);Eq(map.orthographicSize,700,"iframe preserves camera");
        Screen.width=1600;Screen.height=900;driver.LateUpdate();Eq(mapController.orthoMin_,450,"900 map min");Eq(mapController.orthoMax_,675,"900 map max");Eq(map.orthographicSize,700f*450/540,"900 keeps zoom ratio");
        Screen.width=1280;Screen.height=720;driver.LateUpdate();Eq(mapController.orthoMin_,300,"720 map restored");Eq(global.orthographicSize,360,"720 global restored");Eq(maskPanel.transform.localScale.x,1,"720 modal mask restored");
        Screen.width=1920;Screen.height=1080;var effect=Cam("EffCamera",33);effect.isOrthoGraphic=false;
        foreach(string scene in new[]{"quest","vsBattle","giganticRaidBoss","onikuji","deck","mypage","raidBoss","vsSetting","title"}){
            Scene(scene);UnityEngine.Object.active=new UnityEngine.Object[]{global,chat,battle,effect,placement,maskColor,maskPanel};
            OniWidescreen52.SetCamera(battle,540);driver.LateUpdate();Eq(battle.orthographicSize,360.05f,scene+" original .05");Eq(global.orthographicSize,360,scene+" global");Eq(effect.orthographicSize,33,scene+" perspective");
            old=OniWidescreen52.BeginGUI();Eq(GUI.matrix.scale,1.5f,scene+" GUI scale");Eq(OniWidescreen52.Width(),1280,"logical width");Eq(OniWidescreen52.Height(),720,"logical height");OniWidescreen52.EndGUI(old);Eq(GUI.matrix.scale,1,"matrix restored");
            var rect=OniWidescreen52.FriendRect(new Rect(800,500,250,24));Eq(rect.x,515,"friend cached x");Eq(rect.y,348,"friend cached y");
            battle.orthographicSize=375;driver.LateUpdate();Eq(battle.orthographicSize,375,"scene camera animation remains native");
            Eq(maskColor.transform.localScale.x,1,"non-town modal mask restored");
            Scene("politic");UnityEngine.Object.active=new UnityEngine.Object[]{global,chat,ui,map,placement,maskColor,maskPanel};driver.LateUpdate();Eq(global.orthographicSize,540,"return town");
        }
        int regBefore=g.registered,scans=UnityEngine.Object.findMany,childrenBefore=Component.childScans;
        Input.shift=false;Input.f9=true;driver.LateUpdate();Eq(chat.enabled?1:0,0,"plain F9 reserved for packs");
        Input.shift=true;Input.f9=true;driver.LateUpdate();Eq(chat.enabled?1:0,1,"Shift+F9 show camera");Eq(click.enabled?1:0,1,"Shift+F9 restore collider");Eq(disabled.enabled?1:0,0,"original disabled preserved");Eq(g.registered,regBefore+1,"UI camera restored once");Eq(PlayerPrefs.data["oni.chat.visible.52"],1,"saved shown");
        Eq(lateClick.enabled?1:0,1,"new collider restored when shown");
        Eq(UnityEngine.Object.findMany,scans,"F9 uses cached cameras");Eq(Component.childScans,childrenBefore,"F9 uses cached colliders");Stable(driver,"shown");
        driver.LateUpdate();Eq(g.registered,regBefore+1,"show idempotent");Input.f9=true;driver.LateUpdate();Eq(chat.enabled?1:0,0,"F9 hide");Eq(PlayerPrefs.saves,2,"persist both toggles");Stable(driver,"hidden again");
        regBefore=g.registered;g.registUIManagerCamera();OniWidescreen52.GlobalsRegistered();Input.f9=true;driver.LateUpdate();Eq(g.registered,regBefore+1,"native setup and F9 show do not register twice");Stable(driver,"native setup shown");Input.f9=true;driver.LateUpdate();
        var option=new Option{fullScreenMask_=new GameObject()};Eq(OniWidescreen52.SuppressMask(option)?1:0,1,"suppress mask");Eq(option.fullScreenMask_.active?1:0,0,"mask disabled");Eq(OniWidescreen52.ExitForBrowser(new FullScreenChanger{isFullScreen=true})?1:0,0,"iframe no fullscreen exit");
        int callbacks=0;Eq(OniWidescreen52.SkipFullscreen(delegate{callbacks++;})?1:0,1,"high fullscreen ignored");Eq(callbacks,1,"high fullscreen callback completed");
        Screen.width=1920;Screen.height=720;Eq(OniWidescreen52.SkipFullscreen(null)?1:0,1,"wide fullscreen ignored");Screen.width=1280;Screen.height=900;Eq(OniWidescreen52.SkipFullscreen(null)?1:0,1,"tall fullscreen ignored");
        Screen.height=720;Eq(OniWidescreen52.SkipFullscreen(delegate{callbacks++;})?1:0,0,"720 native fullscreen preserved");Eq(callbacks,1,"720 callback left to native method");
        StartOrder(driver,true,true);StartOrder(driver,false,true);StartOrder(driver,true,false);StartOrder(driver,false,false);
        Console.WriteLine("runtime assertions="+assertions+"; steady_frames="+steadyFrames+"; steady_discovery_child_scans_registrations=0; map_start_orders=2; zoom_preferences=2; map_roundtrips=12; scenes=9; no engine/GUI started");return 0;
    }
}
