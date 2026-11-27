# Desktop Installation Guide (macOS & Windows)

ContextForge ships native, double-click desktop builds via GitHub Releases so you never need Python, Docker, or a terminal.

## macOS (`ContextForge-macOS.dmg`)
1. Download **`ContextForge-macOS.dmg`** from the latest GitHub Release.
2. Open the `.dmg` and drag **ContextForge.app** into your **Applications** folder.
3. Because open-source community builds are not notarized with a paid Apple Developer certificate yet, on first launch macOS Gatekeeper may show an "unidentified developer" notice:
   - **Right-click (or Control-click) `ContextForge.app` → Click Open → Click Open** (only needed once).
   - Or in Terminal: `xattr -cr /Applications/ContextForge.app`
4. ContextForge starts its local engine automatically on `127.0.0.1` and opens your browser.

## Windows (`ContextForge-Windows.exe`)
1. Download **`ContextForge-Windows.exe`** from the latest GitHub Release.
2. Double-click **`ContextForge-Windows.exe`**.
3. If Windows SmartScreen appears on first launch for an unsigned open-source executable, click **More info → Run anyway**.
4. Your local ContextForge studio opens automatically in your default browser, storing projects privately in `%LOCALAPPDATA%\ContextForge\workbench.db`.
