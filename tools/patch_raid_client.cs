using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Globalization;
using System.Text;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchRaidClient
{
    private static IEnumerable<TypeDefinition> All(TypeDefinition type)
    {
        yield return type;
        foreach (var child in type.NestedTypes)
            foreach (var item in All(child)) yield return item;
    }
    private static string Key(MethodDefinition method) { return method.DeclaringType.FullName + "::" + method.Name; }
    private static string Fingerprint(MethodDefinition method)
    {
        if (!method.HasBody) return "no body";
        var body = method.Body; var rows = body.Instructions; var text = new StringBuilder();
        text.Append(body.InitLocals).Append('|');
        foreach (var local in body.Variables) text.Append(local.VariableType.FullName).Append('|');
        foreach (var handler in body.ExceptionHandlers)
        {
            text.Append(handler.HandlerType).Append(':').Append(handler.CatchType == null ? "" : handler.CatchType.FullName);
            foreach (var anchor in new[] {handler.TryStart, handler.TryEnd, handler.HandlerStart, handler.HandlerEnd, handler.FilterStart})
                text.Append(':').Append(anchor == null ? -1 : rows.IndexOf(anchor));
            text.Append('|');
        }
        foreach (var row in rows)
        {
            text.Append(row.OpCode.Name).Append(':'); var value = row.Operand;
            if (value is Instruction) text.Append(rows.IndexOf((Instruction)value));
            else if (value is Instruction[]) foreach (var anchor in (Instruction[])value) text.Append(rows.IndexOf(anchor)).Append(',');
            else if (value is MemberReference) text.Append(((MemberReference)value).FullName);
            else if (value is VariableDefinition) text.Append(((VariableDefinition)value).Index);
            else if (value is ParameterDefinition) text.Append(((ParameterDefinition)value).Index);
            else if (value is float) text.Append(((float)value).ToString("R", CultureInfo.InvariantCulture));
            else if (value is double) text.Append(((double)value).ToString("R", CultureInfo.InvariantCulture));
            else text.Append(Convert.ToString(value, CultureInfo.InvariantCulture));
            text.Append('|');
        }
        return text.ToString();
    }
    public static string Run(string original, string output)
    {
        if (File.Exists(output)) throw new IOException("Refusing to overwrite output");
        var resolver = new DefaultAssemblyResolver(); resolver.AddSearchDirectory(Path.GetDirectoryName(original));
        using (var assembly = AssemblyDefinition.ReadAssembly(original, new ReaderParameters { AssemblyResolver = resolver }))
        {
            if (assembly.Name.HasPublicKey) throw new InvalidDataException("Signed assembly unsupported");
            var module = assembly.MainModule;
            var types = module.Types.SelectMany(All).ToArray();
            if (types.Any(t => t.Name == "OniRaidTrophyIntent")) throw new InvalidDataException("Raid identity already installed");
            var wrapper = types.Single(t => t.FullName == "WebApiClient").Methods.Single(m => m.Name == "receiveTrophyRaidBoss");
            var owner = types.Single(t => t.FullName == "RaidBossNorm");
            var click = owner.Methods.Single(m => m.Name == "receiveNorm");
            var senders = types.SelectMany(t => t.Methods).Where(m => m.HasBody && m.Body.Instructions.Any(i =>
                i.Operand is MethodReference && ((MethodReference)i.Operand).FullName == wrapper.FullName)).ToArray();
            if (wrapper.Parameters.Count != 2 || senders.Length != 1 || senders[0].DeclaringType != owner)
                throw new InvalidDataException("Unexpected raid wrapper/closure");
            var sender = senders[0];
            var bind = click.Body.Instructions.Single(i => i.OpCode == OpCodes.Ldftn && ((MethodReference)i.Operand).FullName == sender.FullName);
            if (bind.Previous.OpCode != OpCodes.Ldarg_0 || sender.Parameters.Count != 1)
                throw new InvalidDataException("Unexpected raid reliable delegate binding");
            var changed = new HashSet<string>(new[] { Key(wrapper), Key(sender), Key(click) });
            var untouched = types.SelectMany(t => t.Methods).Where(m => !changed.Contains(Key(m)))
                .ToDictionary(m => m.FullName, Fingerprint);
            var intent = new TypeDefinition("", "OniRaidTrophyIntent", TypeAttributes.NotPublic | TypeAttributes.Sealed,
                module.TypeSystem.Object);
            module.Types.Add(intent);
            var target = new FieldDefinition("target", FieldAttributes.Private, owner);
            var identity = new FieldDefinition("operationId", FieldAttributes.Private, module.TypeSystem.String);
            intent.Fields.Add(target); intent.Fields.Add(identity);
            var ctor = new MethodDefinition(".ctor", MethodAttributes.Public | MethodAttributes.HideBySig
                | MethodAttributes.SpecialName | MethodAttributes.RTSpecialName, module.TypeSystem.Void);
            ctor.Parameters.Add(new ParameterDefinition("target", ParameterAttributes.None, owner));
            intent.Methods.Add(ctor);
            var guid = new TypeReference("System", "Guid", module, module.TypeSystem.CoreLibrary, true);
            var newGuid = new MethodReference("NewGuid", guid, guid) { HasThis = false };
            var toString = new MethodReference("ToString", module.TypeSystem.String, module.TypeSystem.Object) { HasThis = true };
            var objectCtor = new MethodReference(".ctor", module.TypeSystem.Void, module.TypeSystem.Object) { HasThis = true };
            var il = ctor.Body.GetILProcessor();
            foreach (var row in new[] { il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Call, objectCtor),
                il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldarg_1), il.Create(OpCodes.Stfld, target),
                il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Call, newGuid), il.Create(OpCodes.Box, guid),
                il.Create(OpCodes.Callvirt, toString), il.Create(OpCodes.Stfld, identity), il.Create(OpCodes.Ret) }) il.Append(row);
            var invoke = new MethodDefinition("Invoke", MethodAttributes.Public | MethodAttributes.HideBySig, module.TypeSystem.Void);
            invoke.Parameters.Add(new ParameterDefinition("sender", ParameterAttributes.None, sender.Parameters[0].ParameterType));
            intent.Methods.Add(invoke);
            sender.Parameters.Add(new ParameterDefinition("operationId", ParameterAttributes.None, module.TypeSystem.String));
            sender.Attributes = (sender.Attributes & ~MethodAttributes.MemberAccessMask) | MethodAttributes.Assembly;
            il = invoke.Body.GetILProcessor();
            foreach (var row in new[] { il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldfld, target),
                il.Create(OpCodes.Ldarg_1), il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldfld, identity),
                il.Create(OpCodes.Call, sender), il.Create(OpCodes.Ret) }) il.Append(row);
            click.Body.GetILProcessor().InsertBefore(bind, Instruction.Create(OpCodes.Newobj, ctor));
            bind.Operand = invoke;
            var site = sender.Body.Instructions.Single(i => i.Operand is MethodReference && ((MethodReference)i.Operand).FullName == wrapper.FullName);
            sender.Body.GetILProcessor().InsertBefore(site, Instruction.Create(OpCodes.Ldarg_2));
            var param = new ParameterDefinition("operationId", ParameterAttributes.None, module.TypeSystem.String);
            wrapper.Parameters.Add(param);
            var category = wrapper.Body.Instructions.Single(i => i.OpCode == OpCodes.Ldstr && (string)i.Operand == "category");
            var add = category;
            while (!(add.Operand is MethodReference && ((MethodReference)add.Operand).Name == "Add")) add = add.Next;
            if (wrapper.Body.Variables.Count != 2 || category.Previous.OpCode != OpCodes.Ldloc_1)
                throw new InvalidDataException("Unexpected raid request Hashtable");
            il = wrapper.Body.GetILProcessor(); var anchor = add.Next;
            foreach (var row in new[] { il.Create(OpCodes.Ldloc_1), il.Create(OpCodes.Ldstr, "operationId"),
                il.Create(OpCodes.Ldarg, param), il.Create(OpCodes.Callvirt, (MethodReference)add.Operand) }) il.InsertBefore(anchor, row);
            assembly.Write(output);
            using (var verified = AssemblyDefinition.ReadAssembly(output, new ReaderParameters { AssemblyResolver = resolver }))
            {
                var loaded = verified.MainModule.Types.SelectMany(All).SelectMany(t => t.Methods).ToDictionary(m => m.FullName);
                foreach (var pair in untouched)
                    if (!loaded.ContainsKey(pair.Key) || Fingerprint(loaded[pair.Key]) != pair.Value)
                        throw new InvalidDataException("Unrelated method changed: " + pair.Key);
            }
            return "Patched three raid intent/request methods; preserved " + untouched.Count + " other method bodies";
        }
    }
}
