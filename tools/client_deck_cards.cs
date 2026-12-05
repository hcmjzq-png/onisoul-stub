using System;
using System.Collections;
using System.Collections.Generic;
using UnityEngine;
using Object = UnityEngine.Object;

public static class OniDeckCards
{
    public delegate void StatusTexture(CharacterStatus status, GameObject prefab, int width,
        int height, RenderingSnapshot snapshot, RenderingSnapshot.Callback callback);

    const long CacheLimit = 4 * 1024 * 1024;
    const long PressureLimit = 384 * 1024 * 1024;
    static readonly List<Front> fronts = new List<Front>();
    static readonly Dictionary<CharacterConflateFablic, Card> cards = new Dictionary<CharacterConflateFablic, Card>();
    static DeckCards view;
    static bool open, wasReversed;
    static long cacheBytes;
    static Card pendingBack;

    sealed class Front
    {
        public string Url, Image;
        public Texture2D Texture;
        public long Bytes;
    }

    sealed class Card
    {
        public DeckConflateCards Owner;
        public CharacterConflateFablic Fablic;
        public CharacterStatus Status;
        public GameObject StatusPrefab;
        public StatusTexture Draw;
        public FrontJob Job;
        public RenderingSnapshot Back;
        public bool BackDiscard;
        public Material BackMaterial;
        public Texture Placeholder;

        public void ShowBack(RenderingSnapshot snapshot, Texture texture)
        {
            if (pendingBack != this || Back != snapshot) return;
            pendingBack = null;
            BackDiscard = !WantsBack(view, this) || texture == null;
            if (BackDiscard) return;
            Material material = Fablic.backSprite_.renderer.material;
            Placeholder = material.mainTexture;
            material.mainTexture = texture;
            BackMaterial = material;
        }

        public void ReleaseBack()
        {
            if (Back == null) return;
            if (pendingBack == this) pendingBack = null;
            var texture = Back.Snapshot as RenderTexture;
            GameObject worker = Back.Worker;
            Back = null;
            BackDiscard = false;
            if (worker != null)
            {
                var script = worker.GetComponent<RenderingSnapshotWorker>();
                if (script != null)
                {
                    script.enabled = false;
                    script.StopAllCoroutines();
                }
                var camera = worker.GetComponent<Camera>();
                if (camera != null)
                {
                    camera.enabled = false;
                    if (texture == null) texture = camera.targetTexture;
                    camera.targetTexture = null;
                }
                Object.Destroy(worker);
            }
            if (BackMaterial != null && BackMaterial.mainTexture == texture)
                BackMaterial.mainTexture = Placeholder;
            BackMaterial = null;
            Placeholder = null;
            if (texture != null)
            {
                texture.Release();
                Object.Destroy(texture);
            }
        }
    }

    sealed class FrontJob : IEnumerator
    {
        public Card Card;
        public string Url, Image;
        public DeckConflateCards.Callback Callback;
        public AsyncAssetLoader Loader;
        public uint Handle;
        public bool Waiting;

        public void Loaded(Texture2D texture)
        {
            if (!Waiting) return;
            Waiting = false;
            Loader = null;
            if (Card.Fablic == null || texture == null) return;
            SetFront(Card.Fablic, texture);
            Remember(Url, Image, texture);
        }

        public void Cancel()
        {
            Card = null;
            if (!Waiting) return;
            Waiting = false;
            if (Loader != null) Loader.cancel<Texture2D>(Handle);
            Loader = null;
        }

        public object Current { get { return null; } }
        public void Reset() { throw new NotSupportedException(); }
        public bool MoveNext()
        {
            if (Waiting) return true;
            var callback = Callback;
            Callback = null;
            CharacterConflateFablic fablic = Card == null ? null : Card.Fablic;
            if (Card != null) Card.Job = null;
            Card = null;
            if (callback != null) callback(fablic);
            return false;
        }
    }

    public static void Open(DeckCards deck)
    {
        if (!ReferenceEquals(view, deck)) Clear();
        view = deck;
        open = true;
    }

    public static bool Handles(DeckConflateCards owner)
    {
        return view != null && (owner == view.characters_ || owner == view.storage_);
    }

    public static IEnumerator Load(DeckConflateCards owner, CardStatus status, CharacterConflateFablic fablic,
        DeckConflateCards.Callback callback, CharacterTableAccessor table, GameObject statusPrefab, StatusTexture draw)
    {
        var job = new FrontJob { Callback = callback };
        if (!open || fablic == null) return job;
        var character = (CharacterStatus)status;
        string bundle = table.getAssetName(character.BaseCardId, character.Grade);
        string image = table.getImageName(character.BaseCardId, character.Grade, "_1_02");
        if (bundle.Length == 0 || image.Length == 0)
        {
            bundle = AssetPathConverter.convertUnity3dUrl("chara1_00001_01");
            image = "chara1_00001_01_1_02";
        }
        Drop(fablic);
        var card = new Card { Owner = owner, Fablic = fablic, Status = character,
            StatusPrefab = statusPrefab, Draw = draw, Job = job };
        cards.Add(fablic, card);
        job.Card = card;
        job.Url = Loader.getHashFilePath(Loader.getBaseUrl(bundle) + bundle);
        job.Image = image;
        var cached = Take(job.Url, image);
        if (cached != null) SetFront(fablic, cached);
        else
        {
            job.Loader = ServiceLocator<AsyncAssetLoader>.Instance;
            job.Waiting = true;
            job.Handle = RequestFront(job.Loader, bundle, image, job);
        }
        return job;
    }

    static uint RequestFront(AsyncAssetLoader loader, string bundle, string image, FrontJob job)
    {
#if DECK_TEST
        return loader.load(bundle, image, string.Empty, job.Loaded);
#else
        // The compiler cannot consume the original nested generic callback metadata.
        // The patcher installs the load and delegate operands from the native iterator.
        throw new InvalidOperationException("Native deck texture loader was not linked");
#endif
    }

    static void SetFront(CharacterConflateFablic fablic, Texture2D texture)
    {
        fablic.fowardSprite_.renderer.material.mainTexture = texture;
        fablic.IsRendererTex_Foward = null;
    }

    static bool UnderPressure()
    {
        return Profiler.GetTotalReservedMemory() >= PressureLimit || GC.GetTotalMemory(false) >= 64 * 1024 * 1024;
    }

    // Charge both CPU and GPU at 32 bpp, including every mip and padded rows.
    // Admission also reserves twice Unity's reported native size plus object overhead.
    public static long Reservation(int width, int height, int mips, TextureFormat format, long nativeBytes)
    {
        if (width <= 0 || height <= 0 || width > 512 || height > 512 || mips <= 0 || mips > 10 ||
            nativeBytes < 0 || nativeBytes > CacheLimit / 2) return 0;
        switch (format)
        {
            case TextureFormat.ARGB32:
            case TextureFormat.RGBA32:
            case TextureFormat.RGB24:
            case TextureFormat.DXT1:
            case TextureFormat.DXT5:
            case TextureFormat.RGB565:
            case TextureFormat.ARGB4444:
            case TextureFormat.Alpha8:
                break;
            default: return 0;
        }
        long pixels = 0;
        for (int i = 0; i < mips; i++)
        {
            pixels += ((width + 63) / 64) * ((height + 31) / 32) * 64L * 32;
            width = Math.Max(1, width / 2);
            height = Math.Max(1, height / 2);
        }
        long bytes = Math.Max(pixels * 8, nativeBytes * 2) + 4096;
        return bytes <= CacheLimit ? bytes : 0;
    }

    static void ClearFronts()
    {
        fronts.Clear();
        cacheBytes = 0;
    }

    static Texture2D Take(string url, string image)
    {
        if (UnderPressure()) ClearFronts();
        for (int i = fronts.Count - 1; i >= 0; i--)
        {
            Front front = fronts[i];
            if (front.Url != url || front.Image != image) continue;
            fronts.RemoveAt(i);
            if (front.Texture != null)
            {
                fronts.Add(front);
                return front.Texture;
            }
            cacheBytes -= front.Bytes;
            break;
        }
        return null;
    }

    static void Remember(string url, string image, Texture2D texture)
    {
        if (Take(url, image) != null || UnderPressure()) return;
        long bytes = Reservation(texture.width, texture.height, texture.mipmapCount, texture.format,
            Profiler.GetRuntimeMemorySize(texture));
        if (bytes == 0) return;
        while (cacheBytes + bytes > CacheLimit)
        {
            cacheBytes -= fronts[0].Bytes;
            fronts.RemoveAt(0);
        }
        fronts.Add(new Front { Url = url, Image = image, Texture = texture, Bytes = bytes });
        cacheBytes += bytes;
    }

    public static void Complete(DeckConflateCards.Callback callback, CharacterConflateFablic fablic)
    {
        if (fablic != null && callback != null) callback(fablic);
    }

    public static void Drop(CharacterConflateFablic fablic)
    {
        Card card;
        if (ReferenceEquals(fablic, null) || !cards.TryGetValue(fablic, out card)) return;
        cards.Remove(fablic);
        if (card.Job != null) card.Job.Cancel();
        card.ReleaseBack();
    }

    public static void DropPageCard(GameObject root)
    {
        if (cards.Count != 0)
        {
            var basis = root.GetComponent<CharacterConflateBase>();
            if (basis != null) Drop(basis.LastFablic);
        }
        Object.Destroy(root);
    }

    public static void StopFronts(DeckConflateCards owner)
    {
        foreach (Card card in cards.Values)
            if (card.Owner == owner && card.Job != null) card.Job.Cancel();
    }

    static bool WantsBack(DeckCards deck, Card card)
    {
        CharacterConflateFablic fablic = card.Fablic;
        if (deck == null || fablic == null || fablic.ParentBase == null) return false;
        float angle = fablic.transform.localEulerAngles.y;
        if (angle <= 90f || angle >= 270f) return false;
        return deck.PageBases.Contains(fablic.ParentBase) && fablic.ParentBase.LastFablic == fablic ||
            fablic.IsPost && fablic.backSprite_.renderer.isVisible;
    }

    public static void Tick(DeckCards deck, bool reversed)
    {
        if (!open || !ReferenceEquals(view, deck)) return;
        if (fronts.Count > 0 && UnderPressure()) ClearFronts();
        if (!reversed && !wasReversed) return;
        wasReversed = reversed;
        Card next = null;
        foreach (Card card in cards.Values)
        {
            if (card.BackDiscard) card.ReleaseBack();
            if (!reversed || !WantsBack(deck, card)) card.ReleaseBack();
            else if (next == null && card.Back == null && card.Job == null) next = card;
        }
        if (pendingBack != null || next == null) return;
        pendingBack = next;
        var snapshot = new RenderingSnapshot();
        next.Back = snapshot;
        var status = next.Fablic.ParentBase.Status as CharacterStatus ?? next.Status;
        next.Draw(status, next.StatusPrefab, 128, 256, snapshot,
            delegate(Texture texture) { next.ShowBack(snapshot, texture); });
    }

    static void Clear()
    {
        open = false;
        wasReversed = false;
        foreach (Card card in cards.Values)
        {
            if (card.Job != null) card.Job.Cancel();
            card.ReleaseBack();
        }
        cards.Clear();
        ClearFronts();
    }

    public static void Close(DeckCards deck)
    {
        if (ReferenceEquals(view, deck)) Clear();
    }

    public static void DestroyView(DeckCards deck)
    {
        if (!ReferenceEquals(view, deck)) return;
        Clear();
        view = null;
    }
}
