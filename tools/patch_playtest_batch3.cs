using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchPlaytestBatch3
{
    private static IEnumerable<TypeDefinition> Types(TypeDefinition type)
    {
        yield return type;
        foreach (var nested in type.NestedTypes)
            foreach (var child in Types(nested)) yield return child;
    }

    private static MethodDefinition Method(TypeDefinition owner, string name)
    {
        return owner.Methods.Single(m => m.Name == name);
    }

    private static FieldDefinition Field(TypeDefinition owner, string name)
    {
        return owner.Fields.Single(f => f.Name == name);
    }

    private static void InsertBefore(MethodDefinition method, Instruction anchor, params Instruction[] code)
    {
        var il = method.Body.GetILProcessor();
        foreach (var instruction in code) il.InsertBefore(anchor, instruction);
    }

    private static int ReplaceCalls(MethodDefinition method, string owner, string name, MethodDefinition replacement)
    {
        int count = 0;
        foreach (var instruction in method.Body.Instructions)
        {
            var call = instruction.Operand as MethodReference;
            if (call == null || call.DeclaringType.FullName != owner || call.Name != name) continue;
            instruction.OpCode = OpCodes.Call;
            instruction.Operand = replacement;
            count++;
        }
        return count;
    }

    private static VariableDefinition Local(MethodDefinition method, Instruction instruction, bool store)
    {
        if (instruction.OpCode.Name.StartsWith(store ? "stloc" : "ldloc"))
        {
            if (instruction.Operand is VariableDefinition) return (VariableDefinition)instruction.Operand;
            int index;
            if (Int32.TryParse(instruction.OpCode.Name.Split('.').Last(), out index)) return method.Body.Variables[index];
        }
        throw new InvalidDataException("Expected a local in " + method.FullName);
    }

    private static void StoryRatio(MethodDefinition method, MethodDefinition display)
    {
        var step = method.Body.Instructions.Single(i => (i.Operand as string) == "step");
        var max = method.Body.Instructions.Single(i => (i.Operand as string) == "maxStep");
        var stepStore = step.Next.Next.Next.Next;
        var maxStore = max.Next.Next.Next.Next;
        if (stepStore.Previous.OpCode != OpCodes.Conv_I4 || maxStore.Previous.OpCode != OpCodes.Conv_I4)
            throw new InvalidDataException("Unexpected story ratio conversion");
        var current = Local(method, stepStore, true);
        var limit = Local(method, maxStore, true);
        var area = Local(method, max.Previous, false);
        InsertBefore(method, maxStore.Next, Instruction.Create(OpCodes.Ldloc, current),
            Instruction.Create(OpCodes.Ldloc, limit), Instruction.Create(OpCodes.Ldloc, area),
            Instruction.Create(OpCodes.Call, display), Instruction.Create(OpCodes.Stloc, current));
    }

    private static void Travel(MethodDefinition reset, TypeDefinition helper)
    {
        var native = reset.Body.Instructions[0];
        var useTexture = Instruction.Create(OpCodes.Ldarg_0);
        InsertBefore(reset, native, Instruction.Create(OpCodes.Ldarg_0), Instruction.Create(OpCodes.Ldarg_1),
            Instruction.Create(OpCodes.Ldarg_0), Instruction.Create(OpCodes.Ldfld, Field(reset.DeclaringType, "callback_")),
            Instruction.Create(OpCodes.Call, Method(helper, "RetryTravelIcon")),
            Instruction.Create(OpCodes.Brfalse, useTexture), Instruction.Create(OpCodes.Ret));
        InsertBefore(reset, native, useTexture, Instruction.Create(OpCodes.Ldarg_1),
            Instruction.Create(OpCodes.Call, Method(helper, "TravelTexture")),
            Instruction.Create(OpCodes.Starg, reset.Parameters[0]));
    }

    private static void UseBuildingCropCosts(MethodDefinition method, MethodDefinition replacement)
    {
        var code = method.Body.Instructions.Single(i => {
            var call = i.Operand as MethodReference;
            return call != null && call.DeclaringType.FullName == "PoliticBuilding" && call.Name == "calcProductCode";
        });
        var store = code.Next;
        var table = store.Next;
        var recipe = table.Next;
        var cost = recipe.Next;
        var accessor = cost.Operand as MethodReference;
        if (Local(method, table, false).VariableType.FullName != "ProductsTableAccessor" ||
            Local(method, store, true) != Local(method, recipe, false) ||
            accessor == null || accessor.DeclaringType.FullName != "ProductsTableAccessor" || accessor.Name != "getCost")
            throw new InvalidDataException("Unexpected continuous crop price calculation");
        table.OpCode = OpCodes.Ldloc;
        table.Operand = Local(method, code.Previous.Previous, false);
        cost.OpCode = OpCodes.Call;
        cost.Operand = replacement;
    }

    private static void CropPhase(MethodDefinition method, TypeDefinition helper)
    {
        var owner = method.DeclaringType;
        var baseType = owner.BaseType.Resolve();
        var transition = Method(baseType.BaseType.Resolve(), "transition");
        var stateCtor = Method(transition.Parameters[0].ParameterType.Resolve(), ".ctor");
        method.Body.Instructions.Clear();
        method.Body.ExceptionHandlers.Clear();
        method.Body.Variables.Clear();
        method.Body.InitLocals = false;
        var il = method.Body.GetILProcessor();
        var dispatch = Instruction.Create(OpCodes.Ldarg_0);
        var afterEnter = Instruction.Create(OpCodes.Ldarg_1);
        var done = Instruction.Create(OpCodes.Ldc_I4_0);
        il.Emit(OpCodes.Ldarg_1);
        il.Emit(OpCodes.Ldc_I4, -3);
        il.Emit(OpCodes.Bne_Un, afterEnter);
        il.Emit(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Call, Method(baseType, "lockOnlyReturn"));
        il.Emit(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Call, Method(owner, "lockStatusButton"));
        il.Emit(OpCodes.Br, dispatch);
        il.Append(afterEnter);
        il.Emit(OpCodes.Ldc_I4_M1);
        il.Emit(OpCodes.Bne_Un, dispatch);
        il.Emit(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Call, Method(owner, "unlockStatusButton"));
        il.Emit(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Call, Method(baseType, "unlockOnlyReturn"));
        il.Append(dispatch);
        il.Emit(OpCodes.Ldarg_1);
        il.Emit(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Call, Method(baseType, "get_Map"));
        foreach (string field in new[] { "button_", "sameBuildingList_", "lastProduce_" })
        {
            il.Emit(OpCodes.Ldarg_0);
            il.Emit(OpCodes.Ldfld, Field(owner, field));
        }
        il.Emit(OpCodes.Call, Method(helper, "CropPhase"));
        il.Emit(OpCodes.Brfalse, done);
        il.Emit(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Ldftn, Method(owner, "idle"));
        il.Emit(OpCodes.Newobj, stateCtor);
        il.Emit(OpCodes.Call, transition);
        il.Append(done);
        il.Emit(OpCodes.Ret);
    }

    public static string Run(string input, string output, string helperPath)
    {
        if (File.Exists(output)) throw new IOException("Output already exists");
        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(Path.GetDirectoryName(input));
        var reader = new ReaderParameters { AssemblyResolver = resolver };
        using (var original = AssemblyDefinition.ReadAssembly(input, reader))
        using (var updated = AssemblyDefinition.ReadAssembly(input, reader))
        using (var addition = AssemblyDefinition.ReadAssembly(helperPath, reader))
        {
            var module = updated.MainModule;
            var types = module.Types.SelectMany(Types).ToDictionary(t => t.FullName);
            if (!types.ContainsKey("OniPlaytest65") || !types.ContainsKey("OniWidescreen52") ||
                !types.ContainsKey("OniPerfTier3"))
                throw new InvalidDataException("The rebuilt Item 65 client is required");
            if (types["OniPlaytest65"].Methods.Any(m => m.Name == "PrepareBulk"))
                throw new InvalidDataException("Rebuild Item 65 from before its collective production patch");
            var helper = ClientIlSupport.ImportHelper(module, addition, "OniPlaytestWave1");
            var ratio = Method(types["QuestStoryAreaSelector"], "setup");
            StoryRatio(ratio, Method(helper, "DisplayStep"));
            var reset = Method(types["AsyncLoadSprite"], "reset");
            Travel(reset, helper);
            var product = types["PoliticFSMProduct"];
            var continueCrop = Method(product, "continueCrop");
            if (ReplaceCalls(continueCrop, "PoliticBuildingList", "calcSelectProduceCount", Method(helper, "CountCrop")) != 1 ||
                ReplaceCalls(continueCrop, "PoliticButton", "set_selectProduceStatus", Method(helper, "ShowCrop")) != 2 ||
                ReplaceCalls(continueCrop, "PoliticButton", "set_selectProduceText", Method(helper, "CropLabel")) != 2)
                throw new InvalidDataException("Unexpected native crop controls");
            var phase = Method(product, "phaseSelectProduceAll");
            CropPhase(phase, helper);
            var cropCosts = Method(types["PoliticBuildingList"], "calcSelectProduceCount");
            UseBuildingCropCosts(cropCosts, Method(helper, "CropCosts"));
            var character = Method(types["QuestScriptCommand"], "onEventCharactor");
            InsertBefore(character, character.Body.Instructions[0], Instruction.Create(OpCodes.Ldarg_0),
                Instruction.Create(OpCodes.Ldnull), Instruction.Create(OpCodes.Stfld, Field(character.DeclaringType, "getCharaVoice_")));
            var changed = new HashSet<string>(new[] { ratio, reset, continueCrop, phase, cropCosts, character }.Select(m => m.FullName));
            updated.Write(output);
            using (var reread = AssemblyDefinition.ReadAssembly(output, reader))
            {
                var prior = original.MainModule.Types.SelectMany(Types).SelectMany(t => t.Methods)
                    .ToDictionary(m => m.FullName, ClientIlSupport.Fingerprint);
                var after = reread.MainModule.Types.SelectMany(Types).SelectMany(t => t.Methods)
                    .ToDictionary(m => m.FullName, ClientIlSupport.Fingerprint);
                var actual = prior.Where(p => !after.ContainsKey(p.Key) || after[p.Key] != p.Value).Select(p => p.Key);
                if (!changed.SetEquals(actual) || !prior.Keys.All(after.ContainsKey) ||
                    !original.MainModule.AssemblyReferences.Select(a => a.FullName).SequenceEqual(reread.MainModule.AssemblyReferences.Select(a => a.FullName)))
                    throw new InvalidDataException("Unexpected native IL or assembly reference changes");
                return "preserved=" + (prior.Count - changed.Count) + "\n" + String.Join("\n", changed.OrderBy(x => x).ToArray());
            }
        }
    }
}
