# Read-only IL dumper (Windows PowerShell 5.1 / .NET Framework 4).
# Loads assemblies with ReflectionOnlyLoadFrom (no code executes) and prints
# method signatures plus decoded IL with resolved member/string tokens.
# Usage:
#   powershell -NoProfile -File ildump.ps1 -Assembly <dll> -TypeRegex <re> [-MethodRegex <re>] [-ListOnly] [-Out <file>]
param(
    [Parameter(Mandatory = $true)][string]$Assembly,
    [string]$TypeRegex = '.',
    [string]$MethodRegex = '.',
    [switch]$ListOnly,
    [string]$Out = ''
)

$src = @"
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Reflection.Emit;
using System.Text;
using System.Text.RegularExpressions;

public static class IlDump
{
    static string[] SearchDirs;
    static Dictionary<short, OpCode> Ops = new Dictionary<short, OpCode>();

    static IlDump()
    {
        foreach (FieldInfo f in typeof(OpCodes).GetFields(BindingFlags.Public | BindingFlags.Static))
        {
            OpCode op = (OpCode)f.GetValue(null);
            Ops[op.Value] = op;
        }
    }

    public static void Init(string[] dirs)
    {
        SearchDirs = dirs;
        AppDomain.CurrentDomain.ReflectionOnlyAssemblyResolve += (s, e) =>
        {
            string name = new AssemblyName(e.Name).Name;
            foreach (string d in SearchDirs)
            {
                string p = Path.Combine(d, name + ".dll");
                if (File.Exists(p))
                {
                    try { return Assembly.ReflectionOnlyLoadFrom(p); } catch { }
                }
            }
            try { return Assembly.ReflectionOnlyLoad(e.Name); } catch { }
            return null;
        };
    }

    static Type[] SafeTypes(Assembly a)
    {
        try { return a.GetTypes(); }
        catch (ReflectionTypeLoadException ex) { return ex.Types.Where(t => t != null).ToArray(); }
    }

    static string TypeName(Type t)
    {
        if (t == null) return "?";
        try { return t.FullName ?? t.Name; } catch { return t.Name; }
    }

    static string Sig(MethodBase m)
    {
        var sb = new StringBuilder();
        try
        {
            MethodInfo mi = m as MethodInfo;
            if (mi != null) sb.Append(TypeName(mi.ReturnType)).Append(' ');
        }
        catch { sb.Append("? "); }
        sb.Append(TypeName(m.DeclaringType)).Append("::").Append(m.Name).Append('(');
        try
        {
            sb.Append(string.Join(", ", m.GetParameters().Select(p => TypeName(p.ParameterType) + " " + p.Name)));
        }
        catch { sb.Append("?"); }
        sb.Append(')');
        return sb.ToString();
    }

    static string Resolve(Module mod, int token, MethodBase ctx)
    {
        Type[] ta = null, ma = null;
        try { if (ctx.DeclaringType != null && ctx.DeclaringType.IsGenericType) ta = ctx.DeclaringType.GetGenericArguments(); } catch { }
        try { if (ctx.IsGenericMethod) ma = ctx.GetGenericArguments(); } catch { }
        try
        {
            MemberInfo mi = mod.ResolveMember(token, ta, ma);
            MethodBase mb = mi as MethodBase;
            if (mb != null) return Sig(mb);
            FieldInfo fi = mi as FieldInfo;
            if (fi != null) return TypeName(fi.FieldType) + " " + TypeName(fi.DeclaringType) + "::" + fi.Name;
            Type ty = mi as Type;
            if (ty != null) return TypeName(ty);
            return mi.ToString();
        }
        catch (Exception ex) { return string.Format("tok_{0:X8} <{1}>", token, ex.GetType().Name); }
    }

    public static string DumpIl(MethodBase m)
    {
        var sb = new StringBuilder();
        MethodBody body;
        try { body = m.GetMethodBody(); } catch (Exception ex) { return "  <no body: " + ex.GetType().Name + ">\n"; }
        if (body == null) return "  <no body>\n";
        byte[] il = body.GetILAsByteArray();
        Module mod = m.Module;
        int i = 0;
        while (i < il.Length)
        {
            int start = i;
            short v = il[i++];
            if (v == 0xFE) v = (short)(0xFE00 | il[i++]);
            OpCode op;
            if (!Ops.TryGetValue(v, out op)) { sb.AppendFormat("  IL_{0:X4}: <bad 0x{1:X}>\n", start, v); break; }
            string operand = "";
            switch (op.OperandType)
            {
                case OperandType.InlineNone: break;
                case OperandType.ShortInlineBrTarget: { sbyte d = (sbyte)il[i]; i += 1; operand = string.Format("IL_{0:X4}", i + d); break; }
                case OperandType.ShortInlineI: operand = ((sbyte)il[i]).ToString(); i += 1; break;
                case OperandType.ShortInlineVar: operand = il[i].ToString(); i += 1; break;
                case OperandType.InlineVar: operand = BitConverter.ToUInt16(il, i).ToString(); i += 2; break;
                case OperandType.InlineBrTarget: { int d = BitConverter.ToInt32(il, i); i += 4; operand = string.Format("IL_{0:X4}", i + d); break; }
                case OperandType.InlineI: operand = BitConverter.ToInt32(il, i).ToString(); i += 4; break;
                case OperandType.InlineI8: operand = BitConverter.ToInt64(il, i).ToString(); i += 8; break;
                case OperandType.ShortInlineR: operand = BitConverter.ToSingle(il, i).ToString(); i += 4; break;
                case OperandType.InlineR: operand = BitConverter.ToDouble(il, i).ToString(); i += 8; break;
                case OperandType.InlineString:
                {
                    int tok = BitConverter.ToInt32(il, i); i += 4;
                    try { operand = "\"" + mod.ResolveString(tok).Replace("\n", "\\n") + "\""; } catch { operand = "str?"; }
                    break;
                }
                case OperandType.InlineSwitch:
                {
                    int n = BitConverter.ToInt32(il, i); i += 4;
                    int baseOff = i + n * 4;
                    var targets = new List<string>();
                    for (int k = 0; k < n; k++) { targets.Add(string.Format("IL_{0:X4}", baseOff + BitConverter.ToInt32(il, i))); i += 4; }
                    operand = "(" + string.Join(",", targets) + ")";
                    break;
                }
                case OperandType.InlineField:
                case OperandType.InlineMethod:
                case OperandType.InlineTok:
                case OperandType.InlineType:
                {
                    int tok = BitConverter.ToInt32(il, i); i += 4;
                    operand = Resolve(mod, tok, m);
                    break;
                }
                case OperandType.InlineSig: i += 4; operand = "sig"; break;
                default: i += op.Size; break;
            }
            sb.AppendFormat("  IL_{0:X4}: {1} {2}\n", start, op.Name, operand);
        }
        return sb.ToString();
    }

    public static string Run(string asmPath, string typeRe, string methodRe, bool listOnly)
    {
        var sb = new StringBuilder();
        Assembly a = Assembly.ReflectionOnlyLoadFrom(asmPath);
        var tr = new Regex(typeRe);
        var mr = new Regex(methodRe);
        const BindingFlags all = BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance | BindingFlags.Static | BindingFlags.DeclaredOnly;
        foreach (Type t in SafeTypes(a).OrderBy(x => TypeName(x)))
        {
            string tn = TypeName(t);
            if (!tr.IsMatch(tn)) continue;
            List<MethodBase> ms = new List<MethodBase>();
            try { ms.AddRange(t.GetMethods(all)); } catch { }
            try { ms.AddRange(t.GetConstructors(all)); } catch { }
            var hits = ms.Where(x => mr.IsMatch(x.Name)).ToList();
            if (hits.Count == 0) continue;
            sb.AppendLine("== TYPE " + tn);
            if (listOnly)
            {
                try
                {
                    foreach (FieldInfo f in t.GetFields(all)) sb.AppendLine("   field " + TypeName(f.FieldType) + " " + f.Name);
                    foreach (PropertyInfo p in t.GetProperties(all))
                    {
                        string pa = "";
                        try { pa = string.Join(" ", CustomAttributeData.GetCustomAttributes(p).Select(c => "[" + c.ToString() + "]")); } catch { }
                        sb.AppendLine("   prop  " + TypeName(p.PropertyType) + " " + p.Name + (pa.Length > 0 ? "  " + pa : ""));
                    }
                }
                catch { }
            }
            foreach (MethodBase m in hits)
            {
                string attrs = "";
                try { attrs = string.Join(" ", CustomAttributeData.GetCustomAttributes(m).Select(c => "[" + c.ToString() + "]")); } catch { }
                sb.AppendLine(" -- " + Sig(m) + (attrs.Length > 0 ? "  " + attrs : ""));
                if (!listOnly) sb.Append(DumpIl(m));
            }
        }
        return sb.ToString();
    }
}
"@

Add-Type -TypeDefinition $src -Language CSharp
$dirs = @(
    (Split-Path -Parent (Resolve-Path $Assembly)),
    'D:\Games\RimWorld\RimWorldWin64_Data\Managed',
    'D:\Games\RimWorld\Mods\RIMAPI\1.5\Assemblies',
    'D:\Games\RimWorld\Mods\HarmonyMod\Current\Assemblies',
    'D:\Games\RimWorld\Mods\HarmonyMod\1.5\Assemblies'
)
[IlDump]::Init($dirs)
$text = [IlDump]::Run((Resolve-Path $Assembly).Path, $TypeRegex, $MethodRegex, [bool]$ListOnly)
if ($Out) { [IO.File]::WriteAllText($Out, $text) ; "wrote $Out ($($text.Length) chars)" } else { $text }
