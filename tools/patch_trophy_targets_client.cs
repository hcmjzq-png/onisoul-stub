using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchTrophyTargetsClient
{
    private static IEnumerable<TypeDefinition> All(TypeDefinition type)
    {
        yield return type;
        foreach(var child in type.NestedTypes)foreach(var row in All(child))yield return row;
    }
    public static string Run(string input,string output,string references)
    {
        if(File.Exists(output))throw new IOException("Choose a new output");
        var resolver=new DefaultAssemblyResolver();resolver.AddSearchDirectory(Path.GetDirectoryName(input));resolver.AddSearchDirectory(references);
        var options=new ReaderParameters{AssemblyResolver=resolver};
        using(var a=AssemblyDefinition.ReadAssembly(input,options))
        {
            var module=a.MainModule;var types=module.Types.SelectMany(All).ToArray();
            var sync=types.Single(t=>t.FullName=="InboxResolveWorker").Methods.Single(m=>m.Name=="oniSyncInventory");
            if(!sync.IsAssembly||!sync.IsStatic)throw new InvalidDataException("Expected existing absolute inventory consumer");
            var callbacks=new List<MethodDefinition>();
            foreach(var owner in new[]{"RaidBossNorm","NormRewardWindow"})
            {
                var callback=types.Where(t=>t.FullName==owner||t.FullName.StartsWith(owner+"/",StringComparison.Ordinal)).SelectMany(t=>t.Methods)
                    .Single(m=>m.HasBody&&m.Body.Instructions.Any(i=>(i.Operand as MethodReference)?.FullName.Contains("RewardProcessor::processAll(")==true));
                if(callback.Parameters.Count!=1||callback.Parameters[0].ParameterType.FullName!="System.Object"||
                    callback.Body.Instructions.Any(i=>(i.Operand as MethodReference)?.FullName==sync.FullName))throw new InvalidDataException("Unexpected target callback baseline");
                callbacks.Add(callback);
            }
            var unchanged=types.SelectMany(t=>t.Methods).Except(callbacks).ToDictionary(m=>m.FullName,PatchMutationClient.Fingerprint);
            foreach(var callback in callbacks)
            {
                var call=callback.Body.Instructions.Single(i=>(i.Operand as MethodReference)?.FullName.Contains("RewardProcessor::processAll(")==true);
                var il=callback.Body.GetILProcessor();var next=call.Next;
                il.InsertBefore(next,il.Create(OpCodes.Ldarg_1));il.InsertBefore(next,il.Create(OpCodes.Call,sync));
            }
            a.Write(output);
            using(var verified=AssemblyDefinition.ReadAssembly(output,options))
            {
                var methods=verified.MainModule.Types.SelectMany(All).SelectMany(t=>t.Methods).ToDictionary(m=>m.FullName);
                foreach(var pair in unchanged)if(!methods.ContainsKey(pair.Key)||PatchMutationClient.Fingerprint(methods[pair.Key])!=pair.Value)throw new InvalidDataException("Unrelated method changed: "+pair.Key);
                foreach(var callback in callbacks)
                {
                    var rows=methods[callback.FullName].Body.Instructions;
                    var process=rows.Single(i=>(i.Operand as MethodReference)?.FullName.Contains("RewardProcessor::processAll(")==true);
                    if(process.Next.OpCode!=OpCodes.Ldarg_1||(process.Next.Next.Operand as MethodReference)?.FullName!=sync.FullName)throw new InvalidDataException("Target reconciliation must follow native reward deltas");
                }
            }
            return "Reconciled two native trophy callbacks after reward processing; preserved "+unchanged.Count+" method bodies";
        }
    }
}
