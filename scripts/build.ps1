#Requires -Version 5.1
# Portable folder: python.org's signed embeddable Python + locked wheels + our package.
# Produces dist\PDFUnleashed, smoke-tests it, then writes ZIP and SHA256. See docs/adr/0003-packaging.md.
param([string]$Version)  # without: the one in pyproject.toml
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$PyVersion = '3.14.10'
$PySha256 = '90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159'

function Assert-Exit([string]$What) { if ($LASTEXITCODE) { throw "$What fehlgeschlagen (Code $LASTEXITCODE)." } }

# --- signed runtime
New-Item -ItemType Directory -Force build\portable | Out-Null
$archive = "build\portable\python-$PyVersion-embed-amd64.zip"
if (-not (Test-Path -LiteralPath $archive)) {
    Invoke-WebRequest "https://www.python.org/ftp/python/$PyVersion/python-$PyVersion-embed-amd64.zip" -OutFile $archive -UseBasicParsing
}
if ((Get-FileHash -LiteralPath $archive).Hash -ne $PySha256) { throw 'Python-Archiv: SHA256 stimmt nicht.' }
$root = 'dist\PDFUnleashed'
if (Test-Path -LiteralPath $root) { Remove-Item -LiteralPath $root -Recurse -Force }
Expand-Archive -LiteralPath $archive -DestinationPath "$root\runtime"
foreach ($f in 'python.exe', 'pythonw.exe', 'python314.dll') {
    $sig = Get-AuthenticodeSignature -LiteralPath "$root\runtime\$f"
    if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'Python Software Foundation') {
        throw "$f ist nicht von der Python Software Foundation signiert."
    }
}
# No site-packages, no PYTHON* variables, nothing from the user's own Python.
Set-Content -LiteralPath "$root\runtime\python314._pth" -Value 'python314.zip', '.', '..\app' -Encoding ascii

# --- locked dependencies and our code
$req = 'build\portable\requirements.txt'
uv export --locked --extra ocr --no-dev --no-emit-project --quiet --output-file $req; Assert-Exit 'uv export'
uv pip install --target "$root\app" --python-version 3.14 --only-binary ':all:' --require-hashes --no-config --quiet -r $req; Assert-Exit 'uv pip install'
Copy-Item -Recurse src\pdfunleashed "$root\app\pdfunleashed"
Get-ChildItem -LiteralPath "$root\app" -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force
Remove-Item -Recurse -Force -LiteralPath "$root\app\bin" -ErrorAction SilentlyContinue  # unused launchers

# --- drop what is never loaded
$qt = "$root\app\PySide6"
Get-ChildItem -LiteralPath $qt -File | Where-Object {
    $_.Name -match '^(Qt6?(Qml|Quick|Network|OpenGL|DBus|Designer|Test|Sql|Help|UiTools|Labs|VirtualKeyboard|Xml|Concurrent))|^opengl32sw|\.exe$|\.pyi$|^avcodec|^avformat|^avutil|^sw(re|sc)'
} | Remove-Item -Force
foreach ($d in 'qml', 'include', 'metatypes', 'typesystems', 'glue', 'scripts', 'support', 'doc', 'resources') {
    Remove-Item -Recurse -Force -LiteralPath "$qt\$d" -ErrorAction SilentlyContinue
}
Get-ChildItem -LiteralPath "$qt\translations" -ErrorAction SilentlyContinue | Where-Object Name -notmatch '^qtbase_(de|en|fr|it)' | Remove-Item -Recurse -Force
Get-ChildItem -LiteralPath "$qt\plugins" -ErrorAction SilentlyContinue | Where-Object Name -notin 'platforms', 'styles', 'imageformats', 'iconengines', 'printsupport' | Remove-Item -Recurse -Force
Get-ChildItem -LiteralPath "$root\app\cv2" -Filter '*videoio_ffmpeg*' -ErrorAction SilentlyContinue | Remove-Item -Force
# Clean Windows has no VC++ runtime; the application directory is searched first by every DLL.
Get-ChildItem -LiteralPath $qt -Filter 'msvcp140*.dll' | Copy-Item -Destination "$root\runtime"

# --- program icon, for shortcuts and "Oeffnen mit"
uv run --locked python scripts\make_icon.py "$root\PDF Unleashed.ico"; Assert-Exit 'Programmsymbol'

# --- starter, documents
if (-not $Version) { $Version = (Select-String -Path pyproject.toml -Pattern '^version = "([\d.]+)').Matches[0].Groups[1].Value }
if ($Version -notmatch '^\d{1,4}\.\d{1,4}\.\d{1,4}$') { throw "Keine Versionsnummer: $Version" }
$now = [TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow, 'UTC', 'W. Europe Standard Time')  # GitHub's computers run on UTC
$stamp = $now.ToString('dd.MM.yyyy, HH:mm', [cultureinfo]::InvariantCulture)  # shown to the user
Set-Content -LiteralPath "$root\build.txt" -Value $Version, $stamp -Encoding ascii
$source = 'build\portable\launcher.cs'
(Get-Content -Raw -Encoding UTF8 packaging\launcher.cs).Replace('@VERSION@', $Version).Replace('@STAMP@', $stamp) | Set-Content -LiteralPath $source -Encoding UTF8
$csc = "$env:SystemRoot\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$icon = "/win32icon:$root\PDF Unleashed.ico"
# The C# compiler that comes with Windows; what it makes needs nothing that Windows lacks.
& $csc /nologo /target:winexe /platform:x64 /optimize+ /reference:System.Windows.Forms.dll $icon "/out:$root\PDF Unleashed.exe" $source; Assert-Exit 'Starter'
Get-Item -LiteralPath "$root\PDF Unleashed.exe" | Out-Null  # gone at once would mean: quarantined
New-Item -ItemType Directory -Force "$root\licenses" | Out-Null
Copy-Item docs\licenses\*, LICENSE "$root\licenses"
Copy-Item -LiteralPath "$root\runtime\LICENSE.txt" "$root\licenses\python-LICENSE.txt"

# --- smoke test from a path with spaces and umlauts, without the developer's PATH or Python variables
$test = Join-Path $env:TEMP "PDF Unleashed Pr$([char]0xFC)fung $PID"
Copy-Item -Recurse -LiteralPath $root $test
$out = Join-Path (Get-Location) 'artifacts\smoke_portable'
$path = $env:PATH
try {
    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
    $p = Start-Process -FilePath "$test\PDF Unleashed.exe" -ArgumentList '--smoke-test', "`"$out`"" -PassThru
    if (-not $p.WaitForExit(120000)) { $p.Kill(); throw 'Smoke-Test: Zeitlimit erreicht.' }
    if ($p.ExitCode) { throw "Smoke-Test fehlgeschlagen, siehe $out\smoke.json" }
} finally {
    $env:PATH = $path
    Remove-Item -Recurse -Force -LiteralPath $test -ErrorAction SilentlyContinue
}

$zip = 'dist\PDFUnleashed-win-x64.zip'
Compress-Archive -Path $root -DestinationPath $zip -Force
"$((Get-FileHash -LiteralPath $zip).Hash.ToLower())  $(Split-Path -Leaf $zip)" | Set-Content -LiteralPath "$zip.sha256"

# --- setup program: the ZIP with a window around it; tried out in a sandbox folder
$setup = 'dist\PDF-Unleashed-Setup.exe'
$source = 'build\portable\setup.cs'
(Get-Content -Raw -Encoding UTF8 packaging\setup.cs).Replace('@VERSION@', $Version).Replace('@STAMP@', $stamp) | Set-Content -LiteralPath $source -Encoding UTF8
& $csc /nologo /target:winexe /platform:x64 /optimize+ /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.IO.Compression.dll /reference:System.IO.Compression.FileSystem.dll "/resource:$zip,program.zip" $icon "/out:$setup" $source; Assert-Exit 'Setup'
$box = Join-Path $env:TEMP "PDF Unleashed Pr$([char]0xFC)fung $PID"
try {
    $p = Start-Process -FilePath $setup -ArgumentList "/quiet /desktop /sandbox=`"$box`" /log=`"$box.log`"" -PassThru
    if (-not $p.WaitForExit(300000)) { $p.Kill(); throw 'Setup-Test: Zeitlimit erreicht.' }
    if ($p.ExitCode) { throw "Setup-Test fehlgeschlagen (Code $($p.ExitCode)), siehe $box.log" }
    foreach ($f in 'PDF Unleashed\PDF Unleashed.exe', 'PDF Unleashed\install.json', 'Menu\PDF Unleashed.lnk', 'Desktop\PDF Unleashed.lnk') {
        if (-not (Test-Path -LiteralPath "$box\$f")) { throw "Setup-Test: $f fehlt." }
    }
    # options of the command line: a folder of its own, rules, a wrong option (ADR-0014)
    $p = Start-Process -FilePath $setup -ArgumentList "/S /sandbox=`"$box`" /dir=`"$box\Eigener Ordner\`" /nostartmenu /noupdates /lang=fr" -PassThru
    if (-not $p.WaitForExit(300000) -or $p.ExitCode) { throw "Setup-Test mit Optionen fehlgeschlagen (Code $($p.ExitCode))." }
    if ((Get-Content -Raw "$box\Eigener Ordner\policy.json") -notmatch '"language": "fr"') { throw 'Setup-Test: Vorgaben fehlen.' }
    $p = Start-Process -FilePath $setup -ArgumentList '/quiet /gibtsnicht' -PassThru
    if (-not $p.WaitForExit(30000) -or $p.ExitCode -ne 87) { throw "Setup-Test: falsche Option gab Code $($p.ExitCode) statt 87." }
    $p = Start-Process -FilePath "$box\PDF Unleashed\PDF Unleashed.exe" -ArgumentList '--smoke-test', "`"$out`"" -PassThru
    if (-not $p.WaitForExit(120000)) { $p.Kill(); throw 'Setup-Test: Zeitlimit erreicht.' }
    if ($p.ExitCode) { throw "Installierte App: Smoke-Test fehlgeschlagen, siehe $out\smoke.json" }
} finally {
    Remove-Item -Recurse -Force -LiteralPath $box, "$box.log" -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force -LiteralPath 'HKCU:\Software\PDFUnleashedSandbox' -ErrorAction SilentlyContinue
}
"$((Get-FileHash -LiteralPath $setup).Hash.ToLower())  $(Split-Path -Leaf $setup)" | Set-Content -LiteralPath "$setup.sha256"
$mb = [math]::Round((Get-ChildItem -LiteralPath $root -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)
# --- what installed copies look at to learn of a newer version (ADR-0009)
$about = [ordered]@{ version = $Version; size = (Get-Item -LiteralPath $zip).Length; sha256 = (Get-FileHash -LiteralPath $zip).Hash.ToLower() }
[IO.File]::WriteAllText((Join-Path (Get-Location) 'dist\update.json'), ($about | ConvertTo-Json))
Write-Host "PASS $zip (Ordner $mb MB, ZIP $([math]::Round((Get-Item $zip).Length / 1MB)) MB)"
