using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchPlaytestBatch2
{
    private const string HelperName = "OniPlaytest65";

    private static IEnumerable<TypeDefinition> Types(TypeDefinition type)
    {
        yield return type;
        foreach (var nested in type.NestedTypes)
            foreach (var child in Types(nested)) yield return child;
    }

    private static MethodDefinition Method(TypeDefinition type, string name)
    {
        return type.Methods.Single(m => m.Name == name);
    }

    private static FieldDefinition Field(TypeDefinition type, string name)
    {
        return type.Fields.Single(f => f.Name == name);
    }

    private static Instruction[] Calls(MethodDefinition method, string owner, string name)
    {
        return method.Body.Instructions.Where(i => {
            var call = i.Operand as MethodReference;
            return call != null && call.DeclaringType.FullName == owner && call.Name == name;
        }).ToArray();
    }

    private static void ReplaceCall(MethodDefinition method, string owner, string name, MethodDefinition replacement)
    {
        var old = Calls(method, owner, name).Single();
        old.OpCode = OpCodes.Call;
        old.Operand = replacement;
    }

    private static void Prefix(MethodDefinition method, params Instruction[] code)
    {
        var il = method.Body.GetILProcessor();
        var first = method.Body.Instructions[0];
        foreach (var instruction in code) il.InsertBefore(first, instruction);
    }

    private static void BeforeReturn(MethodDefinition method, OpCode argument, MethodDefinition hook)
    {
        var il = method.Body.GetILProcessor();
        foreach (var ret in method.Body.Instructions.Where(i => i.OpCode == OpCodes.Ret).ToArray())
        {
            ret.OpCode = argument;
            var call = Instruction.Create(OpCodes.Call, hook);
            il.InsertAfter(ret, call);
            il.InsertAfter(call, Instruction.Create(OpCodes.Ret));
        }
    }

    private static void Delegate(ILProcessor il, ModuleDefinition module, MethodDefinition target, TypeReference type)
    {
        var constructor = new MethodReference(".ctor", module.TypeSystem.Void, type) { HasThis = true };
        constructor.Parameters.Add(new ParameterDefinition(module.TypeSystem.Object));
        constructor.Parameters.Add(new ParameterDefinition(module.TypeSystem.IntPtr));
        il.Emit(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Ldftn, target);
        il.Emit(OpCodes.Newobj, constructor);
    }

    private static Instruction[] Delegate(ModuleDefinition module, MethodDefinition target, TypeReference type)
    {
        var scratch = new MethodDefinition("unused", MethodAttributes.Static, module.TypeSystem.Void);
        Delegate(scratch.Body.GetILProcessor(), module, target, type);
        return scratch.Body.Instructions.ToArray();
    }

    private static void Daily(TypeDefinition paid, TypeDefinition helper, HashSet<string> changed)
    {
        var module = paid.Module;
        var gui = Method(paid, "OnGUI");
        gui.Body.Instructions.Single(i => (i.Operand as string) == "Daily Missions").Operand = "每日任务";
        ReplaceCall(gui, "UnityEngine.GUI", "Window", Method(helper, "DailyWindow"));
        changed.Add(gui.FullName);

        var send = Method(paid, "Send");
        var submit = Method(paid, "DailySubmit");
        var busy = Field(paid, "busy");
        var data = Field(paid, "dailyData");
        var close = new MethodDefinition("oniCloseDaily65", MethodAttributes.Private, module.TypeSystem.Void);
        paid.Methods.Add(close);
        var closeIl = close.Body.GetILProcessor();
        foreach (var name in new[] { "daily", "visible" })
        {
            closeIl.Emit(OpCodes.Ldarg_0);
            closeIl.Emit(OpCodes.Ldc_I4_0);
            closeIl.Emit(OpCodes.Stfld, Field(paid, name));
        }
        closeIl.Emit(OpCodes.Ret);

        Prefix(send, Instruction.Create(OpCodes.Ldarg_1), Instruction.Create(OpCodes.Call, Method(helper, "BeginDailyRequest")));
        changed.Add(send.FullName);
        var first = submit.Body.Instructions[0];
        Prefix(submit, Instruction.Create(OpCodes.Ldarg_0), Instruction.Create(OpCodes.Ldfld, data),
            Instruction.Create(OpCodes.Ldarg_1), Instruction.Create(OpCodes.Ldarg_2),
            Instruction.Create(OpCodes.Ldarg_0), Instruction.Create(OpCodes.Ldfld, busy),
            Instruction.Create(OpCodes.Call, Method(helper, "DailyBlocked")),
            Instruction.Create(OpCodes.Brfalse, first), Instruction.Create(OpCodes.Ret));
        changed.Add(submit.FullName);

        var reply = Method(paid, "OnDailyReply");
        var replyHook = Method(helper, "DailyReply");
        reply.Body = new MethodBody(reply);
        var callback = reply.Body.GetILProcessor();
        callback.Emit(OpCodes.Ldarg_1);
        callback.Emit(OpCodes.Ldarg_0);
        callback.Emit(OpCodes.Ldflda, data);
        callback.Emit(OpCodes.Ldarg_0);
        callback.Emit(OpCodes.Ldflda, busy);
        Delegate(callback, module, send, replyHook.Parameters[3].ParameterType);
        callback.Emit(OpCodes.Call, replyHook);
        callback.Emit(OpCodes.Ret);
        changed.Add(reply.FullName);

        var draw = Method(paid, "DrawDaily");
        var drawHook = Method(helper, "DrawDaily");
        draw.Body = new MethodBody(draw);
        var il = draw.Body.GetILProcessor();
        il.Emit(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Ldfld, data);
        il.Emit(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Ldfld, busy);
        Delegate(il, module, submit, drawHook.Parameters[2].ParameterType);
        Delegate(il, module, send, drawHook.Parameters[3].ParameterType);
        Delegate(il, module, close, drawHook.Parameters[4].ParameterType);
        il.Emit(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Ldfld, Field(paid, "window"));
        il.Emit(OpCodes.Call, drawHook);
        il.Emit(OpCodes.Ret);
        changed.Add(draw.FullName);
    }

    private static void Bulk(Dictionary<string, TypeDefinition> types, TypeDefinition helper, HashSet<string> changed)
    {
        var buildings = types["PoliticBuildingList"];
        var fsm = types["PoliticFSMCollectiveProduce"];
        var list = Method(buildings, "makeCollectiveProduceList");
        ReplaceCall(list, "PoliticBuilding", "get_IsSingleProduce", Method(helper, "CanBatch"));
        changed.Add(list.FullName);
        var select = Method(fsm, "selectProduceAll");
        foreach (var native in new[] { Method(buildings, "calcCollectiveProduceCount"), select, Method(fsm, "payoutCosts") })
        {
            ReplaceCall(native, "PoliticBuilding", "get_SingleProduceCode", Method(helper, "BatchRecipe"));
            changed.Add(native.FullName);
        }
        var prepare = Method(helper, "PrepareBulk");
        var proceed = select.Body.Instructions[0];
        var il = select.Body.GetILProcessor();
        var code = new List<Instruction> {
            Instruction.Create(OpCodes.Ldarg_0), Instruction.Create(OpCodes.Ldarg_0),
            Instruction.Create(OpCodes.Call, Method(types["PoliticFSMBase"], "get_Map")), Instruction.Create(OpCodes.Ldarg_1)
        };
        code.AddRange(Delegate(fsm.Module, Method(fsm, "lockOperate"), prepare.Parameters[3].ParameterType));
        code.AddRange(new[] {
            Instruction.Create(OpCodes.Call, prepare), Instruction.Create(OpCodes.Starg, select.Parameters[0]),
            Instruction.Create(OpCodes.Ldarg_1), Instruction.Create(OpCodes.Ldc_I4, Int32.MinValue),
            Instruction.Create(OpCodes.Bne_Un, proceed), Instruction.Create(OpCodes.Ldc_I4_0), Instruction.Create(OpCodes.Ret)
        });
        Prefix(select, code.ToArray());
    }

    private static void ScriptWait(Dictionary<string, TypeDefinition> types, TypeDefinition helper, HashSet<string> changed)
    {
        var loader = types["Loader"];
        var critical = new MethodDefinition("oniCriticalDownloads65", MethodAttributes.Private, loader.Module.TypeSystem.Boolean);
        loader.Methods.Add(critical);
        var il = critical.Body.GetILProcessor();
        il.Emit(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Ldfld, Field(loader, "queue_"));
        il.Emit(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Ldfld, Field(loader, "loadingTable_"));
        il.Emit(OpCodes.Call, Method(helper, "CriticalDownloads"));
        il.Emit(OpCodes.Ret);

        var original = Method(loader, "get_IsSomethingLoading");
        if (original.Body.HasExceptionHandlers || original.Body.HasVariables)
            throw new InvalidDataException("Unexpected global loader predicate shape");
        var scoped = new MethodDefinition("oniScriptCriticalWait65", MethodAttributes.Assembly | MethodAttributes.Static, loader.Module.TypeSystem.Boolean);
        loader.Methods.Add(scoped);
        var copies = original.Body.Instructions.ToDictionary(i => i, i => Instruction.Create(OpCodes.Nop));
        foreach (var source in original.Body.Instructions)
        {
            var copy = copies[source];
            copy.OpCode = source.OpCode;
            var branch = source.Operand as Instruction;
            if (source.Operand is Instruction[]) throw new InvalidDataException("Unexpected loader predicate switch");
            copy.Operand = branch == null ? source.Operand : copies[branch];
            scoped.Body.GetILProcessor().Append(copy);
        }
        Calls(scoped, "Loader", "get_IsLoading").Single().Operand = critical;
        var wait = Method(types["Script.StanderdLibrary"].NestedTypes.Single(t => t.Name.StartsWith("<waitLoad>")), "MoveNext");
        ReplaceCall(wait, "Loader", "get_IsSomethingLoading", scoped);
        changed.Add(wait.FullName);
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
            // Use the installed negative cache and async null delivery, and both prior UI layers.
            if (!types.ContainsKey("OniWidescreen52") || !types.ContainsKey("OniPaidPackCompat") ||
                Calls(Method(types["Loader"], "process"), "OniPerfTier3", "Download").Length != 1 ||
                !types.Values.Any(t => t.FullName.StartsWith("AsyncLoadAsset`1/<load>") && t.Methods.Any(m =>
                    m.HasBody && m.Body.Instructions.Any(i => i.OpCode == OpCodes.Ldnull) &&
                    Calls(m, "AsyncLoadAssetHolder/Callback", "Invoke").Length != 0)))
                throw new InvalidDataException("Installed Tier 3, Item 52 and daily compatibility hooks are required");
            var helper = ClientIlSupport.ImportHelper(module, addition, HelperName);
            var changed = new HashSet<string>();
            ScriptWait(types, helper, changed);

            var text = Method(types["EffectiveText"], "setup");
            BeforeReturn(text, OpCodes.Ldarg_1, Method(helper, "NormalText"));
            changed.Add(text.FullName);
            var play = Method(types["Script.Player"], "play");
            Prefix(play, Instruction.Create(OpCodes.Ldarg_1), Instruction.Create(OpCodes.Ldarg_2), Instruction.Create(OpCodes.Ldarg_3),
                Instruction.Create(OpCodes.Call, Method(helper, "SharedTextCallback")), Instruction.Create(OpCodes.Starg, play.Parameters[2]));
            changed.Add(play.FullName);

            var camera = Method(types["WindowController"], "createUIMask");
            ReplaceCall(camera, "UnityEngine.GameObject", "Find", Method(helper, "ModalCamera"));
            changed.Add(camera.FullName);
            var panel = Method(types["WindowMaskPanel"], "init");
            BeforeReturn(panel, OpCodes.Ldarg_0, Method(helper, "RaidInputMask"));
            changed.Add(panel.FullName);
            var color = Method(types["WindowMaskColor"], "draw");
            Prefix(color, Instruction.Create(OpCodes.Ldarg_0), Instruction.Create(OpCodes.Call, Method(helper, "RaidMaskColor")));
            changed.Add(color.FullName);

            Daily(types["OniPaidPackCompat"], helper, changed);
            Bulk(types, helper, changed);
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
