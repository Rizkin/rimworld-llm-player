# Read-only IL disassembly (opcode + resolved operand) of the pinned RIMAPI 1.10.0 zone methods:
# MapService zone creation (growing + stockpile), BuilderService.CheckZone, ZoneDto/CheckZone DTO fields.
# Adapted from artifacts/v2_pause_prefs_qual/20260927_210137/scripts/reflect_il_dump.ps1. No writes to game files.
param([string]$Out)
$ErrorActionPreference = 'Continue'
$game = 'D:\Games\RimWorld'
$managed = Join-Path $game 'RimWorldWin64_Data\Managed'
$dll = Join-Path $game 'Mods\RIMAPI\1.5\Assemblies\RIMAPI.dll'
$assemblies = Join-Path $game 'Mods\RIMAPI\1.5\Assemblies'
[AppDomain]::CurrentDomain.add_ReflectionOnlyAssemblyResolve({
    param($sender, $e)
    $name = (New-Object Reflection.AssemblyName($e.Name)).Name
    foreach ($dir in @($managed, $assemblies)) {
        $p = Join-Path $dir ($name + '.dll')
        if (Test-Path $p) { return [Reflection.Assembly]::ReflectionOnlyLoadFrom($p) }
    }
    return [Reflection.Assembly]::ReflectionOnlyLoad($e.Name)
})
$sha = (Get-FileHash $dll -Algorithm SHA256).Hash.ToLower()
$a = [Reflection.Assembly]::ReflectionOnlyLoadFrom($dll)
$mod = $a.ManifestModule
$bf = [Reflection.BindingFlags]'Public,NonPublic,Static,Instance,DeclaredOnly'
$one = @{}; $two = @{}
foreach ($f in [Reflection.Emit.OpCodes].GetFields('Public,Static')) {
    $oc = $f.GetValue($null)
    if ($oc.Size -eq 1) { $one[[int]($oc.Value -band 0xFF)] = $oc } else { $two[[int]($oc.Value -band 0xFF)] = $oc }
}
function Dump($m) {
    try { $body = $m.GetMethodBody() } catch { return @('<body unreadable: ' + $_.Exception.Message + '>') }
    if (-not $body) { return @('<no body>') }
    $il = $body.GetILAsByteArray()
    $lines = @()
    $i = 0
    while ($i -lt $il.Length) {
        $start = $i
        if ($il[$i] -eq 0xFE) { $oc = $two[[int]$il[$i + 1]]; $i += 2 } else { $oc = $one[[int]$il[$i]]; $i += 1 }
        $operand = ''
        switch ($oc.OperandType) {
            'InlineNone' { }
            'ShortInlineBrTarget' { $d = [int]$il[$i]; if ($d -gt 127) { $d -= 256 }; $i += 1; $operand = 'IL_{0:X4}' -f ($i + $d) }
            'ShortInlineI' { $d = [int]$il[$i]; if ($d -gt 127) { $d -= 256 }; $operand = [string]$d; $i += 1 }
            'ShortInlineVar' { $operand = [string]$il[$i]; $i += 1 }
            'InlineBrTarget' { $d = [BitConverter]::ToInt32($il, $i); $i += 4; $operand = 'IL_{0:X4}' -f ($i + $d) }
            'InlineI' { $operand = [string][BitConverter]::ToInt32($il, $i); $i += 4 }
            'InlineI8' { $operand = [string][BitConverter]::ToInt64($il, $i); $i += 8 }
            'ShortInlineR' { $operand = [string][BitConverter]::ToSingle($il, $i); $i += 4 }
            'InlineR' { $operand = [string][BitConverter]::ToDouble($il, $i); $i += 8 }
            'InlineVar' { $operand = [string][BitConverter]::ToInt16($il, $i); $i += 2 }
            'InlineSwitch' { $n = [BitConverter]::ToInt32($il, $i); $i += 4 + 4 * $n; $operand = "switch($n)" }
            default {
                $tok = [BitConverter]::ToInt32($il, $i); $i += 4
                try {
                    if ($oc.OperandType -eq 'InlineField') { $r = $mod.ResolveField($tok); $operand = $r.DeclaringType.FullName + '::' + $r.Name }
                    elseif ($oc.OperandType -eq 'InlineMethod') { $r = $mod.ResolveMethod($tok); $operand = $r.DeclaringType.FullName + '::' + $r.Name }
                    elseif ($oc.OperandType -eq 'InlineString') { $operand = '"' + $mod.ResolveString($tok) + '"' }
                    elseif ($oc.OperandType -eq 'InlineType') { $operand = $mod.ResolveType($tok).FullName }
                    else { $operand = ('tok 0x{0:X8}' -f $tok) }
                } catch { $operand = ('tok 0x{0:X8}' -f $tok) }
            }
        }
        $lines += ('IL_{0:X4}: {1} {2}' -f $start, $oc.Name, $operand)
    }
    return $lines
}
$result = @("# RIMAPI IL dump, DLL sha256 $sha")
try { $types = $a.GetTypes() } catch [Reflection.ReflectionTypeLoadException] { $types = $_.Exception.Types | Where-Object { $_ } }
$wantMethods = 'Stockpile|CreateGrowingZone|CheckZone|ZoneDto|GetZones|GetMapZones'
foreach ($t in $types) {
    if ($t.FullName -notmatch '^RIMAPI\.(Services|Controllers|Helpers|Models)') { continue }
    foreach ($m in $t.GetMethods($bf)) {
        if ($m.Name -match $wantMethods -or ($t.FullName -match 'CheckZone|CreateStockpile|CreateGrowingZone' -and $m.Name -eq 'MoveNext')) {
            $result += ''
            $result += ('=== ' + $t.FullName + '::' + $m.Name + '(' + (($m.GetParameters() | ForEach-Object { $_.ParameterType.Name }) -join ',') + ') -> ' + $m.ReturnType.Name)
            $result += Dump $m
        }
    }
    if ($t.FullName -match 'Models\.(ZoneDto|CheckZone\w*|CreateStockpile\w*|StockpileZone\w*)$') {
        $result += ''
        $result += ('=== TYPE ' + $t.FullName)
        foreach ($p in $t.GetProperties($bf)) { $result += ('  prop ' + $p.PropertyType.Name + ' ' + $p.Name) }
    }
}
$result | Set-Content -Encoding utf8 $Out
"lines: " + $result.Count
