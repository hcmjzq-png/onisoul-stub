// Unity 3.5 API / shipped Mono compatible. All policy numbers are local-server
// compatibility choices, not claims about the original game's rules.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Reflection;
using UnityEngine;

public static class OniPerfTier3
{
    public const float FrameSeconds = .0035f;
    public const long CacheBytes = 64L * 1024 * 1024;
    public const int CacheItems = 16;
    public const float MissingSeconds = 60f;
    const BindingFlags Hidden = BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public;

    // No enumeration, delegates, reflection or allocation on an idle/steady frame.
    public static void Consume(Queue queue, bool running, int limit)
    {
        if (!running || queue.Count == 0) return;
        int count = Math.Min(queue.Count, Math.Max(1, limit));
        float start = Time.realtimeSinceStartup;
        for (int n = 0; n < count && queue.Count != 0; n++) {
            ((CallbackQueue.Callback)queue.Dequeue())();
            if (Time.realtimeSinceStartup - start >= FrameSeconds) break;
        }
    }

    public sealed class Negative
    {
        sealed class Entry { public string Url; public float Until; }
        readonly Dictionary<string, Entry> entries = new Dictionary<string, Entry>();
        readonly Queue<Entry> order = new Queue<Entry>();
        public int Count { get { return entries.Count; } }
        public bool Contains(string url, float now) {
            Entry entry;
            if (!entries.TryGetValue(url, out entry)) return false;
            if (now < entry.Until) return true;
            entries.Remove(url); return false;
        }
        public void Add(string url, float now) {
            // Queue records are bounded too, including repeated expired keys.
            Entry entry;
            if (entries.TryGetValue(url, out entry) && now < entry.Until) return;
            while (order.Count >= 128) {
                Entry old = order.Dequeue(), current;
                if (entries.TryGetValue(old.Url, out current) && System.Object.ReferenceEquals(old, current)) entries.Remove(old.Url);
            }
            entry = new Entry(); entry.Url = url; entry.Until = now + MissingSeconds;
            entries[url] = entry; order.Enqueue(entry);
        }
    }
    static readonly Negative missing = new Negative();
    public static bool Is404(string error, Dictionary<string, string> headers) {
        if (error == null) return false;
        if (headers != null) foreach (KeyValuePair<string,string> pair in headers)
            if (String.Equals(pair.Key, "STATUS", StringComparison.OrdinalIgnoreCase)) {
                string[] status = pair.Value.Split(' ');
                return status.Length > 1 && status[0].StartsWith("HTTP/") && status[1] == "404";
            }
        // Legacy WWW often omits STATUS. Match a complete HTTP error, never an
        // arbitrary URL/message containing the digits 404.
        return String.Equals(error.Trim(), "404 Not Found", StringComparison.OrdinalIgnoreCase) ||
            String.Equals(error.Trim(), "404: Not Found", StringComparison.OrdinalIgnoreCase);
    }

    public sealed class Pool
    {
        public sealed class Entry {
            public string Key; public AssetBundle Bundle;
            public long Bytes; public LinkedListNode<Entry> Node;
        }
        readonly Dictionary<string, Entry> entries = new Dictionary<string, Entry>();
        readonly LinkedList<Entry> lru = new LinkedList<Entry>();
        readonly long maxBytes; readonly int maxItems;
        public long Bytes { get; private set; }
        public int Count { get { return entries.Count; } }
        public Pool(long bytes, int items) { maxBytes = bytes; maxItems = items; }
        // Ownership transfers before returning, with no eviction window between
        // getCache and the caller's subsequent AssetCache.load/Acquire.
        public AssetBundle Take(string key) {
            Entry entry;
            if (!entries.TryGetValue(key, out entry)) return null;
            if (entry.Bundle == null) { Remove(entry, false); return null; }
            Remove(entry, false); return entry.Bundle;
        }
        public void Acquire(AssetBundle bundle) {
            // Only on asset acquisition, bounded to sixteen entries.
            for (LinkedListNode<Entry> node = lru.First; node != null; node = node.Next)
                if (node.Value.Bundle == bundle) { Remove(node.Value, false); return; }
        }
        public bool Put(string key, AssetBundle bundle, long bytes) {
            if (bytes <= 0 || bytes > maxBytes || maxItems <= 0) return false;
            Entry old;
            if (entries.TryGetValue(key, out old)) {
                if (old.Bundle == bundle) return true;
                Remove(old, true);
            }
            while (lru.Count != 0 && (Bytes + bytes > maxBytes || entries.Count >= maxItems)) Remove(lru.First.Value, true);
            Entry entry = new Entry(); entry.Key = key; entry.Bundle = bundle; entry.Bytes = bytes;
            entry.Node = lru.AddLast(entry); entries.Add(key, entry); Bytes += bytes; return true;
        }
        void Remove(Entry entry, bool unload) {
            entries.Remove(entry.Key); lru.Remove(entry.Node); Bytes -= entry.Bytes;
            if (unload && entry.Bundle != null) entry.Bundle.Unload(false);
        }
        public void Clear() { while (lru.Count != 0) Remove(lru.First.Value, true); }
    }
    static readonly Pool retained = new Pool(CacheBytes, CacheItems);
    // Weak registration does not keep active bundles or decoded assets alive.
    sealed class Registration { public WeakReference Bundle; public string Url; public long WireBytes; public bool Bgm; }
    static readonly List<Registration> registrations = new List<Registration>();
    static bool Eligible(string name) {
        if (name.StartsWith("assets/", StringComparison.Ordinal)) name = name.Substring(7);
        else if (name.StartsWith("assets2/", StringComparison.Ordinal)) name = name.Substring(8);
        return name.StartsWith("bgm/", StringComparison.Ordinal) || name.StartsWith("building/", StringComparison.Ordinal) ||
            name.StartsWith("chara/", StringComparison.Ordinal) || name.StartsWith("cch/", StringComparison.Ordinal);
    }
    static string Url(string name) { return Loader.getHashFilePath(Loader.getBaseUrl(name) + name); }
    static void Register(string name, AssetBundle bundle, long bytes) {
        if (!Eligible(name) || bundle == null) return;
        for (int n = registrations.Count - 1; n >= 0; n--)
            if (!registrations[n].Bundle.IsAlive || (AssetBundle)registrations[n].Bundle.Target == null || registrations[n].Bundle.Target == bundle)
                registrations.RemoveAt(n);
        // Bound metadata even for an abnormally large live scene; excess assets
        // simply follow the original unload path.
        if (registrations.Count >= 256) return;
        Registration r = new Registration(); r.Bundle = new WeakReference(bundle); r.Url = Url(name); r.WireBytes = bytes;
        r.Bgm = name.StartsWith("bgm/", StringComparison.Ordinal) || name.StartsWith("assets/bgm/", StringComparison.Ordinal) || name.StartsWith("assets2/bgm/", StringComparison.Ordinal);
        registrations.Add(r);
    }
    public static AssetBundle Reuse(AssetBundle original, string name) {
        if (original != null || !Eligible(name)) return original;
        return retained.Take(Url(name));
    }
    public static void Acquire(AssetBundle bundle) { if (bundle != null) retained.Acquire(bundle); }
    public static long Reservation(long wireBytes, long nativeBytes, bool bgm) {
        // Accounting reservations, not decoded-size claims. Never decode or
        // enumerate assets merely to decide whether a zero-reference bundle fits.
        if (wireBytes <= 0 || wireBytes > CacheBytes / 32 || nativeBytes < 0 || nativeBytes > CacheBytes / 2) return -1;
        long bytes = Math.Max(bgm ? 32L * 1024 * 1024 : 16L * 1024 * 1024, Math.Max(wireBytes * 32, nativeBytes * 2));
        return bytes <= CacheBytes ? bytes : -1;
    }
    public static void Release(AssetCache.Cache cache) {
        AssetBundle bundle = cache.asset_;
        if (bundle == null) { cache.asset_ = null; return; }
        Registration r = null;
        for (int n = registrations.Count - 1; n >= 0; n--)
            if (registrations[n].Bundle.Target == bundle) { r = registrations[n]; break; }
        bool kept = false;
        try {
            if (Profiler.GetTotalReservedMemory() >= 384L * 1024 * 1024) retained.Clear();
            else if (r != null) {
                long cost = Reservation(r.WireBytes, Profiler.GetRuntimeMemorySize(bundle), r.Bgm);
                kept = retained.Put(r.Url, bundle, cost);
            }
        } catch (Exception e) { Debug.LogWarning("Tier3 cache admission: " + e.Message); }
        if (!kept) bundle.Unload(false);
        cache.asset_ = null;
    }
    public static void CollectPressure() {
        if (Profiler.GetTotalReservedMemory() >= 384L * 1024 * 1024 || GC.GetTotalMemory(false) >= 64L * 1024 * 1024) {
            retained.Clear(); GC.Collect();
        }
    }

    sealed class Request {
        public Loader Owner; public object Queue; public string Group, Name, Key;
        public bool Detached, Cached;
        public Dictionary<int, Loader.CallbackWWW> Callbacks;
        public bool Valid { get { return Loader.oniPerfRequestValid(Owner, Queue); } }
    }
    sealed class Transfer {
        public readonly List<Request> Requests = new List<Request>();
        public bool Done, Delivered; public AssetBundle Bundle; public bool Failed; public int Users; public WWW Active;
        public bool Needed { get { foreach (Request r in Requests) if (r.Valid) return true; return false; } }
    }
    static readonly Dictionary<string, Transfer> transfers = new Dictionary<string, Transfer>();
    public static void CancelDownloads(Loader owner) {
        List<string> erase = new List<string>();
        foreach (KeyValuePair<string, Transfer> item in transfers) {
            Transfer t = item.Value;
            for (int n = t.Requests.Count - 1; n >= 0; n--) if (t.Requests[n].Owner == owner) {
                Request request = t.Requests[n]; request.Callbacks.Clear(); request.Detached = true;
                t.Requests.RemoveAt(n); t.Users--;
            }
            // The game has one Loader; avoid a stopped coroutine retaining its
            // WWW/subscribers when Unity does not dispose the iterator.
            bool otherOwner = false;
            foreach (Request request in t.Requests) if (request.Owner != owner && request.Valid) otherOwner = true;
            if (!otherOwner) {
                if (t.Active != null) { t.Active.Dispose(); t.Active = null; }
                if (t.Bundle != null && !t.Delivered) t.Bundle.Unload(false);
                t.Done = true; t.Bundle = null; t.Requests.Clear(); erase.Add(item.Key);
            }
        }
        foreach (string key in erase) transfers.Remove(key);
        ((Hashtable)LoaderTable.GetValue(owner)).Clear();
    }
    // Fixed slots are touched only when a request is registered, never while it
    // waits. The injected Loader bridge reads the two booleans without boxing.
    static readonly Type QueueType = typeof(Loader).GetNestedType("LoadQueue", Hidden);
    static readonly FieldInfo QueueGroup = QueueType.GetField("groupName_", Hidden);
    static readonly FieldInfo QueueName = QueueType.GetField("name_", Hidden);
    static readonly FieldInfo QueueCallbacks = QueueType.GetField("callbackList_", Hidden);
    static readonly FieldInfo QueueCached = QueueType.GetField("isCacheDownLoad_", Hidden);
    static readonly FieldInfo LoaderTable = typeof(Loader).GetField("loadingTable_", Hidden);
    static readonly FieldInfo Token = typeof(WebApiClient).GetField("token_", Hidden);
    static bool Notify(Request r, AssetBundle bundle) {
        if (!r.Valid) return false;
        bool delivered = false;
        // Snapshot IDs, then look up each subscriber again: cancellation during
        // another subscriber's callback is respected, and exceptions are isolated.
        int[] ids = new int[r.Callbacks.Count]; r.Callbacks.Keys.CopyTo(ids, 0);
        foreach (int id in ids) {
            Loader.CallbackWWW callback;
            if (!r.Valid || !r.Callbacks.TryGetValue(id, out callback)) continue;
            if (bundle != null) ServiceLocator<AssetCache>.Instance.load(r.Group, r.Name, bundle);
            delivered = true;
            try { callback(r.Name, bundle); } catch (Exception e) { Debug.LogWarning("Tier3 asset callback: " + e.Message); }
        }
        r.Callbacks.Clear();
        return delivered;
    }
    public static IEnumerator Download(Loader owner, object queue) {
        Request r = new Request(); r.Owner = owner; r.Queue = queue;
        r.Group = (string)QueueGroup.GetValue(queue); r.Name = (string)QueueName.GetValue(queue); r.Key = r.Group + ":" + r.Name;
        r.Callbacks = (Dictionary<int, Loader.CallbackWWW>)QueueCallbacks.GetValue(queue);
        r.Cached = (bool)QueueCached.GetValue(queue);
        Hashtable table = (Hashtable)LoaderTable.GetValue(owner); table[r.Key] = queue; owner.loadCount_++;
        string url = Url(r.Name); Transfer transfer = null;
        try {
            if (missing.Contains(url, Time.realtimeSinceStartup)) { table.Remove(r.Key); Notify(r, null); yield break; }
            bool leader = !transfers.TryGetValue(url, out transfer);
            if (leader) { transfer = new Transfer(); transfers.Add(url, transfer); }
            transfer.Users++; transfer.Requests.Add(r);
            if (leader) {
                IEnumerator fetch = Fetch(r, transfer, url);
                try {
                    while (true) {
                        bool next;
                        try { next = fetch.MoveNext(); }
                        catch (Exception e) { Debug.LogWarning("Tier3 download: " + e.Message); break; }
                        if (!next) break;
                        yield return fetch.Current;
                    }
                } finally {
                    IDisposable dispose = fetch as IDisposable; if (dispose != null) dispose.Dispose();
                    transfer.Failed = transfer.Bundle == null; transfer.Done = true;
                }
            } else while (!transfer.Done && r.Valid) yield return null;
            if (transfer.Done) {
                if (table[r.Key] == queue) table.Remove(r.Key);
                transfer.Delivered |= Notify(r, transfer.Bundle);
            }
        } finally {
            if (table[r.Key] == queue) table.Remove(r.Key);
            owner.loadCount_ = Math.Max(0, owner.loadCount_ - 1);
            if (transfer != null && !r.Detached) {
                transfer.Requests.Remove(r); transfer.Users--;
                if (transfer.Users == 0) {
                    if (transfers.ContainsKey(url) && transfers[url] == transfer) transfers.Remove(url);
                    // No callbacks received a bundle after cancellation.
                    if (transfer.Bundle != null && !transfer.Delivered) transfer.Bundle.Unload(false);
                }
            }
        }
    }

    static IEnumerator Fetch(Request r, Transfer transfer, string url) {
        string primary = url;
        bool fallback = false;
        try {
            Configs config = ServiceLocator<Configs>.Instance;
            for (int attempt = 0; attempt < 5 && transfer.Needed; attempt++) {
                bool cached = r.Cached && !config.IsLocalHostSetting;
                transfer.Active = cached ? WWW.LoadFromCacheOrDownload(url, config.RevisionNo) : new WWW(url);
                WWW www = transfer.Active;
                float start = Time.realtimeSinceStartup;
                while (!www.isDone && www.error == null && transfer.Needed && Time.realtimeSinceStartup - start < config.downloadTimeOut_) yield return null;
                if (!transfer.Needed) break;
                if (www.isDone && www.error == null) {
                    transfer.Bundle = www.assetBundle; Register(r.Name, transfer.Bundle, www.size); break;
                }
                if (Is404(www.error, www.responseHeaders)) {
                    // Preserve the native assets2 -> HP compatibility fallback,
                    // once, before classifying the asset as permanently absent.
                    if (!fallback && r.Name.StartsWith("assets2/", StringComparison.Ordinal)) {
                        string alternate = AssetPathConverter.convertUrlHP(System.IO.Path.GetFileName(r.Name));
                        string alternateUrl = Url(alternate);
                        if (alternateUrl != url) {
                            fallback = true; url = alternateUrl;
                            www.Dispose(); transfer.Active = null;
                            if (!missing.Contains(url, Time.realtimeSinceStartup)) continue;
                        }
                    }
                    missing.Add(url, Time.realtimeSinceStartup); missing.Add(primary, Time.realtimeSinceStartup); break;
                }
                www.Dispose(); transfer.Active = null;
                float retryAt = Time.realtimeSinceStartup + .2f * (attempt + 1);
                while (Time.realtimeSinceStartup < retryAt && transfer.Needed) yield return null;
            }
        } finally { if (transfer.Active != null) { transfer.Active.Dispose(); transfer.Active = null; } }
    }

    public sealed class Reads
    {
        sealed class Flight { public string Key; public float Started; public bool Live = true, Dispatching; public readonly List<WebApiClient.Responder> Callbacks = new List<WebApiClient.Responder>(); }
        readonly List<Flight> flights = new List<Flight>();
        int epoch;
        public int Count { get { return flights.Count; } }
        public static bool Allowed(string api) {
            return api == "deck/getDecks" || api == "deck/getDeckBonus" || api == "deck/getProtectedCharacterIds" ||
                api == "deck/getProtectedEquipIds" || api == "deck/getCharacterStoreInfo";
        }
        public void Cancel() { epoch++; foreach (Flight f in flights) { f.Live = false; f.Callbacks.Clear(); } flights.Clear(); }
        public void Barrier() { flights.Clear(); }
        public WebApiClient.Responder Join(string api, string exactParameters, WebApiClient.Responder callback, float now) {
            if (!Allowed(api) || callback == null) return callback;
            string key = api + "\n" + exactParameters;
            for (int n = flights.Count - 1; n >= 0; n--) {
                Flight prior = flights[n];
                if (now - prior.Started > 2f) { flights.RemoveAt(n); continue; } // old response still owns its callbacks
                if (prior.Key == key && prior.Callbacks.Count < 32) { prior.Callbacks.Add(callback); return null; }
            }
            if (flights.Count >= 32) return callback;
            Flight flight = new Flight(); flight.Key = key; flight.Started = now; flight.Callbacks.Add(callback); flights.Add(flight);
            int generation = epoch;
            return delegate(object result) {
                if (!flight.Live || flight.Dispatching || generation != epoch) return;
                flights.Remove(flight); flight.Dispatching = true;
                WebApiClient.Responder[] callbacks = flight.Callbacks.ToArray(); flight.Callbacks.Clear();
                try { foreach (WebApiClient.Responder cb in callbacks) {
                    if (!flight.Live || generation != epoch) break;
                    try { cb(Clone(result)); } catch (Exception e) { Debug.LogWarning("Tier3 read callback: " + e.Message); }
                } } finally { flight.Live = false; }
            };
        }
        static object Clone(object result) {
            Hashtable hash = result as Hashtable;
            if (hash != null) { Hashtable copy = new Hashtable(); foreach (DictionaryEntry p in hash) copy.Add(p.Key, Clone(p.Value)); return copy; }
            ArrayList list = result as ArrayList;
            if (list != null) { ArrayList copy = new ArrayList(); foreach (object value in list) copy.Add(Clone(value)); return copy; }
            return result;
        }
    }
    static readonly Reads reads = new Reads();
    static WebApiClient readOwner;
    public static WebApiClient.Responder Read(WebApiClient owner, string api, WebApiClient.Responder callback) {
        if (readOwner != owner) { reads.Cancel(); readOwner = owner; }
        // These five native methods have exactly one wire parameter: token.
        // The patcher verifies that shape before inserting this hook.
        return reads.Join(api, (string)Token.GetValue(owner), callback, Time.realtimeSinceStartup);
    }
    public static void CancelReads() { reads.Cancel(); }
    public static void RpcBoundary(string api) { if (!Reads.Allowed(api)) reads.Barrier(); }
}
