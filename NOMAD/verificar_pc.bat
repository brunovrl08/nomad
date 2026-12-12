<# : verificar_pc.bat - Nomad (este cabecalho e lote; o resto do arquivo e PowerShell)
@echo off
setlocal
chcp 65001 >nul
set "NOMAD_BAT=%~f0"
set "NOMAD_MODO=%~1"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command "Invoke-Expression (Get-Content -LiteralPath $env:NOMAD_BAT -Raw -Encoding UTF8)"
set "RC=%ERRORLEVEL%"
if /i not "%~1"=="/silencioso" pause
exit /b %RC%
#>
# =============================================================================
#  NOMAD - Verificador de compatibilidade
#  Created by: brunovrl08
#
#  Descobre qual versão do Nomad este PC aguenta: NORMAL, LITE ou EMERGÊNCIA.
#  - SOMENTE LEITURA: não instala, não altera e não grava nada no PC.
#    O único arquivo gravado é pcs\<id_do_pc>\compatibilidade.json, no HD.
#  - Não precisa de administrador nem de internet. Leva poucos segundos.
#  - Os limites de hardware vêm de nomad\modelos.json.
#  - Se algo não puder ser detectado, marca "não detectado" e recomenda a
#    versão mais segura.
# =============================================================================
$ErrorActionPreference = 'Stop'
$silencioso = ($env:NOMAD_MODO -eq '/silencioso')
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch { }
$ptBR = [Globalization.CultureInfo]::GetCultureInfo('pt-BR')
$raiz = Split-Path -Parent $env:NOMAD_BAT
$naoDetectado = New-Object 'System.Collections.Generic.List[string]'
$alertas = New-Object 'System.Collections.Generic.List[string]'

function Escrever([string]$texto, [string]$cor = 'Gray') {
    if (-not $silencioso) { Write-Host $texto -ForegroundColor $cor }
}
function GB($v) {
    if ($null -eq $v) { return '?' }
    $d = [double]$v
    if ([math]::Abs($d - [math]::Round($d)) -lt 0.05) { return ([math]::Round($d)).ToString($ptBR) }
    return $d.ToString('0.0', $ptBR)
}
function Linha([string]$rotulo, [string]$valor) { Escrever (('  {0,-18}' -f $rotulo) + $valor) }

try {
    # ---------------------------------------------------------------- limites
    $lim = [ordered]@{ normal_vram_minima_gb = 6.0; normal_ram_minima_gb = 16.0; lite_ram_minima_gb = 8.0; moe_ram_minima_gb = 32.0 }
    $motoresCfg = [ordered]@{ cuda = 'motor/koboldcpp.exe'; sem_cuda = 'motor/koboldcpp-nocuda.exe'; pc_antigo = 'motor/koboldcpp-oldpc.exe' }
    try {
        $cfg = Get-Content -LiteralPath (Join-Path $raiz 'nomad\modelos.json') -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($k in @($lim.Keys)) {
            $v = $cfg.limites.$k
            if ($null -eq $v -or $v -is [string] -or $v -is [bool]) { throw "limite $k ausente" }
            $d = [double]$v
            if ($d -lt 1 -or $d -gt 1024) { throw "limite $k fora do intervalo" }
            $lim[$k] = $d
        }
        foreach ($k in @($motoresCfg.Keys)) { if ($cfg.motores.$k -is [string]) { $motoresCfg[$k] = $cfg.motores.$k } }
    } catch {
        $alertas.Add('nomad\modelos.json não pôde ser lido: usando os limites padrão (6 GB de VRAM; 16, 8 e 32 GB de RAM)')
    }

    # ---------------------------------------------------------------- Windows
    $ver = [Environment]::OSVersion.Version
    $build = $ver.Build
    $is64 = [Environment]::Is64BitOperatingSystem
    $os = $null
    try { $os = Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction Stop } catch { }
    $nomeWin = if ($os -and $os.Caption) { ([string]$os.Caption).Trim() } elseif ($build -ge 22000) { 'Windows 11' } else { 'Windows 10' }
    $compativel = ($ver.Major -eq 10 -and $build -ge 10240 -and $is64)

    # ---------------------------------------------------------------- RAM
    $ramTotal = $null; $ramLivre = $null; $ramFonte = $null
    try {
        $soma = (@(Get-CimInstance -ClassName Win32_PhysicalMemory -ErrorAction Stop) | Measure-Object -Property Capacity -Sum).Sum
        if ($soma -gt 0) { $ramTotal = [math]::Round([double]$soma / 1GB, 1); $ramFonte = 'instalada' }
    } catch { }
    if ($null -eq $ramTotal -and $os) { $ramTotal = [math]::Round([double]$os.TotalVisibleMemorySize / 1MB, 1); $ramFonte = 'visível ao Windows' }
    if ($os) { $ramLivre = [math]::Round([double]$os.FreePhysicalMemory / 1MB, 1) }
    if ($null -eq $ramTotal) { $naoDetectado.Add('memória RAM') }

    # ---------------------------------------------------------------- processador
    $cpuNome = $null; $nucleos = $null; $threads = $null
    try {
        $cpus = @(Get-CimInstance -ClassName Win32_Processor -ErrorAction Stop)
        $cpuNome = (([string]$cpus[0].Name) -replace '\s+', ' ').Trim()
        $nucleos = [int](($cpus | Measure-Object -Property NumberOfCores -Sum).Sum)
        $threads = [int](($cpus | Measure-Object -Property NumberOfLogicalProcessors -Sum).Sum)
    } catch { $naoDetectado.Add('modelo do processador') }

    # AVX/AVX2 via IsProcessorFeaturePresent, definido em memória (sem compilar nem gravar arquivos).
    $avx = $null; $avx2 = $null
    try {
        $asm = [AppDomain]::CurrentDomain.DefineDynamicAssembly((New-Object Reflection.AssemblyName 'NomadCpu'), [Reflection.Emit.AssemblyBuilderAccess]::Run)
        $tb = $asm.DefineDynamicModule('NomadCpu').DefineType('NomadCpu.K32', [Reflection.TypeAttributes]'Public, Class')
        $metodo = $tb.DefinePInvokeMethod('IsProcessorFeaturePresent', 'kernel32.dll',
            [Reflection.MethodAttributes]'Public, Static, PinvokeImpl', [Reflection.CallingConventions]::Standard,
            [bool], [Type[]]@([uint32]), [Runtime.InteropServices.CallingConvention]::Winapi,
            [Runtime.InteropServices.CharSet]::Unicode)
        # PreserveSig: sem isto o .NET trata o retorno como HRESULT e a resposta vem sempre "não".
        $metodo.SetImplementationFlags([Reflection.MethodImplAttributes]::PreserveSig)
        $k32 = $tb.CreateType()
        # Conferência: SSE2 (código 10) existe em TODO processador de 64 bits. Se vier "não", a detecção falhou.
        if (-not [bool]$k32::IsProcessorFeaturePresent(10)) { throw 'detecção de recursos do processador falhou' }
        $avx = [bool]$k32::IsProcessorFeaturePresent(39)
        $avx2 = [bool]$k32::IsProcessorFeaturePresent(40)
        # Windows 10 antigos não conhecem esses códigos e respondem "não": aí é "não detectado".
        if (-not $avx -and -not $avx2 -and $build -lt 19041) { $avx = $null; $avx2 = $null }
    } catch { }
    if ($null -eq $avx2) { $naoDetectado.Add('AVX2 do processador') }

    # ---------------------------------------------------------------- placa de vídeo
    $controladores = @()
    try { $controladores = @(Get-CimInstance -ClassName Win32_VideoController -ErrorAction Stop) } catch { $naoDetectado.Add('placa de vídeo') }

    # VRAM pelo registro (o AdapterRAM do WMI trava em 4 GB e erra em placas maiores).
    $registro = @{}
    try {
        $classe = 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
        foreach ($sub in @(Get-ChildItem -LiteralPath $classe -ErrorAction SilentlyContinue)) {
            if ($sub.PSChildName -notmatch '^\d{4}$') { continue }
            $p = Get-ItemProperty -LiteralPath $sub.PSPath -ErrorAction SilentlyContinue
            if (-not $p -or -not $p.DriverDesc) { continue }
            $bytes = $null
            foreach ($nomeValor in @('HardwareInformation.qwMemorySize', 'HardwareInformation.MemorySize')) {
                $m = $p.$nomeValor
                if ($null -eq $m) { continue }
                if ($m -is [byte[]]) {
                    if ($m.Length -ge 8) { $bytes = [double][BitConverter]::ToUInt64($m, 0) }
                    elseif ($m.Length -ge 4) { $bytes = [double][BitConverter]::ToUInt32($m, 0) }
                } else { $bytes = [double]$m }
                if ($bytes -gt 0) { break }
            }
            if ($bytes -gt 0) { $registro[[string]$p.DriverDesc] = $bytes }
        }
    } catch { }

    # nvidia-smi, quando existe (placas NVIDIA): o valor mais confiável.
    $smi = @{}
    $caminhosSmi = @()
    if ([Environment]::SystemDirectory) { $caminhosSmi += (Join-Path ([Environment]::SystemDirectory) 'nvidia-smi.exe') }
    if ($env:ProgramFiles) { $caminhosSmi += (Join-Path $env:ProgramFiles 'NVIDIA Corporation\NVSMI\nvidia-smi.exe') }
    foreach ($c in $caminhosSmi) {
        if (-not (Test-Path -LiteralPath $c)) { continue }
        try {
            $psi = New-Object Diagnostics.ProcessStartInfo
            $psi.FileName = $c
            $psi.Arguments = '--query-gpu=name,memory.total --format=csv,noheader,nounits'
            $psi.UseShellExecute = $false; $psi.RedirectStandardOutput = $true; $psi.CreateNoWindow = $true
            $pr = [Diagnostics.Process]::Start($psi)
            $leitura = $pr.StandardOutput.ReadToEndAsync()
            if ($pr.WaitForExit(8000)) {
                foreach ($l in ($leitura.Result -split "`r?`n")) {
                    $partes = $l -split ','
                    $mib = 0.0
                    if ($partes.Count -ge 2 -and [double]::TryParse($partes[1].Trim(), [Globalization.NumberStyles]::Float,
                            [Globalization.CultureInfo]::InvariantCulture, [ref]$mib)) {
                        $smi[$partes[0].Trim()] = $mib / 1024
                    }
                }
            } else { try { $pr.Kill() } catch { } }
        } catch { }
        break
    }

    $gpus = New-Object 'System.Collections.Generic.List[object]'
    $qtdNvidia = @($controladores | Where-Object { [string]$_.PNPDeviceID -match 'VEN_10DE' }).Count
    foreach ($c in $controladores) {
        $nome = ([string]$c.Name).Trim()
        $pnp = [string]$c.PNPDeviceID
        $fab = 'outro'
        if ($pnp -match 'VEN_10DE') { $fab = 'NVIDIA' } elseif ($pnp -match 'VEN_1002|VEN_1022') { $fab = 'AMD' } elseif ($pnp -match 'VEN_8086') { $fab = 'Intel' }
        $vram = $null; $fonte = $null
        if ($fab -eq 'NVIDIA' -and $smi.ContainsKey($nome)) { $vram = $smi[$nome]; $fonte = 'nvidia-smi' }
        elseif ($fab -eq 'NVIDIA' -and $smi.Count -eq 1 -and $qtdNvidia -eq 1) { $vram = @($smi.Values)[0]; $fonte = 'nvidia-smi' }
        elseif ($registro.ContainsKey($nome)) { $vram = $registro[$nome] / 1GB; $fonte = 'registro' }
        elseif ($c.AdapterRAM -gt 0) {
            $vram = [double]$c.AdapterRAM / 1GB; $fonte = 'WMI'
            if ([double]$c.AdapterRAM -ge 4293918720) { $fonte = 'WMI (limitado a 4 GB)' }
        }
        if ($null -ne $vram) { $vram = [math]::Round([double]$vram, 1) }
        $basica = ($pnp -match 'BasicDisplay|BasicRender|ROOT\\') -or ($nome -match 'Microsoft Basic|Remote Display|Virtual')
        $dedicada = (-not $basica) -and ($null -ne $vram) -and (($fab -eq 'NVIDIA') -or ($vram -ge 2))
        $gpus.Add([ordered]@{ nome = $nome; fabricante = $fab; vram_gb = $vram; dedicada = $dedicada; fonte = $fonte })
    }
    $vram = 0.0; $gpuNome = $null; $temNvidia = $false
    foreach ($g in $gpus) {
        if (-not $g.dedicada) { continue }
        if ($g.fabricante -eq 'NVIDIA') { $temNvidia = $true }
        if ($g.vram_gb -gt $vram) { $vram = [double]$g.vram_gb; $gpuNome = $g.nome }
    }

    # ---------------------------------------------------------------- discos
    $discoSistema = $null
    try {
        $d = New-Object IO.DriveInfo ([IO.Path]::GetPathRoot([Environment]::SystemDirectory))
        $discoSistema = [ordered]@{ unidade = $d.Name.TrimEnd('\'); livre_gb = [math]::Round($d.AvailableFreeSpace / 1GB, 1) }
        if ($d.AvailableFreeSpace -lt 5GB) { $alertas.Add("pouco espaço livre no disco $($discoSistema.unidade) ($(GB $discoSistema.livre_gb) GB)") }
    } catch { $naoDetectado.Add('espaço livre no disco do sistema') }

    $hd = $null
    try {
        $dh = New-Object IO.DriveInfo ([IO.Path]::GetPathRoot($raiz))
        $barramento = $null
        try {
            $disco = Get-Partition -DriveLetter $dh.Name.Substring(0, 1) -ErrorAction Stop | Get-Disk -ErrorAction Stop
            $barramento = [string]$disco.BusType
        } catch { }
        $mesmoDisco = ($discoSistema -and $dh.Name.TrimEnd('\') -eq $discoSistema.unidade)
        $hd = [ordered]@{
            unidade = $dh.Name.TrimEnd('\'); sistema_arquivos = $dh.DriveFormat; tipo = [string]$dh.DriveType
            barramento = $barramento; livre_gb = [math]::Round($dh.AvailableFreeSpace / 1GB, 1)
            mesmo_disco_do_windows = [bool]$mesmoDisco
            velocidade_usb = 'não detectada aqui (medida no teste de desempenho do Nomad)'
        }
        if ($dh.DriveFormat -ne 'NTFS') { $alertas.Add("o HD do Nomad está em $($dh.DriveFormat): a autoproteção exige NTFS") }
    } catch { $naoDetectado.Add('informações do HD do Nomad') }

    # ---------------------------------------------------------------- decisão
    # (mesmas regras de nomad\versoes.py)
    $tolRam = 0.5; $tolVram = 0.25
    $motivos = New-Object 'System.Collections.Generic.List[string]'
    $vramOk = $vram -ge ($lim.normal_vram_minima_gb - $tolVram)
    $ramNormal = ($null -ne $ramTotal) -and ($ramTotal -ge ($lim.normal_ram_minima_gb - $tolRam))
    if (-not $compativel) {
        $versaoRec = 'incompativel'
        $motivos.Add("o Nomad exige Windows 10 ou 11 de 64 bits (este é $nomeWin, $(if ($is64) {'64'} else {'32'}) bits)")
    } elseif ($null -eq $ramTotal -and -not $vramOk) {
        $versaoRec = 'lite'; $motivos.Add('RAM não detectada: recomendando a versão mais segura')
    } elseif ($vramOk -or $ramNormal) {
        $versaoRec = 'normal'
        $partes = @()
        if ($vramOk) { $partes += "$(if ($gpuNome) {$gpuNome} else {'placa de vídeo'}) com $(GB $vram) GB" }
        if ($null -ne $ramTotal) { $partes += "$(GB $ramTotal) GB de RAM" }
        $motivos.Add(($partes -join ' + '))
    } elseif ($ramTotal -ge ($lim.lite_ram_minima_gb - $tolRam)) {
        $versaoRec = 'lite'; $motivos.Add("$(GB $ramTotal) GB de RAM e sem placa de vídeo com $(GB $lim.normal_vram_minima_gb) GB")
    } else {
        $versaoRec = 'emergencia'; $motivos.Add("só $(GB $ramTotal) GB de RAM (a IA precisa de pelo menos $(GB $lim.lite_ram_minima_gb) GB)")
    }
    if ($avx2 -eq $true) { $motor = if ($temNvidia) { 'cuda' } else { 'sem_cuda' } }
    elseif ($avx -eq $false -and $avx2 -eq $false) { $motor = $null }
    else { $motor = 'pc_antigo' }
    if ($versaoRec -ne 'incompativel') {
        if ($null -eq $motor) {
            if ($versaoRec -ne 'emergencia') { $motivos.Add('processador sem AVX: nenhum motor de IA funciona nele') }
            $versaoRec = 'emergencia'
        } elseif ($avx2 -ne $true -and $versaoRec -eq 'normal') {
            $versaoRec = 'lite'
            $motivos.Add($(if ($avx2 -eq $false) { 'processador sem AVX2' } else { 'AVX2 não detectado' }))
        }
    }
    $moe = ($null -ne $ramTotal) -and ($ramTotal -ge ($lim.moe_ram_minima_gb - $tolRam))
    if ($null -ne $ramLivre -and $ramLivre -lt 4 -and $versaoRec -in @('normal', 'lite')) {
        $alertas.Add("pouca RAM livre agora ($(GB $ramLivre) GB) por causa de programas abertos: feche alguns antes de usar a IA")
    }

    # ---------------------------------------------------------------- ID do PC
    $idPc = $env:NOMAD_ID_PC
    if (-not ($idPc -and $idPc -cmatch '^pc-[0-9a-f]{16}$')) {
        $base = $null
        try {
            $rk = [Microsoft.Win32.RegistryKey]::OpenBaseKey([Microsoft.Win32.RegistryHive]::LocalMachine, [Microsoft.Win32.RegistryView]::Registry64)
            $g = ([string]$rk.OpenSubKey('SOFTWARE\Microsoft\Cryptography').GetValue('MachineGuid')).Trim().ToLowerInvariant()
            if ($g -match '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') { $base = $g }
        } catch { }
        if (-not $base) {
            $serial = ''
            try { $serial = ([string](Get-CimInstance -ClassName Win32_LogicalDisk -Filter "DeviceID='$($env:SystemDrive)'" -ErrorAction Stop).VolumeSerialNumber).ToLowerInvariant() } catch { }
            $base = ([string]$env:COMPUTERNAME).ToLowerInvariant() + '|' + $serial
        }
        $h = [Security.Cryptography.SHA256]::Create().ComputeHash([Text.Encoding]::UTF8.GetBytes('nomad-id-do-pc:' + $base))
        $idPc = 'pc-' + (-join ($h[0..7] | ForEach-Object { $_.ToString('x2') }))
    }

    # ---------------------------------------------------------------- tela
    $nomesMotor = @{ cuda = 'NVIDIA (CUDA)'; sem_cuda = 'sem CUDA (AMD/Intel via Vulkan ou só processador)'; pc_antigo = 'para PCs antigos (sem AVX2)' }
    Escrever ''
    Escrever '  NOMAD · Verificador de compatibilidade' 'Cyan'
    Escrever ('  ' + ('─' * 58)) 'DarkGray'
    Linha 'Windows' "$nomeWin · $(if ($is64) {'64'} else {'32'}) bits · build $build"
    $txtRam = if ($null -ne $ramTotal) { "$(GB $ramTotal) GB" } else { 'não detectada' }
    if ($null -ne $ramLivre) { $txtRam += " (livre agora: $(GB $ramLivre) GB)" }
    Linha 'Memória RAM' $txtRam
    $txtAvx2 = if ($avx2 -eq $true) { 'sim' } elseif ($avx2 -eq $false) { 'NÃO' } else { 'não detectado' }
    Linha 'Processador' "$(if ($cpuNome) {$cpuNome} else {'não detectado'})"
    if ($nucleos) { Linha '' "$nucleos núcleos / $threads threads · AVX2: $txtAvx2" } else { Linha '' "AVX2: $txtAvx2" }
    if ($gpus.Count -eq 0) { Linha 'Placa de vídeo' 'não detectada' }
    $primeira = $true
    foreach ($g in $gpus) {
        $txt = "$($g.nome) · $(if ($null -ne $g.vram_gb) { (GB $g.vram_gb) + ' GB' } else { 'VRAM não detectada' })"
        if ($g.fonte) { $txt += " ($($g.fonte))" }
        if (-not $g.dedicada) { $txt += ' · integrada/básica' }
        Linha $(if ($primeira) {'Placa de vídeo'} else {''}) $txt
        $primeira = $false
    }
    if ($discoSistema) { Linha 'Disco do sistema' "$($discoSistema.unidade) · $(GB $discoSistema.livre_gb) GB livres" }
    if ($hd) {
        $txt = "$($hd.unidade) · $($hd.sistema_arquivos)"
        if ($hd.barramento) { $txt += " · $($hd.barramento)" }
        if ($hd.mesmo_disco_do_windows) { $txt += ' · mesmo disco do Windows (modo de teste)' }
        Linha 'HD do Nomad' $txt
    }
    Escrever ('  ' + ('─' * 58)) 'DarkGray'
    $motivoTxt = $motivos -join ' · '
    switch ($versaoRec) {
        'normal'      { Escrever "  ✅ NORMAL — $motivoTxt" 'Green' }
        'lite'        { Escrever "  ⚠️ LITE — $motivoTxt" 'Yellow' }
        'emergencia'  { Escrever "  ❌ EMERGÊNCIA / sem IA — $motivoTxt" 'Red' }
        'incompativel' { Escrever "  ❌ O NOMAD NÃO RODA NESTE PC — $motivoTxt" 'Red' }
    }
    if ($versaoRec -in @('normal', 'lite')) {
        if ($moe) { Escrever "  ✅ Aguenta o modelo MoE (Qwen3.6 35B-A3B): $(GB $ramTotal) GB de RAM" 'Green' }
        else { Escrever "  · Não aguenta o modelo MoE (precisa de $(GB $lim.moe_ram_minima_gb) GB de RAM)" 'DarkGray' }
        if ($motor) { Escrever "  · Motor de IA indicado: $($motoresCfg[$motor]) · $($nomesMotor[$motor])" 'Gray' }
    }
    foreach ($n in $naoDetectado) { Escrever "  ? Não detectado: $n" 'Yellow' }
    foreach ($a in $alertas) { Escrever "  ⚠ $a" 'Yellow' }

    # ---------------------------------------------------------------- gravação
    $pcs = Join-Path $raiz 'pcs'
    $pastaPc = Join-Path $pcs $idPc
    foreach ($p in @($pcs, $pastaPc)) {
        if (Test-Path -LiteralPath $p) {
            $item = Get-Item -LiteralPath $p -Force
            if (-not $item.PSIsContainer) { throw "$p deveria ser uma pasta" }
            if ($item.LinkType -in @('Junction', 'SymbolicLink')) { throw "a pasta $p foi trocada por um link (possível ataque); o resultado não foi gravado" }
        } else {
            $null = New-Item -ItemType Directory -Path $p
        }
    }
    $resultado = [ordered]@{
        versao_formato = 1
        gerado_em = (Get-Date).ToString('yyyy-MM-dd\THH:mm:sszzz')
        gerado_por = 'verificar_pc.bat'
        id_pc = $idPc
        windows = [ordered]@{ nome = $nomeWin; versao = $ver.ToString(); build = $build; '64_bits' = $is64; compativel = $compativel }
        ram = [ordered]@{ total_gb = $ramTotal; livre_gb = $ramLivre; fonte = $ramFonte }
        cpu = [ordered]@{ nome = $cpuNome; nucleos = $nucleos; threads = $threads; avx = $avx; avx2 = $avx2 }
        gpus = $gpus.ToArray()
        vram_gb = $vram
        disco_sistema = $discoSistema
        hd_nomad = $hd
        recomendacao = [ordered]@{ versao = $versaoRec; motivo = $motivoTxt; motor = $motor; aguenta_moe = $moe }
        limites_usados = $lim
        nao_detectado = $naoDetectado.ToArray()
        alertas = $alertas.ToArray()
    }
    $destino = Join-Path $pastaPc 'compatibilidade.json'
    [IO.File]::WriteAllText($destino, ($resultado | ConvertTo-Json -Depth 6), (New-Object System.Text.UTF8Encoding $false))
    Escrever ''
    Escrever "  Resultado salvo em pcs\$idPc\compatibilidade.json" 'DarkGray'
    Escrever ''
    exit 0
} catch {
    Escrever ''
    Escrever "  ❌ O verificador encontrou um erro: $($_.Exception.Message)" 'Red'
    if ($silencioso) { [Console]::Error.WriteLine($_.Exception.Message) }
    exit 1
}
