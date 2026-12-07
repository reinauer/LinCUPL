# Native macOS application

The macOS package contains the Qt LinCUPL desktop application, its LinSIM
companion and command-line tools, device descriptions and offline help.
It does not require Homebrew, Qt or other development tools on the user's
machine. Drag LinCUPL into Applications and open it from Finder. LinSIM
can be launched from LinCUPL's simulator action.

## Release baseline

`cmake/macos-qt.json` pins the Qt source release and its SHA-256 digest,
the minimum OS version (macOS 13.0), and the architectures (Apple Silicon
and Intel). Build both Qt and LinCUPL with these settings. Changing only
the application's deployment target cannot make newer Qt binaries run on
an older system.

The package verifier examines every Mach-O architecture in every shipped
executable, framework and plugin. It rejects deployment targets above the
baseline, missing architectures, missing libraries, and runtime dependencies
outside the bundle other than Apple's system libraries. These checks do
not replace runtime testing on the oldest supported OS.

## Build

Use a full Xcode installation, CMake 3.24 or newer, Ninja and Python 3.12
or newer. Select the desired Xcode without changing the system-wide setting:

```sh
export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
python3 tools/macos-build-qt.py
python3 wincupl-extract-data
cmake -S . -B build/macos -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_OSX_DEPLOYMENT_TARGET=13.0 \
  '-DCMAKE_OSX_ARCHITECTURES=arm64;x86_64' \
  -DQt6_DIR="$PWD/build/macos-qt/install/lib/cmake/Qt6" \
  -DLINCUPL_USE_QTHELP=OFF
cmake --build build/macos --parallel 8
python3 tools/macos-package.py
python3 tests/macos_package.py build/package/LinCUPL.app
python3 tools/macos-dmg.py build/package/LinCUPL.app build/LinCUPL.dmg
```

The Qt build uses bundled dependency sources instead of Homebrew libraries.
It includes the ARM intrinsic header required by newer Clang versions.
Qt Help is optional; the package uses the existing offline HTML help viewer
so QtBase is sufficient. The build remains outside the source checkout's
tracked files. Output directories must be new to prevent overwriting an
existing package.

The support-data step stages the device categories, diagnostic descriptions,
macros and reference examples also used by the desktop Windows package.
The default `lincupl.dl` is compiled from the checked-in device descriptions.

The DMG step uses Finder to save the window background and icon positions.
macOS may ask for permission to automate Finder. Artwork is committed so
normal packaging needs no SVG renderer. To regenerate it from the editable
SVGs, install librsvg and run `sh packaging/macos/render.sh`.

## Signing and distribution

Without a signing identity, the package is ad-hoc signed for local testing.
For direct distribution, supply a Developer ID Application identity:

```sh
export LINCUPL_CODESIGN_IDENTITY='Developer ID Application: Your Name (TEAMID)'
export LINCUPL_NOTARY_PROFILE='your-notarytool-keychain-profile'
python3 tools/macos-package.py --output build/signed
python3 tools/macos-dmg.py build/signed/LinCUPL.app build/LinCUPL-signed.dmg
```

Nested executables and frameworks are signed individually before the app.
The DMG is signed, submitted to Apple's notary service and stapled only when
the corresponding settings are supplied. Credentials stay in the keychain;
the scripts do not store them. Verification failures stop packaging.

The app includes Qt license texts, third-party notices, the corresponding
source archive and compatibility patch, and the build recipe under
`Contents/Resources/licenses/Qt`. Qt is dynamically linked. Modified builds
can be packaged with ad-hoc signatures for local use.

This is the direct-download packaging path. Mac App Store submission needs
separate sandbox entitlements, persistent access to user-selected folders,
permission handling for compiler subprocesses, App Store distribution signing
and App Review. Notarization alone does not complete those steps.

## Validation

```sh
python3 tools/macos-package.py --verify build/package/LinCUPL.app
python3 tests/macos_package.py build/package/LinCUPL.app --architecture arm64
python3 tests/macos_package.py build/package/LinCUPL.app --architecture x86_64
```

The package test copies and renames the app into a temporary path containing
spaces, removes development-library environment overrides and restricts PATH
to system tools. It launches both GUI executables, compiles and simulates a
design, checks JEDEC decoding and runs all three ATF150x fitters. Testing the
Intel slice on Apple Silicon requires Rosetta. Release testing should also
exercise Finder document opening, Help and the LinSIM action on macOS 13
and the current OS, using a clean user account without development tools.
