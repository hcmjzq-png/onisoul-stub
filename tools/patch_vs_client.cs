using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Globalization;
using System.Text;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchVsClient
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
        if (File.Exists(output)) throw new IOException("Choose a new output");
        var resolver = new DefaultAssemblyResolver(); resolver.AddSearchDirectory(Path.GetDirectoryName(original));
        using (var assembly = AssemblyDefinition.ReadAssembly(original, new ReaderParameters { AssemblyResolver = resolver }))
        {
            var module = assembly.MainModule;
            var types = module.Types.SelectMany(All).ToArray();
            if (types.Any(t => t.Name.StartsWith("OniVsIntent"))) throw new InvalidDataException("VS identity already installed");
            var wire = types.Single(t => t.FullName == "WebApiClient").Methods.Single(m => m.Name == "executeBattle");
            var bridge = types.Single(t => t.FullName == "BattleApiClient").Methods.Single(m => m.Name == "executeBattle");
            var trophy = types.Single(t => t.FullName == "WebApiClient").Methods.Single(m => m.Name == "receiveEventsTrophy");
            if (wire.Parameters.Count != 6 || bridge.Parameters.Count != 7 || trophy.Parameters.Count != 3) throw new InvalidDataException("Unexpected VS wrappers");
            var methods = types.SelectMany(t => t.Methods).Where(m => m.HasBody).ToArray();
            var senders = methods.Where(m => m != bridge && m.Body.Instructions.Any(i => IsCall(i, wire) || IsCall(i, bridge) || IsCall(i, trophy))).ToArray();
            if (senders.Length != 5) throw new InvalidDataException("Expected four VS senders and the native norm window");
            var bindings = senders.ToDictionary(m => m, m => methods.SelectMany(c => c.Body.Instructions
                .Where(i => i.OpCode == OpCodes.Ldftn && i.Operand is MethodReference && ((MethodReference)i.Operand).FullName == m.FullName)
                .Select(i => Tuple.Create(c, i))).Single());
            var sites = senders.ToDictionary(m => m, m => m.Body.Instructions.Single(i => IsCall(i, wire) || IsCall(i, bridge) || IsCall(i, trophy)));
            var bridgeSite = bridge.Body.Instructions.Single(i => IsCall(i, wire));
            var changed = new HashSet<string>(senders.Concat(bindings.Values.Select(b => b.Item1)).Concat(new[] { wire, bridge, trophy }).Select(Key));
            var untouched = types.SelectMany(t => t.Methods).Where(m => !changed.Contains(Key(m))).ToDictionary(m => m.FullName, Fingerprint);
            int n = 0;
            foreach (var sender in senders)
            {
                if (sender.IsStatic || sender.Parameters.Count != 1) throw new InvalidDataException("Unexpected VS sender");
                var owner = sender.DeclaringType;
                // Legacy Mono checks the declaring closure's visibility as
                // well as the method. A peer intent cannot call an internal
                // method declared inside a nested-private compiler closure.
                if (owner.IsNested)
                    owner.Attributes = (owner.Attributes & ~TypeAttributes.VisibilityMask) | TypeAttributes.NestedAssembly;
                var intent = new TypeDefinition("", "OniVsIntent" + n++, TypeAttributes.NotPublic | TypeAttributes.Sealed, module.TypeSystem.Object);
                module.Types.Add(intent);
                var target = new FieldDefinition("target", FieldAttributes.Private, owner);
                var identity = new FieldDefinition("operationId", FieldAttributes.Private, module.TypeSystem.String);
                intent.Fields.Add(target); intent.Fields.Add(identity);
                var ctor = new MethodDefinition(".ctor", MethodAttributes.Public | MethodAttributes.HideBySig | MethodAttributes.SpecialName | MethodAttributes.RTSpecialName, module.TypeSystem.Void);
                ctor.Parameters.Add(new ParameterDefinition("target", ParameterAttributes.None, owner)); intent.Methods.Add(ctor);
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
                invoke.Parameters.Add(new ParameterDefinition("sender", ParameterAttributes.None, sender.Parameters[0].ParameterType)); intent.Methods.Add(invoke);
                var operation = new ParameterDefinition("operationId", ParameterAttributes.None, module.TypeSystem.String);
                sender.Parameters.Add(operation);
                sender.Attributes = (sender.Attributes & ~MethodAttributes.MemberAccessMask) | MethodAttributes.Assembly;
                il = invoke.Body.GetILProcessor();
                foreach (var row in new[] { il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldfld, target), il.Create(OpCodes.Ldarg_1),
                    il.Create(OpCodes.Ldarg_0), il.Create(OpCodes.Ldfld, identity), il.Create(OpCodes.Call, sender), il.Create(OpCodes.Ret) }) il.Append(row);
                var binding = bindings[sender];
                binding.Item1.Body.GetILProcessor().InsertBefore(binding.Item2, Instruction.Create(OpCodes.Newobj, ctor));
                binding.Item2.Operand = invoke;
                sender.Body.GetILProcessor().InsertBefore(sites[sender], Instruction.Create(OpCodes.Ldarg, operation));
            }
            var bridgeOperation = new ParameterDefinition("operationId", ParameterAttributes.None, module.TypeSystem.String);
            bridge.Parameters.Add(bridgeOperation);
            bridge.Body.GetILProcessor().InsertBefore(bridgeSite, Instruction.Create(OpCodes.Ldarg, bridgeOperation));
            var wireOperation = new ParameterDefinition("operationId", ParameterAttributes.None, module.TypeSystem.String);
            wire.Parameters.Add(wireOperation);
            var key = wire.Body.Instructions.Single(i => i.OpCode == OpCodes.Ldstr && (string)i.Operand == "deckIndex");
            var add = key;
            while (!(add.Operand is MethodReference && ((MethodReference)add.Operand).Name == "Add")) add = add.Next;
            if (key.Previous.OpCode != OpCodes.Ldloc_2) throw new InvalidDataException("Unexpected VS request Hashtable");
            var insert = add.Next; var processor = wire.Body.GetILProcessor();
            foreach (var row in new[] { processor.Create(OpCodes.Ldloc_2), processor.Create(OpCodes.Ldstr, "operationId"),
                processor.Create(OpCodes.Ldarg, wireOperation), processor.Create(OpCodes.Callvirt, (MethodReference)add.Operand) }) processor.InsertBefore(insert, row);
            var trophyOperation = new ParameterDefinition("operationId", ParameterAttributes.None, module.TypeSystem.String);
            trophy.Parameters.Add(trophyOperation);
            key = trophy.Body.Instructions.Single(i => i.OpCode == OpCodes.Ldstr && (string)i.Operand == "category");
            if (key.Previous.OpCode != OpCodes.Ldloc_1) throw new InvalidDataException("Unexpected trophy request Hashtable");
            add = key;
            while (!(add.Operand is MethodReference && ((MethodReference)add.Operand).Name == "Add")) add = add.Next;
            insert = add.Next; processor = trophy.Body.GetILProcessor();
            foreach (var row in new[] { processor.Create(OpCodes.Ldloc_1), processor.Create(OpCodes.Ldstr, "operationId"),
                processor.Create(OpCodes.Ldarg, trophyOperation), processor.Create(OpCodes.Callvirt, (MethodReference)add.Operand) }) processor.InsertBefore(insert, row);
            assembly.Write(output);
            using (var verified = AssemblyDefinition.ReadAssembly(output, new ReaderParameters { AssemblyResolver = resolver }))
            {
                var loaded = verified.MainModule.Types.SelectMany(All).SelectMany(t => t.Methods).ToDictionary(m => m.FullName);
                foreach (var pair in untouched)
                    if (!loaded.ContainsKey(pair.Key) || Fingerprint(loaded[pair.Key]) != pair.Value) throw new InvalidDataException("Unrelated method changed: " + pair.Key);
            }
            return "Patched " + changed.Count + " VS intent/request methods; preserved " + untouched.Count + " other method bodies";
        }
    }
    private static bool IsCall(Instruction instruction, MethodDefinition method)
    {
        return instruction.Operand is MethodReference && ((MethodReference)instruction.Operand).FullName == method.FullName;
    }
}
