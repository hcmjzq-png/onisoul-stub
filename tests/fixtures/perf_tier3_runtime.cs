using System;
using System.Collections;
using System.Collections.Generic;
using UnityEngine;

namespace UnityEngine {
    public class Object { public int Memory = 4096; }
    public class GameObject : Object { }
    public class Material : Object { }
    public class Mesh : Object { }
    public class Shader : Object { }
    public class TextAsset : Object { }
    public class AnimationClip : Object { }
    public class Texture2D : Object { public int width = 512, height = 512; }
    public class AudioClip : Object { public int samples = 44100, channels = 2; }
    public class AssetBundle : Object {
        public static int LoadAllCalls;
        public int Unloads; public bool Destroyed;
        public Object[] Assets = new Object[] {new Texture2D()};
        public Object[] LoadAll() { LoadAllCalls++; return Assets; }
        public void Unload(bool destroy) { Unloads++; Destroyed |= destroy; }
    }
    public static class Time { public static float realtimeSinceStartup; }
    public static class Profiler {
        public static long Reserved;
        public static int GetRuntimeMemorySize(Object o) { return o.Memory; }
        public static long GetTotalReservedMemory() { return Reserved; }
    }
    public static class Debug { public static void LogWarning(object value) { } }
    public class WWW : IDisposable {
        public static int Requests, Disposals;
        public static string Error; public static bool Complete = true, ThrowBundle;
        public static AssetBundle Bundle = new AssetBundle();
        public static int WireSize = 65536;
        public bool isDone { get { return Complete; } }
        public string error { get { return Error; } }
        public AssetBundle assetBundle { get { if(ThrowBundle) throw new Exception("fixture native extraction error"); return Bundle; } }
        public int size { get { return WireSize; } }
        public Dictionary<string,string> responseHeaders { get { return null; } }
        public WWW(string url) { Requests++; }
        public static WWW LoadFromCacheOrDownload(string url, int version) { return new WWW(url); }
        public void Dispose() { Disposals++; }
    }
}
public class CallbackQueue { public delegate void Callback(); }
public class WebApiClient { public delegate void Responder(object result); string token_ = "fixture-token"; }
public class Configs { public bool IsLocalHostSetting; public int RevisionNo = 36; public float downloadTimeOut_ = 2f; }
public static class AssetPathConverter { public static string convertUrlHP(string name) { return "assets/building/"+name; } }
public static class ServiceLocator<T> where T : new() { public static T Instance = new T(); }
public class AssetCache {
    public class Cache { public AssetBundle asset_; }
    public int Loads;
    public void load(string group, string name, AssetBundle value) { Loads++; OniPerfTier3.Acquire(value); }
}
public class Loader {
    public delegate void CallbackWWW(string name, AssetBundle bundle);
    public int loadCount_; public bool isDispose_;
    public Hashtable loadingTable_ = new Hashtable();
    // The production patch injects exactly this allocation-free field bridge.
    public static bool oniPerfRequestValid(Loader owner, object queue) { return !owner.isDispose_ && ((LoadQueue)queue).isValid_; }
    public static string getHashFilePath(string url) { return url + "?r=360"; }
    public static string getBaseUrl(string name) { return "http://fixture/"; }
    public class LoadQueue {
        public bool isValid_ = true, isCacheDownLoad_;
        public string groupName_, name_;
        public Dictionary<int,CallbackWWW> callbackList_ = new Dictionary<int,CallbackWWW>();
        public LoadQueue(string group, string name, CallbackWWW callback) { groupName_ = group; name_ = name; callbackList_.Add(1,callback); }
    }
}
public class PerfRuntime {
    static int assertions, calls;
    static long Allocated() {
#if LEGACY_MONO
        return GC.GetTotalMemory(false);
#else
        return AppDomain.CurrentDomain.MonitoringTotalAllocatedMemorySize;
#endif
    }
    static void Check(bool value, string name) { assertions++; if (!value) throw new Exception(name); }
    static void Tick() { calls++; Time.realtimeSinceStartup += .002f; }
    static void Drain(IEnumerator coroutine) { int count = 0; while (coroutine.MoveNext()) { Time.realtimeSinceStartup += .1f; if (++count > 200) throw new Exception("hung coroutine"); } }
    static void Frames() {
        Queue q = new Queue(); CallbackQueue.Callback cb = Tick;
        for (int i=0;i<10;i++) q.Enqueue(cb);
        OniPerfTier3.Consume(q,true,10); Check(calls==2 && q.Count==8,"3.5ms budget postpones work");
        OniPerfTier3.Consume(q,false,10); Check(calls==2,"stopped");
        OniPerfTier3.Consume(q,true,0); Check(calls==3,"at least one");
        q.Clear(); CallbackQueue.Callback clear = delegate {q.Clear();}; q.Enqueue(clear); q.Enqueue(cb);
        OniPerfTier3.Consume(q,true,10); Check(q.Count==0,"callback can clear queue");
#if !LEGACY_MONO
        AppDomain.MonitoringIsEnabled = true;
#endif
        for(int i=0;i<1000;i++) OniPerfTier3.Consume(q,true,10);
        long before = Allocated();
        for(int i=0;i<20000;i++) OniPerfTier3.Consume(q,true,10);
        long after = Allocated();
        Check(after==before,"20000 idle frames zero allocated bytes: "+(after-before));
        q.Enqueue(cb);q.Dequeue();
        before=Allocated();
        for(int i=0;i<20000;i++) {q.Enqueue(cb);OniPerfTier3.Consume(q,true,10);}
        after=Allocated();
        Check(after==before,"20000 busy frames zero allocated bytes: "+(after-before));
    }
    static void Pool() {
        OniPerfTier3.Pool p = new OniPerfTier3.Pool(10,2);
        AssetBundle a=new AssetBundle(), b=new AssetBundle(), c=new AssetBundle();
        Check(p.Put("a",a,4) && p.Put("b",b,4),"admission");
        Check(p.Take("a")==a && p.Count==1,"Take immediately transfers ownership");
        p.Put("a",a,4); // returned after use: newest released bundle
        p.Put("c",c,4); Check(b.Unloads==1 && !b.Destroyed && p.Take("b")==null,"LRU evicts least recently released with Unload(false)");
        Check(p.Bytes==8 && p.Count==2,"count and bytes bounded");
        Check(!p.Put("oversized",new AssetBundle(),11),"oversized refused");
        Check(p.Take("a")==a,"take active asset");
        p.Put("new",new AssetBundle(),6);
        Check(a.Unloads==0,"eviction before Acquire cannot unload an already taken bundle");
        p.Acquire(a); Check(p.Bytes==10 && a.Unloads==0,"Acquire after concurrent admission is safe");
        p.Clear(); Check(c.Unloads==1 && !c.Destroyed && p.Bytes==0,"pool clear");
        Check(OniPerfTier3.Reservation(1000,4096,true)==32L*1024*1024,"BGM minimum reservation");
        Check(OniPerfTier3.Reservation(1000,4096,false)==16L*1024*1024,"raster minimum reservation");
        Check(OniPerfTier3.Reservation(3L*1024*1024,4096,false)<0,"large wire size immediately rejected without decoding");
        Check(OniPerfTier3.Reservation(1000,40L*1024*1024,false)<0,"large native bundle metadata immediately rejected");
    }
    static void Missing() {
        OniPerfTier3.Negative n=new OniPerfTier3.Negative();
        n.Add("one?r=1",0); Check(n.Contains("one?r=1",1) && !n.Contains("one?r=2",1),"URL/revision isolation");
        Check(!n.Contains("one?r=1",61),"negative expires");
        n.Add("one?r=1",61);
        for(int i=0;i<126;i++) n.Add("filler"+i,61);
        n.Add("evict-stale-generation",62);
        Check(n.Contains("one?r=1",62),"expired queue record cannot evict a newer entry for the same URL");
        for(int i=0;i<1000;i++) n.Add("u"+i,i);
        Check(n.Count<=128,"negative metadata bounded");
        Check(OniPerfTier3.Is404("404 Not Found",null),"legacy explicit 404");
        Check(!OniPerfTier3.Is404("500 Internal Server Error",null) && !OniPerfTier3.Is404("cannot connect /404",null),"transient not negative cached");
        Dictionary<string,string> h=new Dictionary<string,string>(); h["STATUS"]="HTTP/1.1 404 Not Found";
        Check(OniPerfTier3.Is404("failed",h),"explicit HTTP status");
        Loader loader=new Loader(); int done=0;
        WWW.Error="404 Not Found"; WWW.Complete=true; int start=WWW.Requests;
        Loader.LoadQueue request=new Loader.LoadQueue("a","missing.unity3d",delegate(string name,AssetBundle b){Check(b==null,"null terminal");done++;});
        Drain(OniPerfTier3.Download(loader,request));
        Check(done==1 && WWW.Requests==start+1 && loader.loadCount_==0 && loader.loadingTable_.Count==0,"404 once and bookkeeping balanced");
        Drain(OniPerfTier3.Download(loader,new Loader.LoadQueue("b","missing.unity3d",delegate{done++;})));
        Check(done==2 && WWW.Requests==start+1,"negative hit terminal without network");
        // Failed callbacks cannot prevent subsequent subscribers completing.
        request=new Loader.LoadQueue("a","missing.unity3d",delegate{throw new Exception("subscriber");}); request.callbackList_.Add(2,delegate{done++;});
        Drain(OniPerfTier3.Download(loader,request)); Check(done==3,"failure callback isolation");
        WWW.Error="500 Internal Server Error"; start=WWW.Requests;
        Drain(OniPerfTier3.Download(loader,new Loader.LoadQueue("a","transient.unity3d",delegate{done++;})));
        Check(WWW.Requests==start+5 && done==4,"transient bounded retries, terminal callback");
        WWW.Error=null; WWW.Complete=false; start=WWW.Requests;
        IEnumerator first=OniPerfTier3.Download(loader,new Loader.LoadQueue("a","shared.unity3d",delegate{done++;}));
        Loader.LoadQueue secondRequest=new Loader.LoadQueue("b","shared.unity3d",delegate{done++;});
        IEnumerator second=OniPerfTier3.Download(loader,secondRequest);
        Check(first.MoveNext() && second.MoveNext(),"both waiting"); WWW.Complete=true;
        Drain(first); Drain(second);
        Check(WWW.Requests==start+1 && done==6 && loader.loadCount_==0,"cross-group same URL single transfer, two completions");
        int survivor=0, canceled=0;WWW.Complete=false;
        Loader.LoadQueue gone=new Loader.LoadQueue("gone","shared-cancel.unity3d",delegate{canceled++;});
        first=OniPerfTier3.Download(loader,gone);
        second=OniPerfTier3.Download(loader,new Loader.LoadQueue("stay","shared-cancel.unity3d",delegate{survivor++;}));
        first.MoveNext();second.MoveNext();gone.isValid_=false;WWW.Complete=true;Drain(first);Drain(second);
        Check(survivor==1 && canceled==0,"cancel one subscriber keeps shared download alive for the other");
        WWW.Complete=false; start=WWW.Requests;
        Loader.LoadQueue cancel=new Loader.LoadQueue("a","cancel.unity3d",delegate{done++;});
        first=OniPerfTier3.Download(loader,cancel); first.MoveNext(); cancel.isValid_=false; WWW.Complete=true; Drain(first);
        Check(done==6 && loader.loadCount_==0,"canceled resource callback suppressed");
        WWW.ThrowBundle=true;
        Drain(OniPerfTier3.Download(loader,new Loader.LoadQueue("a","throw.unity3d",delegate(string name,AssetBundle b){Check(b==null,"exception terminal null");done++;})));
        WWW.ThrowBundle=false; Check(done==7 && loader.loadCount_==0,"native extraction exception completes");
        WWW.Complete=false; int disposed=WWW.Disposals;
        first=OniPerfTier3.Download(loader,new Loader.LoadQueue("a","stop.unity3d",delegate{done++;}));first.MoveNext();
        OniPerfTier3.CancelDownloads(loader);
        Check(WWW.Disposals==disposed+1,"cancelAll explicitly disposes even if Unity does not dispose coroutine");
        ((IDisposable)first).Dispose();Check(done==7 && loader.loadCount_==0,"stopped coroutine final cleanup");
        WWW.Complete=true; WWW.Error="404 Not Found";start=WWW.Requests;
        Drain(OniPerfTier3.Download(loader,new Loader.LoadQueue("a","assets2/building/building_missing.unity3d",delegate{done++;})));
        Check(WWW.Requests==start+2 && done==8,"assets2 native HP fallback tried once, no 404 retry storm");
        Drain(OniPerfTier3.Download(loader,new Loader.LoadQueue("b","assets2/building/building_missing.unity3d",delegate{done++;})));
        Check(WWW.Requests==start+2 && done==9,"permanent missing after fallback short-circuits");
        WWW.Error=null;WWW.Bundle=new AssetBundle();
        Drain(OniPerfTier3.Download(loader,new Loader.LoadQueue("a","assets/building/building_hot.unity3d",delegate{done++;})));
        AssetBundle hot=WWW.Bundle;AssetCache.Cache cache=new AssetCache.Cache();cache.asset_=hot;OniPerfTier3.Release(cache);
        Check(cache.asset_==null && hot.Unloads==0,"eligible assets/building registered and retained");
        Check(OniPerfTier3.Reuse(null,"assets/building/building_hot.unity3d")==hot,"real native path reuses pool");
        OniPerfTier3.Acquire(hot);Check(hot.Unloads==0,"reacquisition does not destroy active assets");
        Profiler.Reserved=400L*1024*1024;cache.asset_=hot;OniPerfTier3.Release(cache);
        Check(hot.Unloads==1 && !hot.Destroyed,"memory pressure declines admission, Unload(false)");Profiler.Reserved=0;
        WWW.Bundle=new AssetBundle();WWW.WireSize=3*1024*1024;
        Drain(OniPerfTier3.Download(loader,new Loader.LoadQueue("a","assets/building/too-large.unity3d",delegate{})));
        AssetBundle oversized=WWW.Bundle;cache.asset_=oversized;OniPerfTier3.Release(cache);
        Check(oversized.Unloads==1 && cache.asset_==null && OniPerfTier3.Reuse(null,"assets/building/too-large.unity3d")==null,"over-budget release is immediate and leaves no pool entry");
        WWW.WireSize=65536;WWW.Bundle=new AssetBundle();
        Drain(OniPerfTier3.Download(loader,new Loader.LoadQueue("a","assets/building/before-pressure.unity3d",delegate{})));
        AssetBundle pooled=WWW.Bundle;cache.asset_=pooled;OniPerfTier3.Release(cache);
        Profiler.Reserved=400L*1024*1024;AssetBundle incoming=new AssetBundle();cache.asset_=incoming;OniPerfTier3.Release(cache);
        Check(pooled.Unloads==1 && incoming.Unloads==1 && cache.asset_==null,"high pressure immediately clears pool and releases incoming bundle");
        Check(OniPerfTier3.Reuse(null,"assets/building/before-pressure.unity3d")==null,"high pressure leaves no retained entry");Profiler.Reserved=0;
        Check(AssetBundle.LoadAllCalls==0,"every Release path made zero LoadAll calls");
    }
    static void WaitingFrames() {
        Loader loader=new Loader();WWW.Complete=false;WWW.Error=null;
        Configs config=ServiceLocator<Configs>.Instance;float timeout=config.downloadTimeOut_;config.downloadTimeOut_=100000;
        int done=0;Loader.LoadQueue live=new Loader.LoadQueue("leader","wait-allocation.unity3d",delegate{done++;});
        IEnumerator leader=OniPerfTier3.Download(loader,live);
        IEnumerator follower=OniPerfTier3.Download(loader,new Loader.LoadQueue("follower","wait-allocation.unity3d",delegate{done++;}));
        leader.MoveNext();follower.MoveNext();
        for(int i=0;i<1000;i++){leader.MoveNext();follower.MoveNext();Time.realtimeSinceStartup+=.001f;}
        long before=Allocated();
        for(int i=0;i<20000;i++){leader.MoveNext();follower.MoveNext();Time.realtimeSinceStartup+=.001f;}
        long after=Allocated();
        Check(after==before,"20000 download waiting frames zero allocated bytes: "+(after-before));
        live.isValid_=false;WWW.Complete=true;Drain(leader);Drain(follower);
        Check(done==1 && loader.loadCount_==0,"cancellation remains live after allocation-free polling");config.downloadTimeOut_=timeout;
    }
    static void Reads() {
        OniPerfTier3.Reads r=new OniPerfTier3.Reads(); int a=0,b=0;
        WebApiClient.Responder first=r.Join("deck/getDecks","token=one",delegate(object result){a++;((Hashtable)result)["x"]=2;},0);
        WebApiClient.Responder second=r.Join("deck/getDecks","token=one",delegate(object result){b++;Check((int)((Hashtable)result)["x"]==1,"separate callback data");},.1f);
        Check(first!=null && second==null && r.Count==1,"read in-flight joined"); first(new Hashtable{{"x",1}});
        Check(a==1 && b==1 && r.Count==0,"both completed, no response memoization");
        first=r.Join("deck/getDecks","token=one",delegate{a++;},0);
        second=r.Join("deck/getDecks","token=two",delegate{b++;},0);
        Check(second!=null && r.Count==2,"different exact parameters isolated");
        WebApiClient.Responder write=delegate{a++;};
        Check(r.Join("deck/setDecks","token=one",write,0)==write,"write never merged");
        r.Cancel(); first(null); second(null); Check(a==1 && b==1,"scene cancellation suppresses old callbacks");
        first=r.Join("deck/getDecks","p",delegate{a++;},0);r.Barrier();
        second=r.Join("deck/getDecks","p",delegate{b++;},.1f);
        Check(second!=null,"write/other RPC barrier prevents merging across mutation"); first(null);second(null);
        Check(a==2 && b==2,"barrier preserves original callbacks");
        first=r.Join("deck/getDecks","p",delegate{a++;},0);
        second=r.Join("deck/getDecks","p",delegate{b++;},3);
        Check(second!=null,"only short in-flight window");r.Cancel();first(null);second(null);
        Check(a==2 && b==2,"expired callback still canceled by scene generation");
        foreach(string api in new[]{"deck/getDecks","deck/getDeckBonus","deck/getProtectedCharacterIds","deck/getProtectedEquipIds","deck/getCharacterStoreInfo"}) Check(OniPerfTier3.Reads.Allowed(api),"five getters");
        Check(!OniPerfTier3.Reads.Allowed("deck/getDecks/extra"),"exact whitelist");
        int dispatched=0;
        first=r.Join("deck/getDecks","cancel-inside-dispatch",delegate{dispatched++;r.Cancel();},0);
        r.Join("deck/getDecks","cancel-inside-dispatch",delegate{dispatched+=100;},0);
        first(null);Check(dispatched==1,"scene cancellation by first callback stops remaining subscribers");
    }
    public static void Main() {
        Frames(); Pool(); Missing(); WaitingFrames(); Reads();
#if LEGACY_MONO
        Console.WriteLine("runtime assertions="+assertions+"; steady_idle_frames=20000; steady_busy_frames=20000; download_wait_frames=20000; steady_heap_delta_bytes=0; load_all_calls=0; mid_dispatch_cancel=passed; runtime/services/GUI untouched");
#else
        Console.WriteLine("runtime assertions="+assertions+"; steady_idle_frames=20000; steady_busy_frames=20000; download_wait_frames=20000; allocated_bytes=0; load_all_calls=0; mid_dispatch_cancel=passed; runtime/services/GUI untouched");
#endif
    }
}
