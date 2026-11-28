// Run via PowerShell Add-Type with the locally supplied Mono.Cecil dependency.
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Security.Cryptography;
using Mono.Cecil;
using Mono.Cecil.Cil;
using System.Text;
using System.Globalization;

public static class ClientIlSupport
{
    private static ModuleDefinition target;
    private static Dictionary<string, TypeDefinition> types;
    public static TypeDefinition ImportHelper(ModuleDefinition destination, AssemblyDefinition addition, string name)
    {
        target=destination;
        var inserted=addition.MainModule.Types.Where(t=>t.Name!="<Module>").ToArray();
        if(inserted.Length!=1||inserted[0].Name!=name||target.Types.Any(t=>t.Name==name))throw new InvalidDataException("Unexpected standalone helper");
        foreach(var t in inserted.SelectMany(All))
        {
            // Cecil resolves these lazily using the owning module's metadata.
            // Materialize before reparenting, or a changed nested-type layout
            // can read an unrelated target InterfaceImpl/MethodImpl row.
            foreach(var implementation in t.Interfaces){var force=implementation.InterfaceType.FullName;}
            foreach(var f in t.Fields){var force=f.FieldType.FullName;if(f.HasConstant){var value=f.Constant;}}
            foreach(var m in t.Methods){var signature=m.FullName;foreach(var declaration in m.Overrides){var force=declaration.FullName;}if(m.HasBody){var force=m.Body.Instructions.ToArray();}}
        }
        foreach(var t in inserted){addition.MainModule.Types.Remove(t);target.Types.Add(t);}
        var owner=typeof(TypeReference).GetField("module",System.Reflection.BindingFlags.Instance|System.Reflection.BindingFlags.NonPublic);
        if(owner==null)throw new InvalidDataException("Unsupported Cecil ownership layout");
        foreach(var t in inserted.SelectMany(All))owner.SetValue(t,target);
        types=target.Types.SelectMany(All).ToDictionary(t=>t.FullName);
        foreach(var t in inserted.SelectMany(All))
        {
            t.BaseType=Type(t.BaseType);
            foreach(var implementation in t.Interfaces)implementation.InterfaceType=Type(implementation.InterfaceType);
            foreach(var f in t.Fields)f.FieldType=Type(f.FieldType);
            foreach(var m in t.Methods)
            {
                m.ReturnType=Type(m.ReturnType);foreach(var p in m.Parameters)p.ParameterType=Type(p.ParameterType);
                for(int index=0;index<m.Overrides.Count;index++)m.Overrides[index]=Method(m.Overrides[index]);
                if(!m.HasBody)continue;
                foreach(var v in m.Body.Variables)v.VariableType=Type(v.VariableType);
                foreach(var e in m.Body.ExceptionHandlers)if(e.CatchType!=null)e.CatchType=Type(e.CatchType);
                foreach(var i in m.Body.Instructions)
                {
                    if(i.Operand is MethodReference)i.Operand=Method((MethodReference)i.Operand);
                    else if(i.Operand is FieldReference)i.Operand=Field((FieldReference)i.Operand);
                    else if(i.Operand is TypeReference)i.Operand=Type((TypeReference)i.Operand);
                }
            }
        }
        target.AssemblyReferences.Where(r=>r.Name==addition.Name.Name).ToList().ForEach(r=>target.AssemblyReferences.Remove(r));
        return inserted[0];
    }
    private static TypeReference Type(TypeReference source)
    {
        if (source == null || source is GenericParameter) return source;
        // Preserve ECMA primitive element types. A new TypeReference for Boolean
        // or Single becomes CLASS/VALUETYPE and the old Mono verifier rejects it.
        switch (source.MetadataType)
        {
            case MetadataType.Void: return target.TypeSystem.Void;
            case MetadataType.Boolean: return target.TypeSystem.Boolean;
            case MetadataType.Char: return target.TypeSystem.Char;
            case MetadataType.SByte: return target.TypeSystem.SByte;
            case MetadataType.Byte: return target.TypeSystem.Byte;
            case MetadataType.Int16: return target.TypeSystem.Int16;
            case MetadataType.UInt16: return target.TypeSystem.UInt16;
            case MetadataType.Int32: return target.TypeSystem.Int32;
            case MetadataType.UInt32: return target.TypeSystem.UInt32;
            case MetadataType.Int64: return target.TypeSystem.Int64;
            case MetadataType.UInt64: return target.TypeSystem.UInt64;
            case MetadataType.Single: return target.TypeSystem.Single;
            case MetadataType.Double: return target.TypeSystem.Double;
            case MetadataType.String: return target.TypeSystem.String;
            case MetadataType.Object: return target.TypeSystem.Object;
            case MetadataType.IntPtr: return target.TypeSystem.IntPtr;
            case MetadataType.UIntPtr: return target.TypeSystem.UIntPtr;
            case MetadataType.TypedByReference: return target.TypeSystem.TypedReference;
        }
        if (source is ByReferenceType) return new ByReferenceType(Type(((ByReferenceType)source).ElementType));
        if (source is ArrayType) return new ArrayType(Type(((ArrayType)source).ElementType), ((ArrayType)source).Rank);
        if (source is GenericInstanceType)
        {
            var generic = (GenericInstanceType)source;
            var result = new GenericInstanceType(Type(generic.ElementType));
            foreach (var arg in generic.GenericArguments) result.GenericArguments.Add(Type(arg));
            return result;
        }
        TypeDefinition definition;
        if (types.TryGetValue(source.FullName, out definition)) return definition;
        if (source.Scope is AssemblyNameReference && source.Scope.Name == "mscorlib") {
            var mapped = new TypeReference(source.Namespace, source.Name, target, target.TypeSystem.CoreLibrary, source.IsValueType);
            if (source.DeclaringType != null) mapped.DeclaringType = Type(source.DeclaringType);
            return mapped;
        }
        return target.ImportReference(source);
    }
    private static MethodReference Method(MethodReference source)
    {
        if (source is GenericInstanceMethod)
        {
            var old = (GenericInstanceMethod)source;
            var result = new GenericInstanceMethod(Method(old.ElementMethod));
            foreach (var arg in old.GenericArguments) result.GenericArguments.Add(Type(arg));
            return result;
        }
        TypeDefinition local;
        if (types.TryGetValue(source.DeclaringType.FullName, out local))
        {
            var found = local.Methods.SingleOrDefault(m => m.Name == source.Name &&
                m.GenericParameters.Count == source.GenericParameters.Count &&
                m.Parameters.Select(p => p.ParameterType.FullName).SequenceEqual(source.Parameters.Select(p => p.ParameterType.FullName)));
            if (found == null) throw new InvalidDataException("Cannot bind " + source.FullName);
            return found;
        }
        var mapped = new MethodReference(source.Name, Type(source.ReturnType), Type(source.DeclaringType));
        mapped.HasThis = source.HasThis;
        mapped.ExplicitThis = source.ExplicitThis;
        mapped.CallingConvention = source.CallingConvention;
        foreach (var generic in source.GenericParameters) mapped.GenericParameters.Add(new GenericParameter(generic.Name, mapped));
        foreach (var parameter in source.Parameters) mapped.Parameters.Add(new ParameterDefinition(Type(parameter.ParameterType)));
        return mapped;
    }
    private static FieldReference Field(FieldReference source)
    {
        TypeDefinition local;
        if (types.TryGetValue(source.DeclaringType.FullName, out local)) return local.Fields.Single(f => f.Name == source.Name);
        return new FieldReference(source.Name, Type(source.FieldType), Type(source.DeclaringType));
    }
    private static IEnumerable<TypeDefinition> All(TypeDefinition t)
    {
        yield return t;
        foreach(var c in t.NestedTypes) foreach(var v in All(c)) yield return v;
    }
    public static string Fingerprint(MethodDefinition m)
    {
        if(!m.HasBody) return "none";
        var b=m.Body;var s=new StringBuilder();s.Append(b.InitLocals);
        foreach(var v in b.Variables)s.Append('|').Append(v.VariableType.FullName);
        foreach(var h in b.ExceptionHandlers)
        {
            s.Append('|').Append(h.HandlerType).Append(':').Append(h.CatchType==null?"":h.CatchType.FullName);
            foreach(var i in new[]{h.TryStart,h.TryEnd,h.HandlerStart,h.HandlerEnd,h.FilterStart})s.Append(':').Append(i==null?-1:b.Instructions.IndexOf(i));
        }
        foreach(var i in b.Instructions)
        {
            s.Append('|').Append(i.OpCode.Name).Append(':');var o=i.Operand;
            if(o is Instruction)s.Append(b.Instructions.IndexOf((Instruction)o));
            else if(o is Instruction[])foreach(var a in (Instruction[])o)s.Append(b.Instructions.IndexOf(a)).Append(',');
            else if(o is MemberReference)s.Append(((MemberReference)o).FullName);
            else if(o is VariableDefinition)s.Append(((VariableDefinition)o).Index);
            else if(o is ParameterDefinition)s.Append(((ParameterDefinition)o).Index);
            else if(o is float)s.Append(((float)o).ToString("R",CultureInfo.InvariantCulture));
            else if(o is double)s.Append(((double)o).ToString("R",CultureInfo.InvariantCulture));
            else s.Append(Convert.ToString(o,CultureInfo.InvariantCulture));
        }
        return s.ToString();
    }
}
