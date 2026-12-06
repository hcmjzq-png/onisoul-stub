using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchOnikujiIcons
{
    private static IEnumerable<TypeDefinition> Types(TypeDefinition type)
    {
        yield return type;
        foreach (var nested in type.NestedTypes.SelectMany(Types)) yield return nested;
    }

    private static MethodReference Component(MethodReference getter, TypeReference component)
    {
        var method = new GenericInstanceMethod(getter);
        method.GenericArguments.Add(component);
        return method;
    }

    private static void IfPresent(ILProcessor il, Instruction end, FieldDefinition icon,
                                  MethodReference getter, MethodReference notNull, VariableDefinition component,
                                  MethodReference setter, OpCode value)
    {
        var skip = il.Create(OpCodes.Nop);
        foreach (var instruction in new[] {
            il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldfld, icon),
            il.Create(OpCodes.Callvirt, Component(getter, component.VariableType)), il.Create(OpCodes.Stloc, component),
            il.Create(OpCodes.Ldloc, component), il.Create(OpCodes.Ldnull), il.Create(OpCodes.Call, notNull),
            il.Create(OpCodes.Brfalse, skip), il.Create(OpCodes.Ldloc, component),
            il.Create(value), il.Create(OpCodes.Callvirt, setter), skip
        }) il.InsertBefore(end, instruction);
    }

    private static Instruction FindCall(MethodDefinition method, string owner, string name)
    {
        return method.Body.Instructions.Single(i => {
            var call = i.Operand as MethodReference;
            return call != null && call.DeclaringType.FullName == owner && call.Name == name;
        });
    }

    private static MethodDefinition Patch(MethodDefinition method, FieldDefinition icon, MethodDefinition clear,
                                          MethodReference getter, MethodReference notNull, TypeReference mesh,
                                          TypeReference sprite, MethodReference meshEnabled, MethodReference spriteEnabled,
                                          MethodReference sharedMaterial, string originalCallback)
    {
        var add = FindCall(method, "UnityEngine.GameObject", "AddComponent");
        var addLoader = (GenericInstanceMethod)add.Operand;
        var load = FindCall(method, clear.DeclaringType.FullName, "load");
        var callback = method.Body.Instructions.Single(i => i.OpCode == OpCodes.Ldftn);
        var stock = (MethodReference)callback.Operand;
        if (add.OpCode != OpCodes.Callvirt || add.Previous.Operand != icon ||
            addLoader.GenericArguments.Single().FullName != clear.DeclaringType.FullName ||
            stock.DeclaringType != icon.DeclaringType || stock.Name != originalCallback ||
            callback.Next.OpCode != OpCodes.Newobj || callback.Next.Next != load || load.OpCode != OpCodes.Callvirt ||
            !load.Operand.ToString().EndsWith("::load(System.String,System.String,AsyncLoadSprite/Callback)"))
            throw new InvalidDataException("Unexpected native prize load in " + method.FullName);

        // Keep the icon object on the stack until either the existing loader or
        // a newly added one is selected. Clear cancels stale async work on reuse.
        var il = method.Body.GetILProcessor();
        var loader = new VariableDefinition(clear.DeclaringType);
        var renderer = new VariableDefinition(mesh);
        method.Body.Variables.Add(loader);
        method.Body.Variables.Add(renderer);
        var existing = il.Create(OpCodes.Pop);
        var selected = il.Create(OpCodes.Ldloc, loader);
        var continueLoad = add.Next;
        foreach (var instruction in new[] {
            il.Create(OpCodes.Dup), il.Create(OpCodes.Callvirt, Component(getter, clear.DeclaringType)),
            il.Create(OpCodes.Stloc, loader), il.Create(OpCodes.Ldloc, loader), il.Create(OpCodes.Ldnull),
            il.Create(OpCodes.Call, notNull), il.Create(OpCodes.Brtrue, existing)
        }) il.InsertBefore(add, instruction);
        foreach (var instruction in new[] {
            il.Create(OpCodes.Stloc, loader), il.Create(OpCodes.Br, selected), existing, selected,
            il.Create(OpCodes.Dup), il.Create(OpCodes.Callvirt, clear)
        }) il.InsertBefore(continueLoad, instruction);
        IfPresent(il, continueLoad, icon, getter, notNull, renderer, sharedMaterial, OpCodes.Ldnull);

        // clear() hides both components. Restore visibility only after the
        // original callback adjusts the newly loaded texture's UV and size.
        var completion = new MethodDefinition("<setPrize>__visibility_v2_" + method.Parameters[0].ParameterType.Name,
            MethodAttributes.Private | MethodAttributes.HideBySig, method.Module.TypeSystem.Void);
        icon.DeclaringType.Methods.Add(completion);
        completion.Body.InitLocals = true;
        var completionRenderer = new VariableDefinition(mesh);
        var completionSprite = new VariableDefinition(sprite);
        completion.Body.Variables.Add(completionRenderer);
        completion.Body.Variables.Add(completionSprite);
        il = completion.Body.GetILProcessor();
        il.Append(il.Create(OpCodes.Ldarg_0));
        il.Append(il.Create(OpCodes.Call, stock));
        var end = il.Create(OpCodes.Ret);
        il.Append(end);
        IfPresent(il, end, icon, getter, notNull, completionRenderer, meshEnabled, OpCodes.Ldc_I4_1);
        IfPresent(il, end, icon, getter, notNull, completionSprite, spriteEnabled, OpCodes.Ldc_I4_1);
        callback.Operand = completion;
        return completion;
    }

    public static string[] Run(string original, string output)
    {
        if (File.Exists(output)) throw new IOException("Refusing to overwrite output");
        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(Path.GetDirectoryName(original));
        var parameters = new ReaderParameters { AssemblyResolver = resolver };
        using (var assembly = AssemblyDefinition.ReadAssembly(original, parameters))
        {
            var module = assembly.MainModule;
            var prizes = module.GetType("OnikujiResultPrizeObj");
            var icon = prizes.Fields.Single(f => f.Name == "iconObj_");
            var clear = module.GetType("AsyncLoadSprite").Methods.Single(m => m.Name == "clear" && !m.HasParameters);
            var getter = module.ImportReference(icon.FieldType.Resolve().Methods.Single(m =>
                m.Name == "GetComponent" && m.HasGenericParameters && !m.HasParameters));
            var components = clear.Body.Instructions.Select(i => i.Operand as GenericInstanceMethod)
                .Where(m => m != null && m.Name == "GetComponent").Select(m => m.GenericArguments.Single()).ToArray();
            var mesh = components.Single(t => t.FullName == "UnityEngine.MeshRenderer");
            var sprite = components.Single(t => t.FullName == "SimpleSprite");
            var meshEnabled = (MethodReference)FindCall(clear, "UnityEngine.Renderer", "set_enabled").Operand;
            var spriteEnabled = (MethodReference)FindCall(clear, "UnityEngine.Behaviour", "set_enabled").Operand;
            var renderer = meshEnabled.DeclaringType.Resolve();
            var material = module.ImportReference(renderer.Methods.Single(m => m.Name == "set_sharedMaterial"));
            var unityObject = renderer.BaseType.Resolve().BaseType.Resolve();
            if (unityObject.FullName != "UnityEngine.Object") throw new InvalidDataException("Unexpected renderer ancestry");
            var notNull = module.ImportReference(unityObject.Methods.Single(m => m.Name == "op_Inequality"));
            var originalTypes = module.Types.SelectMany(Types).ToArray();
            var references = module.AssemblyReferences.Select(r => r.FullName).ToArray();
            var changed = new[] {"PrizeData", "CharaData"}.Select(name => prizes.Methods.Single(m =>
                m.Name == "setPrize" && m.Parameters.Count == 1 &&
                m.Parameters[0].ParameterType.FullName == "onikujiWork/" + name)).ToArray();
            var originalBodies = originalTypes.SelectMany(t => t.Methods)
                .ToDictionary(m => m.FullName, ClientIlSupport.Fingerprint);
            var added = changed.Select((m, i) => Patch(m, icon, clear, getter, notNull, mesh, sprite,
                meshEnabled, spriteEnabled, material, i == 0 ? "<setPrize>m__970" : "<setPrize>m__971")).ToArray();
            assembly.Write(output);
            using (var verified = AssemblyDefinition.ReadAssembly(output, parameters))
            {
                var updated = verified.MainModule.Types.SelectMany(Types).ToArray();
                var methods = updated.SelectMany(t => t.Methods).ToDictionary(m => m.FullName);
                if (!references.SequenceEqual(verified.MainModule.AssemblyReferences.Select(r => r.FullName)) ||
                    !originalTypes.Select(t => t.FullName).SequenceEqual(updated.Select(t => t.FullName)) ||
                    !originalTypes.SelectMany(t => t.Fields).Select(f => f.FullName).SequenceEqual(
                        updated.SelectMany(t => t.Fields).Select(f => f.FullName)) ||
                    !new HashSet<string>(methods.Keys.Except(originalBodies.Keys)).SetEquals(added.Select(m => m.FullName)) ||
                    originalBodies.Keys.Except(methods.Keys).Any())
                    throw new InvalidDataException("Unexpected assembly metadata change");
                var actual = originalBodies.Where(pair => ClientIlSupport.Fingerprint(methods[pair.Key]) != pair.Value);
                if (!new HashSet<string>(actual.Select(pair => pair.Key)).SetEquals(changed.Select(m => m.FullName)))
                    throw new InvalidDataException("Unexpected original method changes");
                return changed.Concat(added).Select(m => methods[m.FullName].MetadataToken.ToUInt32().ToString("X8")).ToArray();
            }
        }
    }
}
