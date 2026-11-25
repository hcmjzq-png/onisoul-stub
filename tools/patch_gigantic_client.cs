using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchGiganticClient
{
    private static IEnumerable<TypeDefinition> All(TypeDefinition type)
    { yield return type;foreach(var child in type.NestedTypes)foreach(var row in All(child))yield return row; }
    public static string Run(string input,string output,string references,string helperPath)
    {
        if(File.Exists(output))throw new IOException("Choose a new output");
        var resolver=new DefaultAssemblyResolver();resolver.AddSearchDirectory(Path.GetDirectoryName(input));resolver.AddSearchDirectory(references);
        var options=new ReaderParameters{AssemblyResolver=resolver};
        using(var a=AssemblyDefinition.ReadAssembly(input,options))
        {
            var module=a.MainModule;var types=module.Types.SelectMany(All).ToDictionary(t=>t.FullName);
            if(types.ContainsKey("OniGiganticCompat"))throw new InvalidDataException("Giant helper already installed");
            var http=types["WebApiClient"].Methods.Single(m=>m.Name=="httpCall");
            var global=types["ClockTimer"].Methods.Single(m=>m.Name=="OnGUI");
            var click=types["PoliticButton"].Methods.Single(m=>m.Name=="goGiganticRaidBoss");
            var scene=types["StreamingSceneChanger"].Methods.Single(m=>m.Name=="processForce");
            if(http.Parameters.Count!=4 || scene.Parameters.Count!=3 || click.Parameters.Count!=0)
                throw new InvalidDataException("Unexpected giant client baseline");
            foreach(var name in new[]{"requestPhase","buildingId","battlePoint"})
                if(!types["BattleGiganticRaidBossCache"].Properties.Any(p=>p.Name==name && p.SetMethod!=null))
                    throw new InvalidDataException("Missing giant cache property: "+name);
            var changed=new[]{http,global,click,scene};
            var unchanged=types.Values.SelectMany(t=>t.Methods).Except(changed).ToDictionary(m=>m.FullName,PatchMutationClient.Fingerprint);
            using(var addition=AssemblyDefinition.ReadAssembly(helperPath,options))
            {
                var helper=PatchDebugSurface.ImportHelper(module,addition,"OniGiganticCompat");
                var il=global.Body.GetILProcessor();il.InsertBefore(global.Body.Instructions[0],il.Create(OpCodes.Call,helper.Methods.Single(m=>m.Name=="Install")));
                il=http.Body.GetILProcessor();var first=http.Body.Instructions[0];
                il.InsertBefore(first,il.Create(OpCodes.Ldarg_1));il.InsertBefore(first,il.Create(OpCodes.Ldarg_2));
                il.InsertBefore(first,il.Create(OpCodes.Call,helper.Methods.Single(m=>m.Name=="Prepare")));
                il=click.Body.GetILProcessor();first=click.Body.Instructions[0];
                il.InsertBefore(first,il.Create(OpCodes.Call,helper.Methods.Single(m=>m.Name=="OpenFromTown")));
                il.InsertBefore(first,il.Create(OpCodes.Brfalse,first));il.InsertBefore(first,il.Create(OpCodes.Ret));
                il=scene.Body.GetILProcessor();first=scene.Body.Instructions[0];
                il.InsertBefore(first,il.Create(OpCodes.Ldarg_1));
                il.InsertBefore(first,il.Create(OpCodes.Call,helper.Methods.Single(m=>m.Name=="InterceptScene")));
                il.InsertBefore(first,il.Create(OpCodes.Brfalse,first));il.InsertBefore(first,il.Create(OpCodes.Ret));
            }
            a.Write(output);
            using(var read=AssemblyDefinition.ReadAssembly(output,options))
            {
                var methods=read.MainModule.Types.SelectMany(All).SelectMany(t=>t.Methods).ToDictionary(m=>m.FullName);
                foreach(var pair in unchanged)if(!methods.ContainsKey(pair.Key)||PatchMutationClient.Fingerprint(methods[pair.Key])!=pair.Value)
                    throw new InvalidDataException("Unrelated method changed: "+pair.Key);
            }
            return "Installed automatic native giant town icon polling, click/return COMPAT and pre-retry intent; preserved "+unchanged.Count+" unrelated methods";
        }
    }
}
