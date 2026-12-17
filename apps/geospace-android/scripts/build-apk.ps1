param(
    [switch]$Online,
    [switch]$Release
)

$ErrorActionPreference = 'Stop'

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$AndroidRoot = Split-Path -Parent $ScriptDir
$RepoRoot = Split-Path -Parent (Split-Path -Parent $AndroidRoot)

$SdkPath = if ($env:ANDROID_HOME) { $env:ANDROID_HOME }
    elseif ($env:ANDROID_SDK_ROOT) { $env:ANDROID_SDK_ROOT }
    else { Join-Path $env:LOCALAPPDATA 'Android\Sdk' }
if (-not (Test-Path $SdkPath)) {
    throw "Android SDK not found at $SdkPath. Set ANDROID_HOME or install Android SDK."
}

$StudioJbr = Join-Path $env:ProgramFiles 'Android\Android Studio\jbr'
$JavaHome = if ($env:JAVA_HOME -and (Test-Path (Join-Path $env:JAVA_HOME 'bin\java.exe'))) {
    $env:JAVA_HOME
} elseif (Test-Path (Join-Path $StudioJbr 'bin\java.exe')) {
    $StudioJbr
} else {
    throw 'JDK 17+ not found. Set JAVA_HOME or install Android Studio.'
}

$GradleBat = Get-ChildItem (Join-Path $env:USERPROFILE '.gradle\wrapper\dists\gradle-8.13*') -Recurse -Filter 'gradle.bat' -ErrorAction SilentlyContinue |
    Select-Object -First 1 -ExpandProperty FullName
if (-not $GradleBat) {
    $cmd = Get-Command gradle -ErrorAction SilentlyContinue
    if ($cmd) { $GradleBat = $cmd.Source }
}
if (-not $GradleBat) {
    throw 'Gradle 8.13 binary not found in ~/.gradle/wrapper/dists or PATH.'
}

$StageDir = Join-Path $env:LOCALAPPDATA 'Temp\geospace-android-build'
New-Item -ItemType Directory -Force -Path $StageDir | Out-Null

# Mirror source from WSL UNC path into short ASCII Windows dir for fast Gradle/AGP execution.
& robocopy $AndroidRoot $StageDir /MIR /XD .gradle build app\build .idea /XF local.properties *.apk *.aab /NFL /NDL /NJH /NJS /NC /NS | Out-Null
if ($LASTEXITCODE -ge 8) {
    throw "robocopy failed with exit code $LASTEXITCODE"
}

$EscapedSdk = $SdkPath.Replace('\', '\\')
Set-Content -Path (Join-Path $StageDir 'local.properties') -Value "sdk.dir=$EscapedSdk" -Encoding Ascii

$env:JAVA_HOME = $JavaHome
$env:ANDROID_HOME = $SdkPath
$env:ANDROID_SDK_ROOT = $SdkPath
$env:PATH = "$(Join-Path $JavaHome 'bin');$env:PATH"

$Tasks = if ($Release) { @('testDebugUnitTest', 'assembleRelease') } else { @('testDebugUnitTest', 'assembleDebug') }
Push-Location $StageDir
try {
    if (-not $Online) {
        Write-Host "Running Gradle offline: $($Tasks -join ' ')"
        & $GradleBat @Tasks --offline --no-daemon --console=plain
        if ($LASTEXITCODE -ne 0) {
            Write-Host 'Offline build could not resolve all artifacts; retrying online...'
            & $GradleBat @Tasks --no-daemon --console=plain
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        }
    } else {
        Write-Host "Running Gradle online: $($Tasks -join ' ')"
        & $GradleBat @Tasks --no-daemon --console=plain
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
} finally {
    Pop-Location
}

$ApkSource = if ($Release) {
    Join-Path $StageDir 'app\build\outputs\apk\release\app-release-unsigned.apk'
} else {
    Join-Path $StageDir 'app\build\outputs\apk\debug\app-debug.apk'
}
if (-not (Test-Path $ApkSource)) {
    throw "Expected APK not found at $ApkSource"
}

$ReleaseDir = Join-Path $RepoRoot 'releases'
New-Item -ItemType Directory -Force -Path $ReleaseDir | Out-Null
$ApkDest = if ($Release) { Join-Path $ReleaseDir 'geospace-android-release-unsigned.apk' } else { Join-Path $ReleaseDir 'geospace-android-debug.apk' }
Copy-Item -Path $ApkSource -Destination $ApkDest -Force

$Hash = (Get-FileHash -Path $ApkDest -Algorithm SHA256).Hash
$SizeMB = [Math]::Round((Get-Item $ApkDest).Length / 1MB, 2)
Write-Host "APK built: $ApkDest ($SizeMB MB, SHA256=$Hash)"
