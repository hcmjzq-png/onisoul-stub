using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Globalization;
using System.Text;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchCollectionClient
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
            var module = assembly.MainModule; var types = module.Types.SelectMany(All).ToDictionary(t => t.FullName);
            var closure = types["mypageCollectionWork/<execReward>c__AnonStorey3F2"];
            var wrapper = types["WebApiClient"];
            var calls = new[] { "getJewelSeriesReward", "getArtifactSeriesReward" };
            var methods = calls.Select(name => wrapper.Methods.Single(m => m.Name == name)).ToArray();
            if (methods.Any(m => m.Parameters.Count != 2 || m.Parameters[0].ParameterType.FullName != "System.String"))
                throw new InvalidDataException("Unexpected collection wrapper signature");
            var constructor = closure.Methods.Single(m => m.Name == ".ctor");
            var senders = new[] { "<>m__841", "<>m__842" }.Select(name => closure.Methods.Single(m => m.Name == name)).ToArray();
            var changed = new HashSet<string>(methods.Concat(senders).Concat(new[] { constructor }).Select(Key));
            var untouched = types.Values.SelectMany(t => t.Methods).Where(m => !changed.Contains(Key(m)))
                .ToDictionary(m => m.FullName, Fingerprint);
            if (closure.Fields.Any(f => f.Name == "oniCollectionOperationId"))
                throw new InvalidDataException("Collection identity already installed");
            var identity = new FieldDefinition("oniCollectionOperationId", FieldAttributes.Private, module.TypeSystem.String);
            closure.Fields.Add(identity);
            var guid = new TypeReference("System", "Guid", module, module.TypeSystem.CoreLibrary, true);
            var newGuid = new MethodReference("NewGuid", guid, guid) { HasThis = false };
            var toString = new MethodReference("ToString", module.TypeSystem.String, module.TypeSystem.Object) { HasThis = true };
            var end = constructor.Body.Instructions.Single(i => i.OpCode == OpCodes.Ret);
            if (constructor.Body.Instructions.Count != 3) throw new InvalidDataException("Unexpected closure constructor");
            var il = constructor.Body.GetILProcessor();
            foreach (var item in new[] { il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Call, newGuid),
                il.Create(OpCodes.Box, guid), il.Create(OpCodes.Callvirt, toString), il.Create(OpCodes.Stfld, identity) })
                il.InsertBefore(end, item);
            for (int index = 0; index < methods.Length; index++)
            {
                var method = methods[index]; var sender = senders[index];
                var sites = types.Values.SelectMany(t => t.Methods).Where(m => m.HasBody)
                    .SelectMany(m => m.Body.Instructions.Where(i => i.Operand is MethodReference
                        && ((MethodReference)i.Operand).FullName == method.FullName).Select(i => new { Method = m, Instruction = i })).ToArray();
                if (sites.Length != 1 || sites[0].Method != sender) throw new InvalidDataException("Unexpected wrapper callers");
                var parameter = new ParameterDefinition("operationId", ParameterAttributes.None, module.TypeSystem.String);
                method.Parameters.Add(parameter);
                var body = method.Body; var add = body.Instructions.Single(i => i.OpCode == OpCodes.Ldstr && (string)i.Operand == "seriesId");
                var insertion = add;
                while (!(insertion.Operand is MethodReference && ((MethodReference)insertion.Operand).Name == "Add")) insertion = insertion.Next;
                var addReference = (MethodReference)insertion.Operand; var anchor = insertion.Next;
                if (body.Variables.Count != 2 || body.Variables[1].VariableType.FullName != "System.Collections.Hashtable"
                    || add.Previous.OpCode != OpCodes.Ldloc_1)
                    throw new InvalidDataException("Unexpected request Hashtable");
                il = body.GetILProcessor();
                foreach (var item in new[] { il.Create(OpCodes.Ldloc, body.Variables[1]), il.Create(OpCodes.Ldstr, "operationId"),
                    il.Create(OpCodes.Ldarg, parameter), il.Create(OpCodes.Callvirt, addReference) }) il.InsertBefore(anchor, item);
                il = sender.Body.GetILProcessor();
                il.InsertBefore(sites[0].Instruction, il.Create(OpCodes.Ldarg_0));
                il.InsertBefore(sites[0].Instruction, il.Create(OpCodes.Ldfld, identity));
            }
            assembly.Write(output);
            using (var verified = AssemblyDefinition.ReadAssembly(output, new ReaderParameters { AssemblyResolver = resolver }))
            {
                var loaded = verified.MainModule.Types.SelectMany(All).SelectMany(t => t.Methods).ToDictionary(m => m.FullName);
                foreach (var pair in untouched)
                    if (!loaded.ContainsKey(pair.Key) || Fingerprint(loaded[pair.Key]) != pair.Value)
                        throw new InvalidDataException("Unrelated method changed: " + pair.Key);
            }
            return "Patched five collection intent/request methods; preserved " + untouched.Count + " other method bodies";
        }
    }
}
