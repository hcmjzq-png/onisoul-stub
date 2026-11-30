using System;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchTurfWarClient
{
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

    public static void Run(string original, string output, string references)
    {
        if (File.Exists(output)) throw new IOException("Choose a new output");
        using (var resolver = new DefaultAssemblyResolver())
        {
            resolver.AddSearchDirectory(references);
            using (var assembly = AssemblyDefinition.ReadAssembly(original,
                new ReaderParameters { AssemblyResolver = resolver }))
            {
                PatchEntry(assembly.MainModule);
                KeepDefaultLoginScript(assembly.MainModule);
                ShowTextName(assembly.MainModule);
                assembly.Write(output);
            }
        }
    }
}
