#!/bin/bash
# Builds EngineHoursWidget.exe on Linux. Needs: apt install mono-mcs mono-runtime libmono-system-windows-forms4.0-cil libgdiplus
# Always compile against the Windows reference assemblies, never against Mono's own libraries:
# Mono has methods that .NET Framework on Windows does not, and the program would crash there.
set -e
cd "$(dirname "$0")"
[ -d build/ref ] || git clone -q --depth 1 https://github.com/mono/reference-assemblies build/ref
N=build/ref/v4.5
R="-nostdlib -noconfig"
for a in mscorlib System System.Core System.IO.Compression System.Xml System.Xml.Linq System.Drawing System.Windows.Forms; do R="$R -r:$N/$a.dll"; done
R="$R -resource:src/app.ico,app.ico"
mcs -target:winexe -platform:anycpu -optimize $R -win32icon:src/app.ico -main:Main_ -out:EngineHoursWidget.exe src/*.cs
mcs $R -main:Stress -out:build/stress.exe src/*.cs tests/Stress.cs
mcs $R -main:Shot -out:build/shot.exe src/*.cs tests/Shot.cs
mcs $R -main:Sizes -out:build/sizes.exe src/*.cs tests/Sizes.cs
echo "Built EngineHoursWidget.exe"
