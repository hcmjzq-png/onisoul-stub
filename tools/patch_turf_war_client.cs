using System;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchTurfWarClient
{
    private const string FieldScene = "turfWarFieldLocal";

    private static MethodDefinition Method(ModuleDefinition module, string type, string name)
    {
        return module.Types.Single(t => t.FullName == type).Methods.Single(m => m.Name == name);
    }

    private static Instruction Call(MethodDefinition method, string type, string name)
    {
        return method.Body.Instructions.Single(i => IsCall(i, type, name));
    }

    private static bool IsCall(Instruction i, string type, string name)
    {
        var reference = i.Operand as MethodReference;
        return (i.OpCode == OpCodes.Call || i.OpCode == OpCodes.Callvirt) && reference != null &&
            reference.DeclaringType.FullName == type && reference.Name == name;
    }

    private static void OmitRange(MethodDefinition method, Instruction start, Instruction stop)
    {
        var body = method.Body;
        int first = body.Instructions.IndexOf(start), end = body.Instructions.IndexOf(stop);
        if (first < 0 || end <= first || body.HasExceptionHandlers)
            throw new InvalidDataException("Unexpected instruction range in " + method.FullName);
        var removed = body.Instructions.Skip(first).Take(end - first).ToArray();
        foreach (var row in body.Instructions.Where(i => !removed.Contains(i)))
        {
            var target = row.Operand as Instruction;
            var targets = row.Operand as Instruction[];
            if (removed.Contains(target) || (targets != null && targets.Any(removed.Contains)))
                throw new InvalidDataException("Unexpected jump into omitted instructions");
        }
        foreach (var row in removed)
        {
            row.OpCode = OpCodes.Nop;
            row.Operand = null;
        }
    }

    private static void PatchEntry(ModuleDefinition module)
    {
        var method = Method(module, "PoliticButton", "goTurfWarBrief");
        var first = Call(method, "PoliticMissionManager", "get_Instance");
        var closed = method.Body.Instructions.Single(i => i.OpCode == OpCodes.Ldstr && (string)i.Operand == "close");
        var last = closed.Previous.Previous;
        if (last.OpCode != OpCodes.Ldloc_0 || !IsCall(closed.Previous, "TurfWarBriefCache", "get_Status") ||
            !Call(method, "TurfWarBriefCache", "get_IsFirstTime").Previous.OpCode.Equals(OpCodes.Ldloc_0))
            throw new InvalidDataException("Unexpected first-entry structure");
        Call(method, "PoliticMissionProgressList", "IsCompleteMission");
        Call(method, "TurfWarBriefCache", "get_IsEndOfWar");
        Call(method, "PoliticButton", "endSceneSE");
        OmitRange(method, first, last);
    }

    private static void KeepDefaultLoginScript(ModuleDefinition module)
    {
        var method = Method(module, "PoliticFSMStartup", "loginWait");
        var announcement = method.Body.Instructions.Single(i => i.OpCode == OpCodes.Ldsfld &&
            ((FieldReference)i.Operand).Name == "turfWarFileName_");
        var normal = method.Body.Instructions.Single(i => i.OpCode == OpCodes.Ldsfld &&
            ((FieldReference)i.Operand).Name == "defaultFileName_");
        if (!announcement.Next.OpCode.Equals(normal.Next.OpCode) ||
            !Equals(announcement.Next.Operand, normal.Next.Operand))
            throw new InvalidDataException("Unexpected turf war announcement assignment");
        OmitRange(method, announcement, announcement.Next.Next);
    }

    private static void ShowTextName(ModuleDefinition module)
    {
        var detail = Method(module, "TurfWarDetail", "setupModule");
        var icon = Call(detail, "TurfWarBattleFieldCatalogTableAccessor", "getAssetName");
        var start = icon.Previous.Previous.Previous.Previous;
        var load = Call(detail, "AsyncLoadSprite", "load");
        var after = load.Next;
        if (start.OpCode != OpCodes.Call || after.OpCode != OpCodes.Ldstr || (string)after.Operand != "onPushRanking" ||
            !IsCall(load.Previous, "AssetPathConverter", "convertUnity3dUrl"))
            throw new InvalidDataException("Unexpected nameplate load");
        OmitRange(detail, start, after);

        var center = Method(module, "TurfWarDetailCenter", "setupModule");
        var description = Call(center, "TurfWarBattleFieldCatalogTableAccessor", "getDesc");
        var readCatalogue = description.Previous.Previous;
        if (readCatalogue.OpCode != OpCodes.Ldloc_0 || description.Previous.OpCode != OpCodes.Ldarg_1 ||
            !IsCall(description.Next, "SpriteText", "set_Text"))
            throw new InvalidDataException("Unexpected description text setup");
        var concat = new MethodReference("Concat", module.TypeSystem.String, module.TypeSystem.String);
        for (int i = 0; i < 3; i++) concat.Parameters.Add(new ParameterDefinition(module.TypeSystem.String));
        var il = center.Body.GetILProcessor();
        il.InsertBefore(readCatalogue, il.Create(OpCodes.Ldloc_0));
        il.InsertBefore(readCatalogue, il.Create(OpCodes.Ldarg_1));
        il.InsertBefore(readCatalogue, il.Create(OpCodes.Callvirt,
            Method(module, "TurfWarBattleFieldCatalogTableAccessor", "getName")));
        il.InsertBefore(readCatalogue, il.Create(OpCodes.Ldstr, "\n"));
        il.InsertAfter(description, il.Create(OpCodes.Call, concat));
    }

    private static void IsolateField(ModuleDefinition module)
    {
        var entry = Method(module, "TurfWarDetailCenter", "onPushDecide");
        Call(entry, "vsSettingCache", "set_IsDecisiveBattle");
        Call(entry, "vsSettingCache", "set_DecisiveBattleSituation");
        SceneLiteral(entry).Operand = FieldScene;

        var finish = Method(module, "BattleSkipBtn", "onFinishBattle");
        var scene = SceneLiteral(finish);
        var category = finish.Body.Instructions.First(i => IsCall(i, "BattleCategory", "get_category"));
        var instance = category.Previous;
        if (instance.OpCode != OpCodes.Call || ((MethodReference)instance.Operand).Name != "get_Instance")
            throw new InvalidDataException("Unexpected battle result category lookup");
        var tenka = module.Types.Single(t => t.Name == "BattleCategory").NestedTypes.Single(t => t.Name == "Category")
            .Fields.Single(f => f.Name == "Tenkawakeme");
        var il = finish.Body.GetILProcessor();
        var ordinary = il.Create(OpCodes.Ldstr, "vsSetting");
        var store = scene.Next;
        if (store.OpCode.Code < Code.Stloc_0 || store.OpCode.Code > Code.Stloc_3)
            throw new InvalidDataException("Unexpected scene result local");
        // Keep all existing jumps to the start of the scene selection block.
        scene.OpCode = OpCodes.Call;
        scene.Operand = instance.Operand;
        il.InsertBefore(store, il.Create(OpCodes.Callvirt, (MethodReference)category.Operand));
        il.InsertBefore(store, il.Create(OpCodes.Ldc_I4, (int)tenka.Constant));
        il.InsertBefore(store, il.Create(OpCodes.Bne_Un, ordinary));
        il.InsertBefore(store, il.Create(OpCodes.Ldstr, FieldScene));
        il.InsertBefore(store, il.Create(OpCodes.Br, store));
        il.InsertBefore(store, ordinary);
    }

    private static Instruction SceneLiteral(MethodDefinition method)
    {
        return method.Body.Instructions.Single(i => i.OpCode == OpCodes.Ldstr && (string)i.Operand == "vsSetting");
    }

    private static void ShowFieldName(ModuleDefinition module)
    {
        var setup = Method(module, "decisiveBattleSituation", "setup");
        var asset = Call(setup, "TurfWarBattleFieldCatalogTableAccessor", "getAssetName");
        var field = asset.Previous;
        var closure = field.Previous;
        var start = closure.Previous.Previous.Previous;
        var end = Call(setup, "AsyncLoadSprite", "load").Next;
        if (start.OpCode != OpCodes.Call || ((MethodReference)start.Operand).Name != "get_Instance" ||
            closure.OpCode != OpCodes.Ldloc_S || field.OpCode != OpCodes.Ldfld ||
            ((FieldReference)field.Operand).Name != "selfFieldName" || end.OpCode != OpCodes.Ldarg_0)
            throw new InvalidDataException("Unexpected battlefield nameplate loader");
        // Leave the original localized rule text and prefix the catalog's name.
        // The archived nameplate images are missing, so omit the failed load.
        var title = Call(setup, "TurfWarBriefCache", "get_BattleRuleTitle");
        var description = Call(setup, "TurfWarBriefCache", "get_BattleRuleDesc");
        if (!IsCall(description.Next, "System.String", "Concat") ||
            !IsCall(description.Next.Next, "SpriteText", "set_Text"))
            throw new InvalidDataException("Unexpected battlefield rule text setup");
        var insert = title.Previous;
        var il = setup.Body.GetILProcessor();
        il.InsertBefore(insert, il.Create(OpCodes.Call, (MethodReference)start.Operand));
        il.InsertBefore(insert, il.Create(closure.OpCode, (VariableDefinition)closure.Operand));
        il.InsertBefore(insert, il.Create(field.OpCode, (FieldReference)field.Operand));
        il.InsertBefore(insert, il.Create(OpCodes.Callvirt,
            Method(module, "TurfWarBattleFieldCatalogTableAccessor", "getName")));
        il.InsertBefore(insert, il.Create(OpCodes.Ldstr, "\n"));
        il.InsertAfter(title, il.Create(OpCodes.Call, (MethodReference)description.Next.Operand));
        OmitRange(setup, start, end);
    }

    public static void Run(string original, string output, string references, bool fieldOnly)
    {
        if (File.Exists(output)) throw new IOException("Choose a new output");
        using (var resolver = new DefaultAssemblyResolver())
        {
            resolver.AddSearchDirectory(references);
            using (var assembly = AssemblyDefinition.ReadAssembly(original,
                new ReaderParameters { AssemblyResolver = resolver }))
            {
                if (!fieldOnly)
                {
                    PatchEntry(assembly.MainModule);
                    KeepDefaultLoginScript(assembly.MainModule);
                    ShowTextName(assembly.MainModule);
                }
                IsolateField(assembly.MainModule);
                ShowFieldName(assembly.MainModule);
                assembly.Write(output);
            }
        }
    }
}
