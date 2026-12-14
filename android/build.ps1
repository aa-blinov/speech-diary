# Builds the Android shell without Gradle.
# Requires JDK 17 and these SDK pieces:
#   build-tools\android-13   (build-tools 33.0.2)
#   platforms\android-11     (platform 30)
param(
    [string]$Sdk = "D:\android-sdk",
    [string]$Out = "$PSScriptRoot\..\.build\android",
    # Optional default address baked into the APK, e.g. an /app?token=... URL.
    # Only the build copy changes; the repository source keeps the plain URL.
    [string]$DefaultUrl = ""
)
$ErrorActionPreference = "Stop"

$bt = Join-Path $Sdk "build-tools\android-13"
$plat = Join-Path $Sdk "platforms\android-11\android.jar"
$jdk = Get-ChildItem $Sdk -Directory | Where-Object { $_.Name -like "jdk-17*" } | Select-Object -First 1
if (-not $jdk) { throw "JDK 17 not found in $Sdk" }
$java = Join-Path $jdk.FullName "bin"

if (-not (Test-Path $bt)) { throw "build-tools not found: $bt" }
if (-not (Test-Path $plat)) { throw "platform android.jar not found: $plat" }

Remove-Item $Out -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path "$Out\classes", "$Out\dex", "$Out\gen" | Out-Null
Set-Location $PSScriptRoot

& "$bt\aapt2.exe" compile --dir res -o "$Out\res.zip"
& "$bt\aapt2.exe" link -o "$Out\base.apk" -I $plat --manifest AndroidManifest.xml `
    -R "$Out\res.zip" --java "$Out\gen" --auto-add-overlay `
    --min-sdk-version 23 --target-sdk-version 30

$mainSrc = "$PSScriptRoot\src\ru\blinov\dnevnik\MainActivity.java"
if ($DefaultUrl) {
    $srcDir = Join-Path $Out "src\ru\blinov\dnevnik"
    New-Item -ItemType Directory -Force -Path $srcDir | Out-Null
    $code = Get-Content $mainSrc -Raw -Encoding utf8
    $escaped = $DefaultUrl.Replace('\', '\\').Replace('"', '\"')
    $code = [regex]::Replace($code, 'private static final String DEFAULT_URL = "[^"]*";',
        'private static final String DEFAULT_URL = "' + $escaped + '";')
    $mainSrc = Join-Path $srcDir "MainActivity.java"
    Set-Content -Path $mainSrc -Value $code -Encoding utf8 -NoNewline
}

$sources = @($mainSrc, "$Out\gen\ru\blinov\dnevnik\R.java")
& "$java\javac.exe" --release 8 -classpath $plat -d "$Out\classes" @sources

$classes = Get-ChildItem "$Out\classes" -Recurse -Filter *.class | ForEach-Object { $_.FullName }
& "$java\java.exe" -cp "$bt\lib\d8.jar" com.android.tools.r8.D8 --lib $plat --min-api 23 --output "$Out\dex" @classes

& "$java\jar.exe" uf "$Out\base.apk" -C "$Out\dex" classes.dex
& "$bt\zipalign.exe" -f 4 "$Out\base.apk" "$Out\aligned.apk"

# Keep the debug key between builds, otherwise `adb install -r` refuses the update.
$ks = Join-Path (Split-Path $Out -Parent) "debug.keystore"
if (-not (Test-Path $ks)) {
    & "$java\keytool.exe" -genkeypair -keystore $ks -alias androiddebugkey `
        -storepass android -keypass android -keyalg RSA -keysize 2048 -validity 10000 `
        -dname "CN=Android Debug,O=Android,C=US" | Out-Null
}
& "$bt\apksigner.bat" sign --ks $ks --ks-pass pass:android --key-pass pass:android `
    --out "$PSScriptRoot\dnevnik.apk" "$Out\aligned.apk"

& "$bt\apksigner.bat" verify --print-certs "$PSScriptRoot\dnevnik.apk" | Select-Object -First 2
Write-Host "built: $PSScriptRoot\dnevnik.apk"
