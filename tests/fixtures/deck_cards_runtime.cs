using System;
using System.Collections;
using System.Collections.Generic;
using UnityEngine;

namespace UnityEngine
{
    public class Object { public bool Destroyed; public static void Destroy(Object value) { value.Destroyed = true; } }
    public class GameObject : Object
    {
        public Camera Camera;
        public RenderingSnapshotWorker Worker;
        public CharacterConflateBase Basis;
        public T GetComponent<T>() where T : class { return Camera as T ?? Worker as T ?? Basis as T; }
    }
    public class Camera : Object { public bool enabled = true; public RenderTexture targetTexture; }
    public class Texture : Object { }
    public class RenderTexture : Texture { public bool Released; public void Release() { Released = true; } }
    public enum TextureFormat { ARGB32, RGBA32, RGB24, DXT1, DXT5, RGB565, ARGB4444, Alpha8 }
    public class Texture2D : Texture
    {
        public int width = 128, height = 256, mipmapCount = 1;
        public TextureFormat format = TextureFormat.DXT5;
    }
    public class Material { public Texture mainTexture; }
    public class Renderer { public bool isVisible; public Material material = new Material(); }
    public class Transform { public Vector3 localEulerAngles; }
    public struct Vector3 { public float y; }
    public static class Profiler
    {
        public static int Reserved;
        public static int GetTotalReservedMemory() { return Reserved; }
        public static int GetRuntimeMemorySize(Object texture) { return 0; }
    }
}

public class DeckCards
{
    public DeckConflateCards characters_ = new DeckConflateCards(), storage_ = new DeckConflateCards();
    public List<CharacterConflateBase> PageBases = new List<CharacterConflateBase>();
}
public class DeckConflateCards { public delegate void Callback(CharacterConflateFablic fablic); }
public class CharacterConflateBase { public CardStatus Status; public CharacterConflateFablic LastFablic; }
public class CharacterConflateFablic
{
    public class Sprite { public Renderer renderer = new Renderer(); }
    public Sprite fowardSprite_ = new Sprite(), backSprite_ = new Sprite();
    public RenderingSnapshot IsRendererTex_Foward;
    public Transform transform = new Transform();
    public bool IsPost;
    public CharacterConflateBase ParentBase;
}
public class CardStatus { }
public class CharacterStatus : CardStatus { public string BaseCardId; public int Grade; }
public class CharacterTableAccessor
{
    public string getAssetName(string id, int grade) { return id; }
    public string getImageName(string id, int grade, string face) { return id + face; }
}
public static class AssetPathConverter { public static string convertUnity3dUrl(string id) { return id; } }
public static class Loader
{
    public static string Revision = "?r=25";
    public static string getBaseUrl(string bundle) { return "http://example.invalid/"; }
    public static string getHashFilePath(string url) { return url + Revision; }
}
public static class ServiceLocator<T> where T : new() { public static T Instance = new T(); }
public class AsyncAssetLoader
{
    public uint Loads, Cancels;
    public Action<Texture2D> Deliver;
    public uint load(string bundle, string image, string group, Action<Texture2D> callback)
    { Deliver = callback; return ++Loads; }
    public bool cancel<T>(uint id) { Cancels++; return true; }
}
public class RenderingSnapshotWorker : UnityEngine.Object
{
    public bool enabled = true, Stopped;
    public void StopAllCoroutines() { Stopped = true; }
}
public class RenderingSnapshot
{
    public delegate void Callback(Texture texture);
    public Texture Snapshot;
    public GameObject Worker = new GameObject { Camera = new Camera(), Worker = new RenderingSnapshotWorker() };
}

static class DeckCardsRuntimeFixture
{
    static DeckCards deck;
    static int fronts, backs;
    static RenderingSnapshot render;
    static RenderingSnapshot.Callback submit;
    static AsyncAssetLoader loader = ServiceLocator<AsyncAssetLoader>.Instance;

    static void Check(bool value, string message) { if (!value) throw new Exception(message); }

    static IEnumerator Request(string id, out CharacterConflateFablic fablic)
    {
        var status = new CharacterStatus { BaseCardId = id };
        fablic = new CharacterConflateFablic();
        fablic.ParentBase = new CharacterConflateBase { LastFablic = fablic, Status = status };
        deck.PageBases.Add(fablic.ParentBase);
        return OniDeckCards.Load(deck.characters_, status, fablic, f => OniDeckCards.Complete(x => fronts++, f),
            new CharacterTableAccessor(), new GameObject(), Draw);
    }

    static void Draw(CharacterStatus status, GameObject prefab, int width, int height,
        RenderingSnapshot snapshot, RenderingSnapshot.Callback callback)
    {
        Check(width == 128 && height == 256, "native snapshot size");
        backs++;
        render = snapshot;
        render.Worker.Camera.targetTexture = new RenderTexture();
        submit = texture => { snapshot.Snapshot = texture; callback(texture); };
    }

    static bool LoadAndDrop(string id)
    {
        uint loads = loader.Loads;
        CharacterConflateFablic fablic;
        IEnumerator request = Request(id, out fablic);
        if (loader.Loads != loads) loader.Deliver(new Texture2D());
        Check(!request.MoveNext(), "front job consumes one terminal result");
        OniDeckCards.Drop(fablic);
        deck.PageBases.Remove(fablic.ParentBase);
        return loader.Loads == loads;
    }

    public static void Main()
    {
        deck = new DeckCards();
        OniDeckCards.Open(deck);
        CharacterConflateFablic fablic;
        IEnumerator job = Request("viewed", out fablic);
        Check(job.MoveNext() && fronts == 0 && backs == 0, "waiting for front only");
        var front = new Texture2D();
        loader.Deliver(front);
        Check(!job.MoveNext() && fronts == 1 && backs == 0, "front finishes without rendering the back");
        OniDeckCards.Tick(deck, false);
        Check(fablic.fowardSprite_.renderer.material.mainTexture == front && backs == 0, "front view is ready");
        fablic.transform.localEulerAngles = new Vector3 { y = 180 };
        OniDeckCards.Tick(deck, true);
        OniDeckCards.Tick(deck, true);
        Check(backs == 1, "only one outstanding snapshot");
        var staleWorker = render.Worker;
        var staleTexture = staleWorker.Camera.targetTexture;
        var staleSubmit = submit;
        fablic.transform.localEulerAngles = new Vector3();
        OniDeckCards.Tick(deck, false);
        Check(staleTexture.Released && staleTexture.Destroyed && staleWorker.Worker.Stopped &&
            staleWorker.Camera.targetTexture == null && !staleWorker.Camera.enabled, "detach before releasing the old worker");
        fablic.transform.localEulerAngles = new Vector3 { y = 180 };
        OniDeckCards.Tick(deck, true);
        staleSubmit(staleTexture);
        Check(backs == 2 && fablic.backSprite_.renderer.material.mainTexture == null, "stale worker cannot write a newer back");
        var liveTexture = render.Worker.Camera.targetTexture;
        submit(liveTexture);
        Check(fablic.backSprite_.renderer.material.mainTexture == liveTexture, "show only the requested snapshot");
        OniDeckCards.DropPageCard(new GameObject { Basis = fablic.ParentBase });
        Check(liveTexture.Released && fablic.backSprite_.renderer.material.mainTexture == null, "page removal owns back cleanup");

        job = Request("cancelled", out fablic);
        var late = loader.Deliver;
        OniDeckCards.DropPageCard(new GameObject { Basis = fablic.ParentBase });
        late(new Texture2D());
        Check(loader.Cancels == 1 && !job.MoveNext() && fronts == 1 &&
            fablic.fowardSprite_.renderer.material.mainTexture == null, "late front cannot write or dispatch");
        Check(!LoadAndDrop("cancelled"), "late front cannot populate the LRU");
        OniDeckCards.Close(deck);
        Check(!front.Destroyed, "borrowed front is never destroyed");
        deck.PageBases.Clear();
        OniDeckCards.Open(deck);
        long limit = 4 * 1024 * 1024;
        long reservation = OniDeckCards.Reservation(128, 256, 1, TextureFormat.DXT5, 0);
        int capacity = (int)(limit / reservation);
        Check(reservation >= 128 * 256 * 8 && capacity > 2, "charge CPU and GPU");
        for (int i = 0; i < capacity; i++) Check(!LoadAndDrop(i.ToString()), "cold card");
        Check(LoadAndDrop("0") && !LoadAndDrop("overflow") && LoadAndDrop("0") && !LoadAndDrop("1"), "hard budget and LRU order");
        Loader.Revision = "?r=26";
        Check(!LoadAndDrop("0"), "version changes bypass the old key");
        Profiler.Reserved = 384 * 1024 * 1024;
        OniDeckCards.Tick(deck, false);
        Profiler.Reserved = 0;
        Check(!LoadAndDrop("0"), "pressure evicts retained textures");
        OniDeckCards.DestroyView(deck);
        OniDeckCards.Open(deck);
        Check(!LoadAndDrop("0"), "exit evicts retained textures");
        Check(OniDeckCards.Reservation(Int32.MaxValue, Int32.MaxValue, 10, TextureFormat.ARGB32, 0) == 0,
            "overflow input rejected before multiplication");
        Check(OniDeckCards.Reservation(128, 256, 10, (TextureFormat)255, 0) == 0, "unknown format rejected");
        Console.WriteLine("deck-card lifecycle and LRU passed");
    }
}
