using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using Mono.Cecil;
using Mono.Cecil.Cil;

public static class PatchInboxDeliveryClient
{
    private static IEnumerable<TypeDefinition> All(TypeDefinition t)
    {
        yield return t;
        foreach(var c in t.NestedTypes)foreach(var v in All(c))yield return v;
    }
    private static TypeReference LoadedType(MethodDefinition method,Instruction row)
    {
        switch(row.OpCode.Code)
        {
            case Code.Ldloc_0:return method.Body.Variables[0].VariableType;
            case Code.Ldloc_1:return method.Body.Variables[1].VariableType;
            case Code.Ldloc_2:return method.Body.Variables[2].VariableType;
            case Code.Ldloc_3:return method.Body.Variables[3].VariableType;
            case Code.Ldloc:case Code.Ldloc_S:return ((VariableDefinition)row.Operand).VariableType;
            default:return null;
        }
    }
    public static string Run(string input,string output,string references)
    {
        if(File.Exists(output))throw new IOException("Choose a new output");
        var resolver=new DefaultAssemblyResolver();resolver.AddSearchDirectory(Path.GetDirectoryName(input));resolver.AddSearchDirectory(references);
        var options=new ReaderParameters{AssemblyResolver=resolver};
        using(var a=AssemblyDefinition.ReadAssembly(input,options))
        {
            var module=a.MainModule;var types=module.Types.SelectMany(All).ToDictionary(t=>t.FullName);
            var fsm=types["PoliticFSMErrantryReward"].Methods.Single(m=>m.Name=="createRewardAll");
            var calc=types["PoliticErrantryRewardMenu"].Methods.Single(m=>m.Name=="calcReward");
            var worker=types["InboxResolveWorker"];var process=worker.Methods.Single(m=>m.Name=="processReward");
            var notice=types["RewardMenu"].Methods.Single(m=>m.Name=="getToInventryMessage");
            var statusRead=types["OniPaidPackCompat"].Methods.Single(m=>m.Name=="OnStatus");
            var convert=types["InboxReader"].Methods.Single(m=>m.Name=="convertHtmlParameter");
            var menu=calc.DeclaringType;
            if(menu.Fields.Any(f=>f.Name=="oniTravelInbox"))throw new InvalidDataException("Inbox delivery already installed");
            if(!types["InboxReader"].Methods.Single(m=>m.Name=="convertHtmlParameter").Body.Instructions.Any(i=>(i.Operand as string)=="inboxKeepOpen"))
                throw new InvalidDataException("Existing same-page inbox bridge required");
            var changed=new[]{fsm,calc,process,notice,statusRead,convert};
            var unchanged=types.Values.SelectMany(t=>t.Methods).Except(changed).ToDictionary(m=>m.FullName,PatchMutationClient.Fingerprint);
            // updateActionPointTotal expects totalPoints/eventTriggers, not
            // the point/maxPoint/confirmTime rows returned by player params.
            statusRead.Body.Instructions.Single(i=>(i.Operand as string)=="updateActionPointTotal").Operand="updateActionPoint";
            var table=fsm.Parameters.Single().ParameterType;
            var calls=fsm.Body.Instructions.Select(i=>i.Operand as MethodReference).Where(m=>m!=null).ToArray();
            var contains=calls.First(m=>m.Name=="ContainsKey");var get=calls.First(m=>m.Name=="get_Item");
            var ctor=calls.First(m=>m.Name==".ctor"&&m.DeclaringType.FullName=="System.Collections.Hashtable");
            // The original bridge keys display rows by translated caption.
            // Different collection pieces can have the exact same name/count.
            // Keep every row and quantity; prefix only colliding display names.
            var addRow=convert.Body.Instructions.Single(i=>(i.Operand as MethodReference)?.Name=="Add"
                && LoadedType(convert,i.Previous)?.FullName=="System.String"
                && LoadedType(convert,i.Previous.Previous)?.FullName=="System.String"
                && LoadedType(convert,i.Previous.Previous.Previous)?.FullName==table.FullName);
            var add=(MethodReference)addRow.Operand;
            var unique=new MethodDefinition("oniAddReward",MethodAttributes.Private|MethodAttributes.Static,module.TypeSystem.Void);
            unique.Parameters.Add(new ParameterDefinition(table));unique.Parameters.Add(new ParameterDefinition(module.TypeSystem.Object));unique.Parameters.Add(new ParameterDefinition(module.TypeSystem.Object));
            unique.Body.InitLocals=true;convert.DeclaringType.Methods.Add(unique);
            var label=new VariableDefinition(module.TypeSystem.String);var key=new VariableDefinition(module.TypeSystem.String);var ordinal=new VariableDefinition(module.TypeSystem.Int32);
            unique.Body.Variables.Add(label);unique.Body.Variables.Add(key);unique.Body.Variables.Add(ordinal);
            var concat=module.ImportReference(module.TypeSystem.String.Resolve().Methods.Single(m=>m.Name=="Concat"&&m.Parameters.Count==4&&m.Parameters.All(p=>p.ParameterType.FullName=="System.String")));
            var number=module.ImportReference(module.TypeSystem.Int32.Resolve().Methods.Single(m=>m.Name=="ToString"&&m.Parameters.Count==0));
            var uniqueIl=unique.Body.GetILProcessor();var check=uniqueIl.Create(OpCodes.Ldarg_0);var insert=uniqueIl.Create(OpCodes.Ldarg_0);
            uniqueIl.Emit(OpCodes.Ldarg_1);uniqueIl.Emit(OpCodes.Castclass,module.TypeSystem.String);uniqueIl.Emit(OpCodes.Stloc,label);
            uniqueIl.Emit(OpCodes.Ldloc,label);uniqueIl.Emit(OpCodes.Stloc,key);uniqueIl.Emit(OpCodes.Ldc_I4_1);uniqueIl.Emit(OpCodes.Stloc,ordinal);
            uniqueIl.Append(check);uniqueIl.Emit(OpCodes.Ldloc,key);uniqueIl.Emit(OpCodes.Callvirt,contains);uniqueIl.Emit(OpCodes.Brfalse,insert);
            uniqueIl.Emit(OpCodes.Ldloc,ordinal);uniqueIl.Emit(OpCodes.Ldc_I4_1);uniqueIl.Emit(OpCodes.Add);uniqueIl.Emit(OpCodes.Stloc,ordinal);
            uniqueIl.Emit(OpCodes.Ldstr,"[");uniqueIl.Emit(OpCodes.Ldloca,ordinal);uniqueIl.Emit(OpCodes.Call,number);uniqueIl.Emit(OpCodes.Ldstr,"] ");uniqueIl.Emit(OpCodes.Ldloc,label);
            uniqueIl.Emit(OpCodes.Call,concat);uniqueIl.Emit(OpCodes.Stloc,key);uniqueIl.Emit(OpCodes.Br,check);
            uniqueIl.Append(insert);uniqueIl.Emit(OpCodes.Ldloc,key);uniqueIl.Emit(OpCodes.Ldarg_2);uniqueIl.Emit(OpCodes.Callvirt,add);uniqueIl.Emit(OpCodes.Ret);
            addRow.OpCode=OpCodes.Call;addRow.Operand=unique;
            // This server's nonempty toInbox always means a durable parcel,
            // including ordinary items which the legacy notice says disappear.
            var noticeField=notice.DeclaringType.Fields.Single(f=>f.Name=="toInboxHash_");
            var count=module.ImportReference(table.Resolve().Methods.Single(m=>m.Name=="get_Count"));
            var noticeIl=notice.Body.GetILProcessor();var originalNotice=notice.Body.Instructions[0];
            foreach(var row in new[]{noticeIl.Create(OpCodes.Ldarg_0),noticeIl.Create(OpCodes.Ldfld,noticeField),noticeIl.Create(OpCodes.Brfalse,originalNotice),
                noticeIl.Create(OpCodes.Ldarg_0),noticeIl.Create(OpCodes.Ldfld,noticeField),noticeIl.Create(OpCodes.Callvirt,count),noticeIl.Create(OpCodes.Brfalse,originalNotice),
                noticeIl.Create(OpCodes.Ldstr,"奖励已转入收件箱，请腾出容量后领取。"),noticeIl.Create(OpCodes.Ret)})noticeIl.InsertBefore(originalNotice,row);
            var pending=new FieldDefinition("oniTravelInbox",FieldAttributes.Assembly|FieldAttributes.Static,table);menu.Fields.Add(pending);
            var il=fsm.Body.GetILProcessor();var first=fsm.Body.Instructions[0];var none=il.Create(OpCodes.Newobj,ctor);
            var prefix=new[]{il.Create(OpCodes.Ldarg_1),il.Create(OpCodes.Ldstr,"toInbox"),il.Create(OpCodes.Callvirt,contains),il.Create(OpCodes.Brfalse,none),
                il.Create(OpCodes.Ldarg_1),il.Create(OpCodes.Ldstr,"toInbox"),il.Create(OpCodes.Callvirt,get),il.Create(OpCodes.Castclass,table),
                il.Create(OpCodes.Stsfld,pending),il.Create(OpCodes.Br,first),none,il.Create(OpCodes.Stsfld,pending)};
            foreach(var row in prefix)il.InsertBefore(first,row);
            var store=calc.Body.Instructions.Single(i=>(i.Operand as FieldReference)?.Name=="toInboxHash_");
            var empty=store.Previous;if(empty.OpCode!=OpCodes.Ldnull)throw new InvalidDataException("Unexpected travel inbox assignment");
            empty.OpCode=OpCodes.Ldsfld;empty.Operand=pending;
            il=calc.Body.GetILProcessor();var reset=il.Create(OpCodes.Newobj,ctor);
            il.InsertAfter(store,reset);il.InsertAfter(reset,il.Create(OpCodes.Stsfld,pending));
            var status=types["UserStatus"];
            var singleton=(MethodReference)process.Body.Instructions.First(i=>(i.Operand as MethodReference)?.Name=="get_Instance").Operand;
            var sync=new MethodDefinition("oniSyncInventory",MethodAttributes.Private|MethodAttributes.Static,module.TypeSystem.Void);
            sync.Parameters.Add(new ParameterDefinition(module.TypeSystem.Object));worker.Methods.Add(sync);sync.Body.InitLocals=true;
            var root=new VariableDefinition(table);var snapshot=new VariableDefinition(table);var owner=new VariableDefinition(status);
            sync.Body.Variables.Add(root);sync.Body.Variables.Add(snapshot);sync.Body.Variables.Add(owner);
            il=sync.Body.GetILProcessor();var end=il.Create(OpCodes.Ret);
            il.Emit(OpCodes.Ldarg_0);il.Emit(OpCodes.Castclass,table);il.Emit(OpCodes.Stloc,root);
            il.Emit(OpCodes.Ldloc,root);il.Emit(OpCodes.Ldstr,"inventoryStatus");il.Emit(OpCodes.Callvirt,contains);il.Emit(OpCodes.Brfalse,end);
            il.Emit(OpCodes.Ldloc,root);il.Emit(OpCodes.Ldstr,"inventoryStatus");il.Emit(OpCodes.Callvirt,get);il.Emit(OpCodes.Castclass,table);il.Emit(OpCodes.Stloc,snapshot);
            il.Emit(OpCodes.Call,singleton);il.Emit(OpCodes.Stloc,owner);
            foreach(var pair in new[]{new[]{"resources","updateResources"},new[]{"actionPoints","updateActionPoint"},
                new[]{"entity","updateExpEntry"},new[]{"","updateCharacterCount"},new[]{"","updateEquipCount"}})
            {
                il.Emit(OpCodes.Ldloc,owner);il.Emit(OpCodes.Ldloc,snapshot);
                if(pair[0]!=""){il.Emit(OpCodes.Ldstr,pair[0]);il.Emit(OpCodes.Callvirt,get);il.Emit(OpCodes.Castclass,table);}
                il.Emit(OpCodes.Callvirt,status.Methods.Single(m=>m.Name==pair[1]&&m.Parameters.Count==1&&m.Parameters[0].ParameterType.FullName==table.FullName));
            }
            var social=status.Methods.Single(m=>m.Name=="get_SocialInfo");
            il.Emit(OpCodes.Ldloc,owner);il.Emit(OpCodes.Callvirt,social);il.Emit(OpCodes.Ldloc,snapshot);il.Emit(OpCodes.Ldstr,"inboxParcelCount");
            il.Emit(OpCodes.Callvirt,get);il.Emit(OpCodes.Unbox_Any,module.TypeSystem.Double);il.Emit(OpCodes.Conv_I4);
            il.Emit(OpCodes.Callvirt,social.ReturnType.Resolve().Methods.Single(m=>m.Name=="set_InboxParcelCount"));il.Append(end);
            il=process.Body.GetILProcessor();
            foreach(var ret in process.Body.Instructions.Where(i=>i.OpCode==OpCodes.Ret).ToArray())
            {
                // Branches targeting an old ret must also execute reconciliation.
                ret.OpCode=OpCodes.Ldarg_1;il.InsertAfter(ret,il.Create(OpCodes.Call,sync));il.InsertAfter(ret.Next,il.Create(OpCodes.Ret));
            }
            a.Write(output);
            using(var verified=AssemblyDefinition.ReadAssembly(output,options))
            {
                var methods=verified.MainModule.Types.SelectMany(All).SelectMany(t=>t.Methods).ToDictionary(m=>m.FullName);
                foreach(var row in unchanged)if(!methods.ContainsKey(row.Key)||PatchMutationClient.Fingerprint(methods[row.Key])!=row.Value)
                    throw new InvalidDataException("Unrelated method changed: "+row.Key);
            }
            return "Installed native travel inbox, durable-parcel notice and post-reward authoritative reconciliation; preserved "+unchanged.Count+" methods";
        }
    }
}
