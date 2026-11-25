using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchTrophyClient
{
    // Execute the emitted request builder against a core-library-only capture
    // method. This catches null locals / wrong argument slots before Unity.
    private static void VerifyRequest(string path,ReaderParameters options)
    {
        using(var probe=AssemblyDefinition.ReadAssembly(path,options))
        {
            var module=probe.MainModule;var client=module.Types.Single(t=>t.Name=="WebApiClient");
            var wrapper=client.Methods.Single(m=>m.Name=="completeTrophy");var send=client.Methods.Single(m=>m.Name=="httpCall");
            var responder=wrapper.Parameters[1].ParameterType.Resolve();
            if(send.ReturnType.FullName!="System.Void")throw new InvalidDataException("Unexpected send return type");
            foreach(var type in module.Types.ToArray())if(type!=client&&type!=responder&&type.Name!="<Module>")module.Types.Remove(type);
            foreach(var type in client.NestedTypes.ToArray())if(type!=responder&&type.Name!="ResponseFormat")client.NestedTypes.Remove(type);
            foreach(var method in client.Methods.ToArray())if(method!=wrapper&&method!=send)client.Methods.Remove(method);
            foreach(var field in client.Fields.ToArray())if(field.Name!="token_")client.Fields.Remove(field);
            client.Properties.Clear();client.Events.Clear();client.Interfaces.Clear();client.CustomAttributes.Clear();
            probe.CustomAttributes.Clear();module.CustomAttributes.Clear();client.BaseType=module.TypeSystem.Object;
            probe.Name.Name="OniTrophyRequestProbe"+Guid.NewGuid().ToString("N");
            var capture=new FieldDefinition("Captured",FieldAttributes.Public|FieldAttributes.Static,wrapper.Body.Variables[1].VariableType);client.Fields.Add(capture);
            send.Body=new MethodBody(send);var il=send.Body.GetILProcessor();il.Emit(OpCodes.Ldarg_2);il.Emit(OpCodes.Stsfld,capture);il.Emit(OpCodes.Ret);
            var ctor=new MethodDefinition(".ctor",MethodAttributes.Public|MethodAttributes.SpecialName|MethodAttributes.RTSpecialName|MethodAttributes.HideBySig,module.TypeSystem.Void){HasThis=true};client.Methods.Add(ctor);
            il=ctor.Body.GetILProcessor();il.Emit(OpCodes.Ldarg_0);il.Emit(OpCodes.Call,module.ImportReference(module.TypeSystem.Object.Resolve().Methods.Single(m=>m.IsConstructor&&m.Parameters.Count==0)));il.Emit(OpCodes.Ret);
            using(var memory=new MemoryStream())
            {
                probe.Write(memory);var type=System.Reflection.Assembly.Load(memory.ToArray()).GetType("WebApiClient",true);var instance=Activator.CreateInstance(type);
                type.GetField("token_",System.Reflection.BindingFlags.Instance|System.Reflection.BindingFlags.NonPublic|System.Reflection.BindingFlags.Public).SetValue(instance,"probe-token");
                var method=type.GetMethod("completeTrophy");method.Invoke(instance,new object[]{"playerLevel",null,"playerLevel_002",new string('c',32)});
                var first=(System.Collections.Hashtable)type.GetField("Captured").GetValue(null);
                if(first.Count!=5||(string)first["access"]!="mypage"||(string)first["token"]!="probe-token"||(string)first["category"]!="playerLevel"||(string)first["tierId"]!="playerLevel_002"||(string)first["operationId"]!=new string('c',32))throw new InvalidDataException("Emitted trophy request differs");
                method.Invoke(instance,new object[]{"playerLevel",null,"playerLevel_003",new string('d',32)});
                var second=(System.Collections.Hashtable)type.GetField("Captured").GetValue(null);
                if(Object.ReferenceEquals(first,second)||(string)first["tierId"]!="playerLevel_002"||(string)second["tierId"]!="playerLevel_003"||(string)second["operationId"]!=new string('d',32))throw new InvalidDataException("Trophy request objects leaked between windows");
            }
        }
    }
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
            var module=a.MainModule;var types=module.Types.SelectMany(All).ToDictionary(t=>t.FullName);
            var owner=types["mypageTrophyReward"];var load=owner.Methods.Single(m=>m.Name=="load");
            var wrapper=types["WebApiClient"].Methods.Single(m=>m.Name=="completeTrophy");
            if(wrapper.Parameters.Count!=2 || owner.Fields.Any(f=>f.Name=="oniTrophyOperationId"))throw new InvalidDataException("Unexpected trophy baseline");
            var callers=types.Values.SelectMany(t=>t.Methods).Where(m=>m.HasBody).SelectMany(m=>m.Body.Instructions
                .Where(i=>(i.Operand as MethodReference)?.FullName==wrapper.FullName).Select(i=>new{Method=m,Call=i})).ToArray();
            if(callers.Length!=1)throw new InvalidDataException("Unexpected trophy callers");
            var sender=callers[0].Method;var parent=sender.DeclaringType.Fields.Single(f=>f.FieldType.FullName==owner.FullName);
            var callback=sender.DeclaringType.Methods.Single(m=>m.HasBody&&m.Body.Instructions.Any(i=>(i.Operand as string)=="toInBox"));
            var sync=types["InboxResolveWorker"].Methods.Single(m=>m.Name=="oniSyncInventory");
            var changed=new[]{load,wrapper,sender,callback};
            var unchanged=types.Values.SelectMany(t=>t.Methods).Except(changed).ToDictionary(m=>m.FullName,PatchMutationClient.Fingerprint);
            // Reuse the already verified inventory consumer after native deltas.
            sync.Attributes=(sync.Attributes&~MethodAttributes.MemberAccessMask)|MethodAttributes.Assembly;
            var identity=new FieldDefinition("oniTrophyOperationId",FieldAttributes.Private,module.TypeSystem.String);owner.Fields.Add(identity);
            var guid=new TypeReference("System","Guid",module,module.TypeSystem.CoreLibrary,true);
            var newGuid=new MethodReference("NewGuid",guid,guid){HasThis=false};
            var format=new MethodReference("ToString",module.TypeSystem.String,guid){HasThis=true};format.Parameters.Add(new ParameterDefinition(module.TypeSystem.String));
            var value=new VariableDefinition(guid);load.Body.Variables.Add(value);load.Body.InitLocals=true;
            var il=load.Body.GetILProcessor();var first=load.Body.Instructions[0];
            foreach(var i in new[]{il.Create(OpCodes.Call,newGuid),il.Create(OpCodes.Stloc,value),il.Create(OpCodes.Ldarg_0),
                il.Create(OpCodes.Ldloca,value),il.Create(OpCodes.Ldstr,"N"),il.Create(OpCodes.Call,format),il.Create(OpCodes.Stfld,identity)})il.InsertBefore(first,i);
            var table=wrapper.Body.Variables[1].VariableType;
            if(table.FullName!="System.Collections.Hashtable")throw new InvalidDataException("Unexpected request table");
            var addSite=wrapper.Body.Instructions.Single(i=>(i.Operand as string)=="category");
            // The constructed request is local 1. Local 0 is its later alias,
            // assigned only after the native category Add; it is still null here.
            if(wrapper.Body.Variables.Count!=2||addSite.Previous.OpCode!=OpCodes.Ldloc_1)throw new InvalidDataException("Unexpected category receiver");
            while((addSite.Operand as MethodReference)?.Name!="Add")addSite=addSite.Next;
            var add=(MethodReference)addSite.Operand;var anchor=addSite.Next;
            foreach(var name in new[]{"tierId","operationId"})
            {
                var parameter=new ParameterDefinition(name,ParameterAttributes.None,module.TypeSystem.String);wrapper.Parameters.Add(parameter);
                il=wrapper.Body.GetILProcessor();
                foreach(var i in new[]{il.Create(OpCodes.Ldloc,wrapper.Body.Variables[1]),il.Create(OpCodes.Ldstr,name),il.Create(OpCodes.Ldarg,parameter),il.Create(OpCodes.Callvirt,add)})il.InsertBefore(anchor,i);
            }
            il=sender.Body.GetILProcessor();
            foreach(var field in new[]{owner.Fields.Single(f=>f.Name=="id_"),identity})
                foreach(var i in new[]{il.Create(OpCodes.Ldarg_0),il.Create(OpCodes.Ldfld,parent),il.Create(OpCodes.Ldfld,field)})il.InsertBefore(callers[0].Call,i);
            callers[0].Call.Operand=wrapper;

            var reconcile=new MethodDefinition("oniTrophySync",MethodAttributes.Private,module.TypeSystem.Void){HasThis=true};
            reconcile.Parameters.Add(new ParameterDefinition(module.TypeSystem.Object));owner.Methods.Add(reconcile);
            var title=owner.Fields.Single(f=>f.Name=="text_");var inbox=owner.Fields.Single(f=>f.Name=="toInbox_");
            var titleType=title.FieldType.Resolve();
            var getTitle=module.ImportReference(titleType.Methods.Single(m=>m.Name=="get_Text"));
            var setTitle=module.ImportReference(titleType.Methods.Single(m=>m.Name=="set_Text"));
            var count=module.ImportReference(table.Resolve().Methods.Single(m=>m.Name=="get_Count"));
            var concat=module.ImportReference(module.TypeSystem.String.Resolve().Methods.Single(m=>m.Name=="Concat"&&m.Parameters.Count==2&&m.Parameters.All(p=>p.ParameterType.FullName=="System.String")));
            il=reconcile.Body.GetILProcessor();var end=il.Create(OpCodes.Ret);
            il.Emit(OpCodes.Ldarg_1);il.Emit(OpCodes.Call,sync);
            il.Emit(OpCodes.Ldarg_0);il.Emit(OpCodes.Ldfld,inbox);il.Emit(OpCodes.Brfalse,end);
            il.Emit(OpCodes.Ldarg_0);il.Emit(OpCodes.Ldfld,inbox);il.Emit(OpCodes.Callvirt,count);il.Emit(OpCodes.Brfalse,end);
            il.Emit(OpCodes.Ldarg_0);il.Emit(OpCodes.Ldfld,title);
            il.Emit(OpCodes.Ldarg_0);il.Emit(OpCodes.Ldfld,title);il.Emit(OpCodes.Callvirt,getTitle);
            il.Emit(OpCodes.Ldstr,"（奖励已转入收件箱）");il.Emit(OpCodes.Call,concat);il.Emit(OpCodes.Callvirt,setTitle);il.Append(end);
            var updated=callback.Body.Instructions.Single(i=>(i.Operand as MethodReference)?.Name=="update"&&((MethodReference)i.Operand).DeclaringType.FullName==owner.FullName);
            il=callback.Body.GetILProcessor();anchor=updated.Next;
            foreach(var i in new[]{il.Create(OpCodes.Ldarg_0),il.Create(OpCodes.Ldfld,parent),il.Create(OpCodes.Ldarg_1),il.Create(OpCodes.Call,reconcile)})il.InsertBefore(anchor,i);
            a.Write(output);
            using(var verified=AssemblyDefinition.ReadAssembly(output,options))
            {
                var methods=verified.MainModule.Types.SelectMany(All).SelectMany(t=>t.Methods).ToDictionary(m=>m.FullName);
                foreach(var pair in unchanged)if(!methods.ContainsKey(pair.Key)||PatchMutationClient.Fingerprint(methods[pair.Key])!=pair.Value)throw new InvalidDataException("Unrelated method changed: "+pair.Key);
            }
            VerifyRequest(output,options);
            return "Verified emitted request fields and independent calls; installed tier/intent, overflow title and reconciliation; preserved "+unchanged.Count+" method bodies";
        }
    }
}
