using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchGiganticSceneExit
{
    private static IEnumerable<TypeDefinition> All(TypeDefinition type)
    {
        yield return type;
        foreach (var child in type.NestedTypes.SelectMany(All))
            yield return child;
    }

    public static int Main(string[] args)
    {
        try
        {
            Patch(args);
            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine(ex.GetType().Name + ": " + ex.Message);
            Console.Error.WriteLine(ex.StackTrace);
            return 1;
        }
    }

    private static void Patch(string[] args)
    {
        if (args.Length != 3 || File.Exists(args[2])
            || Path.GetDirectoryName(Path.GetFullPath(args[0])) == Path.GetDirectoryName(Path.GetFullPath(args[2])))
            throw new ArgumentException("Usage: patch original.dll helper.dll new-directory/Assembly-CSharp.dll");

        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(Path.GetDirectoryName(Path.GetFullPath(args[0])));
        var options = new ReaderParameters { AssemblyResolver = resolver };
        using (var assembly = AssemblyDefinition.ReadAssembly(args[0], options))
        using (var helperAssembly = AssemblyDefinition.ReadAssembly(args[1], options))
        {
            var module = assembly.MainModule;
            var scene = module.Types.Single(t => t.Name == "giganticRaidBossScene");
            var callbacks = new Dictionary<MethodDefinition, bool>();
            foreach (var method in All(scene).SelectMany(t => t.Methods).Where(m => m.HasBody))
            {
                var instructions = method.Body.Instructions;
                var rpc = instructions.Select(i => i.Operand as MethodReference).SingleOrDefault(m => m != null
                    && m.DeclaringType.Name == "WebApiClient" && (m.Name == "getEventStatuses"
                    || m.Name == "entryGiganticRaidBoss" || m.Name == "getGiganticRaidBossInfo"));
                if (rpc == null)
                    continue;
                var callback = (MethodDefinition)instructions.Single(i => i.OpCode == OpCodes.Ldftn).Operand;
                if (callback.IsStatic || callback.DeclaringType != method.DeclaringType
                    || callback.Parameters.Count != 1 || callback.Parameters[0].ParameterType.MetadataType != MetadataType.Object
                    || callback.ReturnType.MetadataType != MetadataType.Void)
                    throw new InvalidDataException("Unexpected native callback: " + callback.FullName);
                callbacks.Add(callback, rpc.Name == "getEventStatuses");
            }
            if (callbacks.Count != 5 || callbacks.Values.Count(probe => probe) != 1)
                throw new InvalidDataException("Expected status, enrollment and three native battle-state callbacks");

            var unchanged = module.Types.SelectMany(All).SelectMany(t => t.Methods)
                .Where(m => !callbacks.ContainsKey(m)).ToDictionary(m => m.FullName, m => PatchDebugSurface.Fingerprint(m, false));
            var helper = PatchDebugSurface.ImportHelper(module, helperAssembly, "OniGiganticSceneExit");
            var consume = helper.Methods.Single(m => m.Name == "Consume");
            foreach (var entry in callbacks)
            {
                var callback = entry.Key;
                var il = callback.Body.GetILProcessor();
                var first = callback.Body.Instructions[0];
                il.InsertBefore(first, il.Create(OpCodes.Ldarg_0));
                if (callback.DeclaringType != scene)
                    il.InsertBefore(first, il.Create(OpCodes.Ldfld, callback.DeclaringType.Fields.Single(f => f.FieldType == scene)));
                il.InsertBefore(first, il.Create(OpCodes.Ldarg_1));
                il.InsertBefore(first, il.Create(entry.Value ? OpCodes.Ldc_I4_1 : OpCodes.Ldc_I4_0));
                il.InsertBefore(first, il.Create(OpCodes.Call, consume));
                il.InsertBefore(first, il.Create(OpCodes.Brfalse, first));
                il.InsertBefore(first, il.Create(OpCodes.Ret));
            }
            assembly.Write(args[2]);
            using (var verified = AssemblyDefinition.ReadAssembly(args[2], options))
            {
                var methods = verified.MainModule.Types.SelectMany(All).SelectMany(t => t.Methods).ToDictionary(m => m.FullName);
                foreach (var pair in unchanged)
                    if (PatchDebugSurface.Fingerprint(methods[pair.Key], false) != pair.Value)
                        throw new InvalidDataException("Unrelated method changed: " + pair.Key);
                foreach (var callback in callbacks.Keys)
                    if (!methods[callback.FullName].Body.Instructions.Any(i => i.OpCode == OpCodes.Call
                        && ((MethodReference)i.Operand).FullName == consume.FullName))
                        throw new InvalidDataException("Exit handler missing: " + callback.FullName);
            }
            Console.WriteLine("Patched five native scene callbacks; preserved " + unchanged.Count + " unrelated methods.");
        }
    }
}
