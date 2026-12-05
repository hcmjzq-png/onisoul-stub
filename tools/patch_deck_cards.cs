using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchDeckCards
{
    static IEnumerable<TypeDefinition> Types(TypeDefinition type)
    {
        yield return type;
        foreach (var child in type.NestedTypes.SelectMany(Types)) yield return child;
    }

    static MethodDefinition Method(TypeDefinition type, string name, int args)
    {
        return type.Methods.Single(m => m.Name == name && m.Parameters.Count == args);
    }

    static bool Calls(Instruction instruction, string owner, string name)
    {
        var method = instruction.Operand as MethodReference;
        return method != null && method.DeclaringType.FullName == owner && method.Name == name;
    }

    static void Prefix(MethodDefinition original, MethodDefinition hook, OpCode argument)
    {
        var il = original.Body.GetILProcessor();
        var first = original.Body.Instructions[0];
        il.InsertBefore(first, il.Create(argument));
        il.InsertBefore(first, il.Create(OpCodes.Call, hook));
    }

    static void AddMessage(TypeDefinition type, string name, MethodReference hook, FieldReference field)
    {
        if (type.Methods.Any(m => m.Name == name)) throw new InvalidDataException("Existing Unity message: " + name);
        var method = new MethodDefinition(name, MethodAttributes.Private | MethodAttributes.HideBySig,
            type.Module.TypeSystem.Void);
        type.Methods.Add(method);
        var il = method.Body.GetILProcessor();
        il.Emit(OpCodes.Ldarg_0);
        if (field != null)
        {
            il.Emit(OpCodes.Ldarg_0);
            il.Emit(OpCodes.Ldfld, field);
        }
        il.Emit(OpCodes.Call, hook);
        il.Emit(OpCodes.Ret);
    }

    static void LinkFrontLoader(TypeDefinition handler, TypeDefinition runtime)
    {
        var iterator = handler.NestedTypes.Single(t => t.Name.StartsWith("<createFablicTexture>"));
        var native = Method(iterator, "MoveNext", 0).Body.Instructions;
        var load = native.Single(i => Calls(i, "AsyncAssetLoader", "load"));
        var callback = load.Previous.Operand as MethodReference;
        if (load.Previous.OpCode != OpCodes.Newobj || callback == null ||
            !callback.DeclaringType.FullName.Contains("UnityEngine.Texture2D"))
            throw new InvalidDataException("Texture2D callback signature changed");
        var bridge = Method(runtime, "RequestFront", 4);
        var loaded = Method(runtime.NestedTypes.Single(t => t.Name == "FrontJob"), "Loaded", 1);
        bridge.Body = new MethodBody(bridge);
        var il = bridge.Body.GetILProcessor();
        il.Emit(OpCodes.Ldarg_0);
        il.Emit(OpCodes.Ldarg_1);
        il.Emit(OpCodes.Ldarg_2);
        il.Emit(OpCodes.Ldstr, "");
        il.Emit(OpCodes.Ldarg_3);
        il.Emit(OpCodes.Ldftn, loaded);
        il.Emit(OpCodes.Newobj, callback);
        il.Emit(OpCodes.Callvirt, (MethodReference)load.Operand);
        il.Emit(OpCodes.Ret);
    }

    public static string[] Run(string input, string helperPath, string output)
    {
        if (File.Exists(output)) throw new IOException("Output must be new");
        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(Path.GetDirectoryName(input));
        var options = new ReaderParameters { AssemblyResolver = resolver };
        using (var original = AssemblyDefinition.ReadAssembly(input, options))
        using (var helper = AssemblyDefinition.ReadAssembly(helperPath, options))
        {
            var module = original.MainModule;
            var types = module.Types.SelectMany(Types).ToDictionary(t => t.FullName);
            var methods = types.Values.SelectMany(t => t.Methods).ToArray();
            var before = methods.ToDictionary(m => m.FullName, ClientIlSupport.Fingerprint);
            var references = module.AssemblyReferences.Select(r => r.FullName).ToArray();
            if (!types.ContainsKey("OniPerfTier3")) throw new InvalidDataException("Missing Tier 3 baseline");
            var runtime = ClientIlSupport.ImportHelper(module, helper, "OniDeckCards");
            Func<string, MethodDefinition> hook = name => runtime.Methods.Single(m => m.Name == name);

            var view = types["DeckCards"];
            var awake = Method(view, "Awake", 0);
            var end = Method(view, "endScene", 0);
            Prefix(awake, hook("Open"), OpCodes.Ldarg_0);
            Prefix(end, hook("Close"), OpCodes.Ldarg_0);
            AddMessage(view, "LateUpdate", hook("Tick"), view.Fields.Single(f => f.Name == "reverse"));
            AddMessage(view, "OnDestroy", hook("DestroyView"), null);

            var handler = types["DeckConflateCards_Character"];
            LinkFrontLoader(handler, runtime);
            var load = Method(handler, "createFablicTexture", 3);
            var status = Method(handler, "createStatusTexture", 6);
            var il = load.Body.GetILProcessor();
            var native = load.Body.Instructions[0];
            var draw = Method(runtime.NestedTypes.Single(t => t.Name == "StatusTexture"), ".ctor", 2);
            if (!load.Body.Instructions.Any(i => i.OpCode == OpCodes.Newobj) ||
                !status.Body.Instructions.Any(i => Calls(i, "RenderingSnapshot", "process")))
                throw new InvalidDataException("Character texture pipeline changed");
            var prefix = new[] { il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Call, hook("Handles")),
                il.Create(OpCodes.Brfalse, native), il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldarg_1),
                il.Create(OpCodes.Ldarg_2), il.Create(OpCodes.Ldarg_3), il.Create(OpCodes.Ldarg_0),
                il.Create(OpCodes.Ldfld, handler.Fields.Single(f => f.Name == "characterTable_")),
                il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldfld, handler.Fields.Single(f => f.Name == "infoCardResource_")),
                il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldftn, status), il.Create(OpCodes.Newobj, draw),
                il.Create(OpCodes.Call, hook("Load")), il.Create(OpCodes.Ret) };
            foreach (var instruction in prefix) il.InsertBefore(native, instruction);

            var baseLoader = types["DeckConflateCards"];
            var removePage = Method(baseLoader, "deleteCards", 2);
            var destroyPageCard = removePage.Body.Instructions.Single(i => Calls(i, "UnityEngine.Object", "Destroy"));
            if (!Calls(destroyPageCard.Previous, "UnityEngine.Component", "get_gameObject"))
                throw new InvalidDataException("Page card destruction shape changed");
            destroyPageCard.Operand = hook("DropPageCard");

            var jobEnd = baseLoader.NestedTypes.Where(t => t.Name.StartsWith("<load>"))
                .SelectMany(t => t.Methods).Single(m => m.HasBody && m.Body.Instructions.Any(i =>
                    Calls(i, "DeckConflateCards/Callback", "Invoke")));
            var completion = jobEnd.Body.Instructions.Single(i => Calls(i, "DeckConflateCards/Callback", "Invoke"));
            completion.OpCode = OpCodes.Call;
            completion.Operand = hook("Complete");

            var stop = Method(baseLoader, "stopLoad", 0);
            var remove = Method(types["CharacterConflateBase"], "removeFablic", 1);
            var destroy = Method(types["CharacterConflateFablic"], "OnDestroy", 0);
            Prefix(stop, hook("StopFronts"), OpCodes.Ldarg_0);
            Prefix(remove, hook("Drop"), OpCodes.Ldarg_1);
            Prefix(destroy, hook("Drop"), OpCodes.Ldarg_0);

            var changed = new HashSet<string>(new[] { awake, end, load, removePage, jobEnd, stop, remove, destroy }
                .Select(m => m.FullName));
            original.Write(output);
            using (var read = AssemblyDefinition.ReadAssembly(output, options))
            {
                var current = read.MainModule.Types.SelectMany(Types).SelectMany(t => t.Methods).ToDictionary(m => m.FullName);
                if (!references.SequenceEqual(read.MainModule.AssemblyReferences.Select(r => r.FullName)) ||
                    !before.Keys.All(current.ContainsKey) ||
                    !new HashSet<string>(before.Where(row => ClientIlSupport.Fingerprint(current[row.Key]) != row.Value)
                        .Select(row => row.Key)).SetEquals(changed))
                    throw new InvalidDataException("Non-deck method or assembly reference changed");
                return current.Values.Where(m => m.HasBody && (changed.Contains(m.FullName) || !before.ContainsKey(m.FullName)))
                    .Select(m => m.MetadataToken.ToUInt32().ToString("x8")).ToArray();
            }
        }
    }
}
