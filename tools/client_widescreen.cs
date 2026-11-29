// Item52: compiled against the shipped Unity 3.5 references, then merged by Cecil.
// No asset replacement, object deactivation, IRC interruption or exclusive fullscreen.
using System.Collections.Generic;
using UnityEngine;

public sealed class OniWidescreen52 : MonoBehaviour
{
    const string Preference = "oni.chat.visible.52";
    static OniWidescreen52 instance;
    static bool loaded, visible;
    sealed class CameraState { public Camera camera; public float original; public bool configured, mapAdapted; public float mapMin, mapMax; }
    static readonly List<CameraState> cameras = new List<CameraState>();
    static Camera[] activeCameras;
    static Camera cachedChat;
    static GlobalCamera cachedChatGlobal;
    static Collider[] chatColliders;
    static bool[] colliderEnabled;
    static bool chatHidden;
    static bool cameraWasEnabled;
    static int lastWidth, lastHeight;
    static string lastScene;
    static bool wasHybrid;
    static bool initialized, dirty = true, chatRegistrationDirty, lastVisible;

    public static bool Hybrid() { return Screen.height > 720 && Screen.width > 1280; }
    public static bool Politic() { return (initialized && !dirty ? lastScene : Application.loadedLevelName) == "politic"; }
    // Native getSceneCamera/addFullScreenCamera and global setup are the event
    // sources: no scene-name string polling or discovery arrays on steady frames.
    public static void Dirty() { dirty = true; }
    public static void GlobalsRegistered() { dirty = true; chatRegistrationDirty = true; }
    public static bool ChatVisible()
    {
        if (!loaded) { visible = PlayerPrefs.GetInt(Preference, 0) != 0; loaded = true; }
        return visible;
    }
    public static void Install(Component host)
    {
        if (instance == null) { instance = host.gameObject.AddComponent<OniWidescreen52>(); Dirty(); }
    }
    static CameraState Remember(Camera camera)
    {
        for (int i = cameras.Count - 1; i >= 0; i--) {
            if (cameras[i].camera == null) { cameras.RemoveAt(i); }
            else if (cameras[i].camera == camera) { return cameras[i]; }
        }
        CameraState state = new CameraState(); state.camera = camera;
        state.original = camera.orthographicSize; cameras.Add(state); return state;
    }
    // Replaces only FullScreenChanger's camera setter calls; captures 360.05
    // before the native getSceneCamera() would normalize it to 360.
    public static void SetCamera(Camera camera, float requested)
    {
        if (camera == null) { return; }
        Dirty();
        CameraState state = Remember(camera);
        if (Hybrid() && Politic()) {
            PoliticMapCamera map = camera.GetComponent<PoliticMapCamera>();
            if (map != null) { Map(map); return; } // Preserve the pre-change zoom ratio as well as its range.
        }
        camera.orthographicSize = !Hybrid() ? requested : Politic() ? Screen.height / 2f : state.original;
    }
    public static float Ortho(float original) { return Hybrid() ? Politic() ? Screen.height / 2f : 360f : original; }
    public static bool ExitForBrowser(FullScreenChanger changer) { return !Hybrid() && changer.isFullScreen; }
    public static bool SkipFullscreen(FullScreenChanger.CallBack callback)
    {
        if (Screen.width <= 1280 && Screen.height <= 720) { return false; }
        // Finish the caller's wait/UI callback, without changing resolution or
        // FullScreenChanger.fullscreen_. The 720P native path is untouched.
        if (callback != null) { callback(); }
        return true;
    }
    public static bool SuppressMask(Option option)
    {
        if (!Hybrid()) { return false; }
        if (option.fullScreenMask_ != null) { option.fullScreenMask_.active = false; }
        return true;
    }
    // Called before the original execute(), whose final checkRange() clamps
    // dragging against swipeSize_, aspect and the NEW zoom value in that frame.
    public static void Map(PoliticMapCamera map)
    {
        // Qt temporarily shrinks the plugin to 1px behind an HTML iframe.
        if (Screen.width < 1280 || Screen.height < 720) { return; }
        if (map == null || map.camera == null) { return; }
        CameraState state = Remember(map.camera);
        if (!Hybrid() || !Politic()) {
            if (state.mapAdapted) {
                float ratio = map.camera.orthographicSize / map.orthoMin_;
                map.orthoMin_ = state.mapMin; map.orthoMax_ = state.mapMax;
                map.camera.orthographicSize = Mathf.Clamp(ratio * state.mapMin, state.mapMin, state.mapMax);
                state.mapAdapted = false;
            }
            return;
        }
        if (!state.mapAdapted) {
            // Start may already have selected the zoomed-out camera (450),
            // while its design orthoMin_ is still 300. Never save that zoom
            // as the design minimum; native Start derives max as min * 1.5.
            state.mapMin = Mathf.Min(state.original, map.orthoMin_);
            state.mapMax = state.mapMin * 1.5f; state.mapAdapted = true;
        }
        float min = Screen.height / 2f;
        if (map.orthoMin_ != min || map.orthoMax_ != min * 1.5f) {
            float ratio = map.orthoMin_ > 0f ? map.camera.orthographicSize / map.orthoMin_ : 1f;
            map.orthoMin_ = min; map.orthoMax_ = min * 1.5f;
            map.camera.orthographicSize = Mathf.Clamp(ratio * min, min, map.orthoMax_);
        }
    }
    public static int Width() { return Hybrid() && !Politic() ? 1280 : Screen.width; }
    public static int Height() { return Hybrid() && !Politic() ? 720 : Screen.height; }
    public static Matrix4x4 BeginGUI()
    {
        Matrix4x4 old = GUI.matrix;
        if (Hybrid() && !Politic()) {
            float scale = Screen.height / 720f;
            GUI.matrix = old * Matrix4x4.TRS(new Vector3((Screen.width - 1280f * scale) / 2f, 0f, 0f),
                Quaternion.identity, new Vector3(scale, scale, 1f));
        }
        return old;
    }
    public static void EndGUI(Matrix4x4 old) { GUI.matrix = old; }
    // FullScreenChanger.waitFullScreen scales these two modal masks natively.
    // Borderless mode does not enter that coroutine, so retain the same coverage.
    public static void Mask(Component mask)
    {
        if (mask == null || Screen.width < 1280 || Screen.height < 720 || !Hybrid() && !wasHybrid) { return; }
        float scale = Hybrid() && Politic() ? Screen.height / 720f : 1f;
        Vector3 old = mask.transform.localScale;
        mask.transform.localScale = new Vector3(scale, scale, old.z);
    }
    // FriendSearch caches its Rect in Start(), unlike the other five inputs.
    public static Rect FriendRect(Rect rect) { rect.x = Width() / 2f - rect.width / 2f; rect.y = Height() / 2f - rect.height / 2f; return rect; }

    static void CacheChat(Camera camera)
    {
        bool same = cachedChat == camera;
        Collider[] old = chatColliders; bool[] saved = colliderEnabled;
        if (!same) { chatHidden = false; }
        cachedChat = camera;
        cachedChatGlobal = camera != null ? camera.GetComponent<GlobalCamera>() : null;
        chatColliders = camera != null ? camera.GetComponentsInChildren<Collider>(true) : null;
        colliderEnabled = chatColliders != null ? new bool[chatColliders.Length] : null;
        if (chatColliders == null) { return; }
        for (int i = 0; i < chatColliders.Length; i++) {
            colliderEnabled[i] = chatColliders[i].enabled;
            if (same && chatHidden && old != null) {
                for (int j = 0; j < old.Length; j++) {
                    if (old[j] == chatColliders[i]) { colliderEnabled[i] = saved[j]; break; }
                }
            }
        }
    }
    static void ChatCamera(bool show)
    {
        if (cachedChat == null) { return; }
        if (show) {
            if (!chatHidden) { return; }
            cachedChat.enabled = cameraWasEnabled;
            for (int i = 0; i < chatColliders.Length; i++) {
                if (chatColliders[i] != null) { chatColliders[i].enabled = colliderEnabled[i]; }
            }
            // setup() may already have registered this same camera this frame.
            if (!chatRegistrationDirty && cachedChatGlobal != null) { cachedChatGlobal.registUIManagerCamera(); }
            chatHidden = false;
        } else {
            bool first = !chatHidden;
            if (first) {
                cameraWasEnabled = cachedChat.enabled;
                for (int i = 0; i < chatColliders.Length; i++) {
                    if (chatColliders[i] != null) { colliderEnabled[i] = chatColliders[i].enabled; }
                }
            }
            cachedChat.enabled = false;
            for (int i = 0; i < chatColliders.Length; i++) {
                if (chatColliders[i] != null) { chatColliders[i].enabled = false; }
            }
            if ((first || chatRegistrationDirty) && cachedChatGlobal != null) { cachedChatGlobal.unregistUIManagerCamera(); }
            chatHidden = true;
        }
    }
    static void RefreshCameras(bool policyChanged)
    {
        Camera chat = null;
        activeCameras = (Camera[])Object.FindObjectsOfType(typeof(Camera));
        for (int i = 0; i < activeCameras.Length; i++) {
            Camera camera = activeCameras[i];
            if (camera == null) { continue; }
            if (camera.name == "ChatCamera") { chat = camera; }
            CameraState state = Remember(camera);
            if (!camera.isOrthoGraphic) { continue; } // EffCamera remains perspective.
            PoliticMapCamera map = camera.GetComponent<PoliticMapCamera>();
            if (map != null) { Map(map); continue; }
            float target = Hybrid() && Politic() ? Screen.height / 2f : state.original;
            if ((Hybrid() || wasHybrid) && (policyChanged || !state.configured) && camera.orthographicSize != target) {
                camera.orthographicSize = target;
            }
            state.configured = true;
        }
        if (Hybrid() || wasHybrid) {
            Object[] placements = Object.FindObjectsOfType(typeof(EZScreenPlacement));
            for (int i = 0; i < placements.Length; i++) {
                EZScreenPlacement placement = (EZScreenPlacement)placements[i];
                if (placement != null && placement.RenderCamera != null) { placement.SetCamera(placement.RenderCamera); }
            }
            Object[] colors = Object.FindObjectsOfType(typeof(WindowMaskColor));
            for (int i = 0; i < colors.Length; i++) { Mask((Component)colors[i]); }
            Object[] panels = Object.FindObjectsOfType(typeof(WindowMaskPanel));
            for (int i = 0; i < panels.Length; i++) { Mask((Component)panels[i]); }
        }
        CacheChat(chat);
    }
    public void LateUpdate()
    {
        if (Input.GetKeyDown(KeyCode.F9) && (Input.GetKey(KeyCode.LeftShift) || Input.GetKey(KeyCode.RightShift)))
        { visible = !ChatVisible(); PlayerPrefs.SetInt(Preference, visible ? 1 : 0); PlayerPrefs.Save(); }
        if (Screen.width < 1280 || Screen.height < 720) { return; }
        bool show = ChatVisible();
        bool sizeChanged = !initialized || lastWidth != Screen.width || lastHeight != Screen.height;
        bool refresh = dirty || sizeChanged;
        if (!refresh && lastVisible == show) { return; }
        if (refresh) {
            string scene = Application.loadedLevelName;
            bool policyChanged = sizeChanged || lastScene != scene;
            lastWidth = Screen.width; lastHeight = Screen.height; lastScene = scene;
            dirty = false; initialized = true;
            RefreshCameras(policyChanged);
        }
        ChatCamera(show);
        chatRegistrationDirty = false; lastVisible = show;
        wasHybrid = Hybrid();
    }
}
