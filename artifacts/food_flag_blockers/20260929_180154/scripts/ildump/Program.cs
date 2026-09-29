// Raw IL dump of RIMAPI methods via System.Reflection.Metadata (no assembly load, so the
// "security transparent" GetMethodBody failure of the reflection-based dump does not apply).
// Usage: dotnet run -- <RIMAPI.dll> <type-substring> [<method-substring>]
using System.Collections.Immutable;
using System.Reflection;
using System.Reflection.Emit;
using System.Reflection.Metadata;
using System.Reflection.Metadata.Ecma335;
using System.Reflection.PortableExecutable;
using System.Text;

var path = args[0];
var typeFilter = args[1];
var methodFilter = args.Length > 2 ? args[2] : "";

var oneByte = new Dictionary<short, OpCode>();
var twoByte = new Dictionary<short, OpCode>();
foreach (var f in typeof(OpCodes).GetFields(BindingFlags.Public | BindingFlags.Static))
{
    var op = (OpCode)f.GetValue(null)!;
    if (op.Size == 1) oneByte[op.Value] = op; else twoByte[(short)(op.Value & 0xFF)] = op;
}

using var fs = File.OpenRead(path);
using var pe = new PEReader(fs);
var md = pe.GetMetadataReader();

string TypeName(EntityHandle h)
{
    switch (h.Kind)
    {
        case HandleKind.TypeDefinition:
        {
            var td = md.GetTypeDefinition((TypeDefinitionHandle)h);
            var name = md.GetString(td.Name);
            var decl = td.GetDeclaringType();
            if (!decl.IsNil) return TypeName(decl) + "+" + name;
            return md.GetString(td.Namespace) + "." + name;
        }
        case HandleKind.TypeReference:
        {
            var tr = md.GetTypeReference((TypeReferenceHandle)h);
            return md.GetString(tr.Namespace) + "." + md.GetString(tr.Name);
        }
        case HandleKind.TypeSpecification:
            return "typespec";
        default:
            return h.Kind.ToString();
    }
}

string Token(int token)
{
    var h = MetadataTokens.EntityHandle(token);
    switch (h.Kind)
    {
        case HandleKind.MethodDefinition:
        {
            var m = md.GetMethodDefinition((MethodDefinitionHandle)h);
            return TypeName(m.GetDeclaringType()) + "::" + md.GetString(m.Name);
        }
        case HandleKind.MemberReference:
        {
            var r = md.GetMemberReference((MemberReferenceHandle)h);
            string parent = r.Parent.Kind switch
            {
                HandleKind.TypeSpecification => SpecName((TypeSpecificationHandle)r.Parent),
                _ => TypeName(r.Parent),
            };
            return parent + "::" + md.GetString(r.Name);
        }
        case HandleKind.MethodSpecification:
        {
            var s = md.GetMethodSpecification((MethodSpecificationHandle)h);
            return Token(MetadataTokens.GetToken(s.Method)) + "<...>";
        }
        case HandleKind.FieldDefinition:
        {
            var fd = md.GetFieldDefinition((FieldDefinitionHandle)h);
            return TypeName(fd.GetDeclaringType()) + "::" + md.GetString(fd.Name);
        }
        case HandleKind.TypeDefinition:
        case HandleKind.TypeReference:
            return TypeName(h);
        case HandleKind.TypeSpecification:
            return SpecName((TypeSpecificationHandle)h);
        default:
            return h.Kind.ToString();
    }
}

string SpecName(TypeSpecificationHandle h)
{
    var blob = md.GetBlobReader(md.GetTypeSpecification(h).Signature);
    var head = blob.ReadSignatureTypeCode();
    if (head == SignatureTypeCode.GenericTypeInstance)
    {
        blob.ReadSignatureTypeCode();
        var gen = blob.ReadTypeHandle();
        return TypeName(gen) + "<...>";
    }
    return "typespec:" + head;
}

foreach (var tdh in md.TypeDefinitions)
{
    var full = TypeName(tdh);
    if (!full.Contains(typeFilter)) continue;
    var td = md.GetTypeDefinition(tdh);
    foreach (var mh in td.GetMethods())
    {
        var m = md.GetMethodDefinition(mh);
        var name = md.GetString(m.Name);
        if (methodFilter.Length > 0 && !name.Contains(methodFilter) && !full.Contains(methodFilter)) continue;
        if (m.RelativeVirtualAddress == 0) continue;
        var body = pe.GetMethodBody(m.RelativeVirtualAddress);
        var il = body.GetILBytes()!;
        var sb = new StringBuilder();
        sb.AppendLine($"=== {full}::{name}");
        int i = 0;
        while (i < il.Length)
        {
            int at = i;
            OpCode op;
            if (il[i] == 0xFE) { op = twoByte[il[i + 1]]; i += 2; }
            else { op = oneByte[il[i]]; i += 1; }
            string operand = "";
            switch (op.OperandType)
            {
                case OperandType.InlineNone: break;
                case OperandType.ShortInlineBrTarget: operand = $"IL_{(at + 2 + (sbyte)il[i]):X4}"; i += 1; break;
                case OperandType.ShortInlineI: operand = ((sbyte)il[i]).ToString(); i += 1; break;
                case OperandType.ShortInlineVar: operand = il[i].ToString(); i += 1; break;
                case OperandType.InlineVar: operand = BitConverter.ToUInt16(il, i).ToString(); i += 2; break;
                case OperandType.InlineBrTarget: operand = $"IL_{(i + 4 + BitConverter.ToInt32(il, i)):X4}"; i += 4; break;
                case OperandType.InlineI: operand = BitConverter.ToInt32(il, i).ToString(); i += 4; break;
                case OperandType.InlineI8: operand = BitConverter.ToInt64(il, i).ToString(); i += 8; break;
                case OperandType.ShortInlineR: operand = BitConverter.ToSingle(il, i).ToString(); i += 4; break;
                case OperandType.InlineR: operand = BitConverter.ToDouble(il, i).ToString(); i += 8; break;
                case OperandType.InlineString:
                    operand = "\"" + md.GetUserString(MetadataTokens.UserStringHandle(BitConverter.ToInt32(il, i) & 0xFFFFFF)) + "\"";
                    i += 4; break;
                case OperandType.InlineSwitch:
                {
                    int n = BitConverter.ToInt32(il, i); i += 4 + 4 * n; operand = $"switch[{n}]"; break;
                }
                default:
                    operand = Token(BitConverter.ToInt32(il, i)); i += 4; break;
            }
            sb.AppendLine($"IL_{at:X4}: {op.Name} {operand}");
        }
        Console.WriteLine(sb.ToString());
    }
}
