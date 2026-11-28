using System;
using System.Collections;
using System.Collections.Generic;
using UnityEngine;

public static class OniPlaytestWave1
{
    private const string Lesson = "product060_023_01_01_1_1";
    private const string Errantry = "mission_000024";
    private static CropBatch active;
    private static Texture2D travelMarker;

    public static int DisplayStep(int step, int limit, Hashtable area)
    {
        return step == 0 && limit > 0 && area["complete"] is double && (double)area["complete"] == 1.0
            ? limit : step;
    }

    // Tier 3 completes a missing asset request with null. The native sprite
    // never calls its ready callback in that case, so its slot remains empty.
    public static bool RetryTravelIcon(AsyncLoadSprite sprite, Texture2D texture, AsyncLoadSprite.Callback ready)
    {
        if (texture != null || sprite == null) return false;
        string url = sprite.fileName_;
        if (url != AssetPathConverter.convertUnity3dUrl("mission_000039") &&
            url != AssetPathConverter.convertUnity3dUrl("mission_000040")) return false;
        sprite.load(AssetPathConverter.convertUnity3dUrl(Errantry), Errantry, ready);
        return true;
    }

    public static Texture2D TravelTexture(AsyncLoadSprite sprite, Texture2D texture)
    {
        if (texture != null || sprite == null || sprite.fileName_ != AssetPathConverter.convertUnity3dUrl(Errantry))
            return texture;
        if (travelMarker == null)
        {
            travelMarker = new Texture2D(32, 32, TextureFormat.RGBA32, false);
            travelMarker.name = "OniWave1TravelMarker";
            Color32[] pixels = new Color32[32 * 32];
            for (int y = 0; y < 32; y++)
                for (int x = 0; x < 32; x++)
                {
                    bool arrow = (x >= 7 && x <= 16 && y >= 13 && y <= 18)
                        || (x >= 16 && x <= 25 && Math.Abs(15 - y) <= 25 - x);
                    pixels[y * 32 + x] = arrow ? new Color32(255, 224, 142, 255) : new Color32(46, 38, 31, 255);
                }
            travelMarker.SetPixels32(pixels);
            travelMarker.Apply();
        }
        return travelMarker;
    }

    private static ArrayList Candidates(ArrayList listed, string recipe, Dictionary<string, bool> enabled)
    {
        var qualified = new ArrayList();
        if (String.IsNullOrEmpty(recipe) || recipe.Split('_').Length < 4 || recipe == Lesson) return qualified;
        var ids = new Dictionary<string, bool>();
        foreach (PoliticBuilding building in listed)
        {
            int instance;
            if (building == null || !building.IsManualProduce || building.IsFriendBuilding ||
                !building.IsWaitProduce || building.IsFreezing || building.IsEvent ||
                building.isHoldingWaitingIcon() ||
                building.buildingParameter.durabilityCount_ <= 0 ||
                !Int32.TryParse(building.BuildingId, out instance) || instance <= 0 ||
                ids.ContainsKey(building.BuildingId)) continue;
            bool available;
            if (enabled != null && (!enabled.TryGetValue(building.BuildingTypeId, out available) || !available))
                continue;
            string localRecipe = building.calcProductCode(recipe);
            if (!building.Map.BuildingTable.getProducts(building.BuildingTypeId).Contains(localRecipe) ||
                building.Map.ProductTable.getCost(localRecipe) == null) continue;
            ids.Add(building.BuildingId, true);
            qualified.Add(building);
        }
        return qualified;
    }

    public static PoliticBuildingList.ProduceBuildingsResult CountCrop(PoliticBuildingList list,
        string recipe, ArrayList buildings, Dictionary<string, int> resources)
    {
        return list.calcSelectProduceCount(recipe, Candidates(buildings, recipe, null), resources);
    }

    public static Hashtable CropCosts(PoliticBuilding building, string recipe)
    {
        return new Hashtable(building.getProductCosts(recipe));
    }

    public static void ShowCrop(PoliticButton button, bool visible)
    {
        // The native setter couples this visibility to unlockProduce from mission 477.
        UIButton control = button.selectProduce_;
        if (control != null) control.gameObject.SetActiveRecursively(visible);
    }

    public static void CropLabel(PoliticButton button, string label)
    {
        button.selectProduceText = label;
        UIButton control = button.selectProduce_;
        if (control == null || !button.selectProduceStatus) return;
        bool enabled = label != "x0";
        if (control.controlIsEnabled != enabled) control.controlIsEnabled = enabled;
    }

    private sealed class CropBatch
    {
        public readonly PoliticFSMProduct Owner;
        public readonly PoliticMap Map;
        public readonly Politic Town;
        public readonly string Recipe;
        public readonly ArrayList Listed;
        public readonly ArrayList Waiting = new ArrayList();
        public readonly Dictionary<string, bool> Enabled = new Dictionary<string, bool>();
        public readonly ArrayList Ids = new ArrayList();
        public readonly ArrayList Recipes = new ArrayList();
        public int Lookups;
        public float Deadline;
        public bool Queued, Sent, Done, Refreshing, RefreshAgain;

        public CropBatch(PoliticFSMProduct owner, PoliticMap map, string recipe, ArrayList listed)
        {
            Owner = owner;
            Map = map;
            Town = Politic.Instance;
            Recipe = recipe;
            Listed = (ArrayList)listed.Clone();
            Deadline = Time.realtimeSinceStartup + 8f;
        }
    }

    // Return true only when the FSM should leave the native phase.
    public static bool CropPhase(PoliticFSMProduct owner, int signal, PoliticMap map, PoliticButton button,
        ArrayList listed, string recipe)
    {
        CropBatch batch = active;
        if (signal == -3)
        {
            batch = new CropBatch(owner, map, recipe, listed);
            active = batch;
            button.selectProduceStatus = false;
            button.changeReturnButtonControlState(false);
            QueueLookups(batch);
            return false;
        }
        if (batch == null || batch.Owner != owner) return signal == -2;
        if (signal == -1)
        {
            active = null;
            button.changeReturnButtonControlState(true);
            ReleaseWaiting(batch, null);
            return false;
        }
        if (signal != -2) return false;
        if (!batch.Done && Time.realtimeSinceStartup >= batch.Deadline)
            Reject(batch, batch.Sent, "continuous crop request timed out");
        if (!batch.Done && !batch.Queued && batch.Lookups == 0) Submit(batch);
        return batch.Done;
    }

    private static void QueueLookups(CropBatch batch)
    {
        var representatives = new Dictionary<string, PoliticBuilding>();
        foreach (PoliticBuilding building in Candidates(batch.Listed, batch.Recipe, null))
            if (!representatives.ContainsKey(building.BuildingTypeId))
                representatives.Add(building.BuildingTypeId, building);
        batch.Lookups = representatives.Count;
        foreach (PoliticBuilding building in representatives.Values)
        {
            string type = building.BuildingTypeId;
            string instance = building.BuildingId;
            string recipe = building.calcProductCode(batch.Recipe);
            ServiceLocator<RpcQueue>.Instance.reliable(delegate(object sender) {
                if (active != batch || batch.Done) return;
                ((WebApiClient)sender).getProductsByBuilding(instance, delegate(object result) {
                    if (active != batch || batch.Done) return;
                    Hashtable body = result as Hashtable;
                    Hashtable products = body == null ? null : body["products"] as Hashtable;
                    if (products == null) { Reject(batch, false, "cannot read crop recipes"); return; }
                    batch.Enabled[type] = products.ContainsKey(recipe);
                    batch.Lookups--;
                });
            });
        }
    }

    private static void Submit(CropBatch batch)
    {
        UserStatus user = Singleton<UserStatus>.Instance;
        var eligible = Candidates(batch.Listed, batch.Recipe, batch.Enabled);
        var selected = batch.Map.BuildingList.calcSelectProduceCount(batch.Recipe, eligible, user.getResource());
        foreach (PoliticBuilding building in selected.decideList_)
        {
            if (!building.beginWaitingIcon()) continue;
            batch.Waiting.Add(building);
            batch.Ids.Add(Int32.Parse(building.BuildingId));
            batch.Recipes.Add(building.calcProductCode(batch.Recipe));
        }
        if (batch.Ids.Count == 0) { Reject(batch, false, "no eligible affordable crops"); return; }
        batch.Queued = true;
        batch.Deadline = Time.realtimeSinceStartup + 15f;
        ServiceLocator<RpcQueue>.Instance.reliable(delegate(object sender) {
            if (active != batch || batch.Done) return;
            batch.Sent = true;
            ((WebApiClient)sender).submitBulkProduceTasks(batch.Ids, batch.Recipes, delegate(object result) {
                Hashtable rows = ValidCrops(result as Hashtable, batch.Ids, batch.Recipes);
                if (active != batch || batch.Done)
                {
                    if (rows != null) Reconcile(batch);
                    return;
                }
                if (rows == null) { Reject(batch, true, "continuous crop result was refused or incomplete"); return; }
                batch.Done = true;
                bool paid = user.addActionPoint(UserStatus.politicActionPointkeyName_g, -batch.Ids.Count);
                for (int i = 0; paid && i < batch.Waiting.Count; i++)
                {
                    var building = (PoliticBuilding)batch.Waiting[i];
                    paid = building != null && building.payOutProductCosts((string)batch.Recipes[i]);
                }
                ReleaseWaiting(batch, rows);
                ServiceLocator<SoundPlayer>.Instance.sePlay("se010");
                if (!paid) Reconcile(batch);
            });
        });
    }

    private static Hashtable ValidCrops(Hashtable response, ArrayList ids, ArrayList recipes)
    {
        if (response == null || !System.Object.Equals(response["succeeded"], true)) return null;
        Hashtable rows = response["producings"] as Hashtable;
        if (rows == null || rows.Count != ids.Count) return null;
        for (int i = 0; i < ids.Count; i++)
        {
            Hashtable row = rows[ids[i].ToString()] as Hashtable;
            if (row == null || !System.Object.Equals(row["productId"], recipes[i]) ||
                !(row["createdTime"] is double) || !(row["dueTime"] is double)) return null;
            double created = (double)row["createdTime"], due = (double)row["dueTime"];
            if (!(created >= 0 && due > created) || Double.IsInfinity(due)) return null;
        }
        return rows;
    }

    private static void ReleaseWaiting(CropBatch batch, Hashtable rows)
    {
        for (int i = 0; i < batch.Waiting.Count; i++)
        {
            PoliticBuilding building = (PoliticBuilding)batch.Waiting[i];
            if (building == null) continue;
            Hashtable row = rows == null ? null : (Hashtable)rows[building.BuildingId];
            float delay = i * 0.1f;
            building.endWaitingIcon(delegate {
                if (building == null) return;
                if (row != null) building.updateProduce(row);
                building.calcNowIcon();
                if (row != null) building.resourceMsg_Cost(delay);
            });
        }
        batch.Waiting.Clear();
    }

    private static void Reject(CropBatch batch, bool reconcile, string reason)
    {
        Debug.LogWarning(reason);
        batch.Done = true;
        ReleaseWaiting(batch, null);
        if (reconcile) Reconcile(batch);
    }

    private static void Reconcile(CropBatch batch)
    {
        if (batch.Town == null || Politic.Instance != batch.Town || PoliticMap.Instance != batch.Map) return;
        if (batch.Refreshing)
        {
            batch.RefreshAgain = true;
            return;
        }
        batch.Refreshing = true;
        batch.Town.resetMap(delegate {
            StatusView status = StatusView.Instance;
            if (status == null || Politic.Instance != batch.Town || PoliticMap.Instance != batch.Map)
                FinishRefresh(batch);
            else
                status.resetStatus(delegate { FinishRefresh(batch); });
        });
    }

    private static void FinishRefresh(CropBatch batch)
    {
        batch.Refreshing = false;
        if (!batch.RefreshAgain) return;
        batch.RefreshAgain = false;
        Reconcile(batch);
    }
}
