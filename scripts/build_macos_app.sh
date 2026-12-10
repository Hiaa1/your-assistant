#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
MACOS_DIR="$ROOT_DIR/macos"
DIST_DIR="$ROOT_DIR/dist"
APP_NAME="YourAssistant"
APP_VERSION="0.2.0"
RELEASE_MODE=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --release)
      RELEASE_MODE=true
      shift
      ;;
    --version)
      APP_VERSION="${2:?--version requires a value}"
      shift 2
      ;;
    -h|--help)
      echo "Usage: $0 [--release] [--version <x.y.z>]"
      echo "  default    Build local dist/YourAssistant.app (embeds current repo path)"
      echo "  --release  Build privacy-free distributable DMG in dist/ (no local path)"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

ARCH="$(uname -m)"
STAGE_DIR=""
if [[ "$RELEASE_MODE" == "true" ]]; then
  STAGE_DIR="$(mktemp -d)"
  trap 'rm -rf "$STAGE_DIR"' EXIT
  APP_BUNDLE="$STAGE_DIR/${APP_NAME}.app"
else
  APP_BUNDLE="$DIST_DIR/${APP_NAME}.app"
fi
CONTENTS="$APP_BUNDLE/Contents"
MACOS_BIN_DIR="$CONTENTS/MacOS"
RESOURCES_DIR="$CONTENTS/Resources"

echo "==> Building SwiftUI macOS app (release, version ${APP_VERSION})..."
if [[ "$RELEASE_MODE" == "true" ]]; then
  swift build --package-path "$MACOS_DIR" -c release \
    -Xswiftc -file-prefix-map -Xswiftc "${ROOT_DIR}=." \
    -Xswiftc -file-prefix-map -Xswiftc "${HOME}=~"
else
  swift build --package-path "$MACOS_DIR" -c release
fi

BIN_PATH="$MACOS_DIR/.build/release/YourAssistantApp"
if [[ ! -x "$BIN_PATH" ]]; then
  echo "ERROR: built binary not found at $BIN_PATH" >&2
  exit 1
fi

echo "==> Assembling $APP_BUNDLE..."
rm -rf "$APP_BUNDLE"
mkdir -p "$MACOS_BIN_DIR" "$RESOURCES_DIR"
cp "$BIN_PATH" "$MACOS_BIN_DIR/$APP_NAME"
chmod +x "$MACOS_BIN_DIR/$APP_NAME"

# 拷贝项目内点阵字体、像素天气与像素 Emoji 到 App Bundle Resources（拖到 /Applications 也可离线读取）
PIXEL_DEST="$RESOURCES_DIR/pixel_assets"
mkdir -p "$PIXEL_DEST/fonts" "$PIXEL_DEST/weather" "$PIXEL_DEST/emoji"
if [[ -f "$ROOT_DIR/src/your_assistant/static/fonts/ChillBitmap_16px.ttf" ]]; then
  cp "$ROOT_DIR/src/your_assistant/static/fonts/ChillBitmap_16px.ttf" "$PIXEL_DEST/fonts/"
fi
cp "$ROOT_DIR/src/your_assistant/static/weather/"*.png "$PIXEL_DEST/weather/" 2>/dev/null || true
cp "$ROOT_DIR/src/your_assistant/static/emoji/"*.png "$PIXEL_DEST/emoji/" 2>/dev/null || true

# 使用原生 CoreGraphics 绘制 Classic Macintosh 复古点阵小电脑 AppIcon.icns
ICONSET_DIR="$(mktemp -d)/AppIcon.iconset"
mkdir -p "$ICONSET_DIR"
swift - "$ICONSET_DIR" <<'SWIFT'
import AppKit
import Foundation

let outDir = URL(fileURLWithPath: CommandLine.arguments[1])
let sizes = [16, 32, 64, 128, 256, 512]

func renderIcon(pixelSize: Int) -> Data? {
    let s = CGFloat(pixelSize)
    guard let rep = NSBitmapImageRep(
        bitmapDataPlanes: nil,
        pixelsWide: pixelSize,
        pixelsHigh: pixelSize,
        bitsPerSample: 8,
        samplesPerPixel: 4,
        hasAlpha: true,
        isPlanar: false,
        colorSpaceName: .deviceRGB,
        bytesPerRow: 0,
        bitsPerPixel: 0
    ) else { return nil }

    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    let ctx = NSGraphicsContext.current!.cgContext
    ctx.setShouldAntialias(false)

    // macOS 图标圆角底板（Classic Mac 暖象牙桌布）
    let inset = s * 0.08
    let rect = CGRect(x: inset, y: inset, width: s - inset * 2, height: s - inset * 2)
    let path = CGPath(roundedRect: rect, cornerWidth: s * 0.20, cornerHeight: s * 0.20, transform: nil)
    ctx.saveGState()
    ctx.addPath(path)
    ctx.clip()
    ctx.setFillColor(NSColor(calibratedRed: 0.906, green: 0.894, blue: 0.863, alpha: 1.0).cgColor)
    ctx.fill(rect)

    // 机身（Classic Macintosh 128K 复古米色外壳）
    let bodyRect = CGRect(x: s * 0.22, y: s * 0.16, width: s * 0.56, height: s * 0.68)
    let bw = max(1, floor(s * 0.025))
    let sh = max(2, floor(s * 0.032))

    ctx.setFillColor(NSColor.black.withAlphaComponent(0.22).cgColor)
    ctx.fill(bodyRect.offsetBy(dx: sh, dy: -sh))

    ctx.setFillColor(NSColor(calibratedRed: 0.96, green: 0.94, blue: 0.88, alpha: 1.0).cgColor)
    ctx.fill(bodyRect)
    ctx.setStrokeColor(NSColor(calibratedRed: 0.12, green: 0.12, blue: 0.14, alpha: 1.0).cgColor)
    ctx.setLineWidth(bw)
    ctx.stroke(bodyRect)

    // 上半部 CRT 屏幕（暗黑荧光点阵屏）
    let screenRect = CGRect(
        x: bodyRect.minX + s * 0.075,
        y: bodyRect.minY + bodyRect.height * 0.36,
        width: bodyRect.width - s * 0.15,
        height: bodyRect.height * 0.50
    )
    ctx.setFillColor(NSColor(calibratedRed: 0.10, green: 0.11, blue: 0.11, alpha: 1.0).cgColor)
    ctx.fill(screenRect)
    ctx.stroke(screenRect)

    // 屏幕内 Happy Mac 9x9 荧光绿像素笑脸
    let face = [
        "000000000",
        "001000100",
        "001000100",
        "000010000",
        "000010000",
        "010000010",
        "001111100",
        "000000000",
        "000000000",
    ]
    let cell = floor(min(screenRect.width, screenRect.height) / 10.0)
    if cell >= 1 {
        let grid = cell * 9
        let ox = floor(screenRect.midX - grid / 2)
        let oy = floor(screenRect.midY - grid / 2)
        ctx.setFillColor(NSColor(calibratedRed: 0.36, green: 0.90, blue: 0.48, alpha: 1.0).cgColor)
        for (r, row) in face.enumerated() {
            for (c, ch) in row.enumerated() where ch == "1" {
                ctx.fill(CGRect(x: ox + CGFloat(c) * cell, y: oy + CGFloat(8 - r) * cell, width: cell, height: cell))
            }
        }
    }

    // 软盘插槽（右侧细长黑条）
    let slotW = bodyRect.width * 0.34
    let slotH = max(2, floor(s * 0.025))
    ctx.setFillColor(NSColor(calibratedRed: 0.18, green: 0.18, blue: 0.20, alpha: 1.0).cgColor)
    ctx.fill(CGRect(x: bodyRect.maxX - s * 0.08 - slotW, y: bodyRect.minY + bodyRect.height * 0.19, width: slotW, height: slotH))

    // 左下角经典六色彩虹小条
    let rainbow: [NSColor] = [
        NSColor(calibratedRed: 0.38, green: 0.73, blue: 0.27, alpha: 1),
        NSColor(calibratedRed: 0.96, green: 0.74, blue: 0.18, alpha: 1),
        NSColor(calibratedRed: 0.94, green: 0.49, blue: 0.18, alpha: 1),
        NSColor(calibratedRed: 0.85, green: 0.22, blue: 0.24, alpha: 1),
        NSColor(calibratedRed: 0.56, green: 0.26, blue: 0.63, alpha: 1),
        NSColor(calibratedRed: 0.16, green: 0.55, blue: 0.84, alpha: 1),
    ]
    let stripeW = max(2, floor(s * 0.08))
    let stripeH = max(1, floor(s * 0.014))
    let sx = bodyRect.minX + s * 0.075
    let sy = bodyRect.minY + bodyRect.height * 0.14
    for (idx, color) in rainbow.enumerated() {
        ctx.setFillColor(color.cgColor)
        ctx.fill(CGRect(x: sx, y: sy + CGFloat(5 - idx) * stripeH, width: stripeW, height: stripeH))
    }

    ctx.restoreGState()
    NSGraphicsContext.restoreGraphicsState()
    return rep.representation(using: .png, properties: [:])
}

for base in sizes {
    if let d1 = renderIcon(pixelSize: base) {
        try? d1.write(to: outDir.appendingPathComponent("icon_\(base)x\(base).png"))
    }
    if let d2 = renderIcon(pixelSize: base * 2) {
        try? d2.write(to: outDir.appendingPathComponent("icon_\(base)x\(base)@2x.png"))
    }
}
SWIFT

if command -v iconutil >/dev/null 2>&1; then
  iconutil -c icns "$ICONSET_DIR" -o "$RESOURCES_DIR/AppIcon.icns" || true
fi
rm -rf "$(dirname "$ICONSET_DIR")"

cat > "$CONTENTS/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>zh_CN</string>
  <key>CFBundleExecutable</key>
  <string>${APP_NAME}</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundleIdentifier</key>
  <string>local.your-assistant.macos</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>Your Assistant</string>
  <key>CFBundleDisplayName</key>
  <string>Your Assistant</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>${APP_VERSION}</string>
  <key>CFBundleVersion</key>
  <string>2</string>
  <key>LSMinimumSystemVersion</key>
  <string>14.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSCalendarsFullAccessUsageDescription</key>
  <string>Your Assistant 需要读取和写入您的 macOS 日历，用于展示今日日程与自然语言添加日程。</string>
  <key>NSCalendarsUsageDescription</key>
  <string>Your Assistant 需要访问您的 macOS 日历以同步日程。</string>
  <key>NSBluetoothAlwaysUsageDescription</key>
  <string>Your Assistant 需要使用蓝牙连接并刷新您的 7.5 寸墨水屏。</string>
  <key>NSAppTransportSecurity</key>
  <dict>
    <key>NSAllowsLocalNetworking</key>
    <true/>
  </dict>
PLIST

if [[ "$RELEASE_MODE" != "true" ]]; then
  cat >> "$CONTENTS/Info.plist" <<PLIST
  <key>YourAssistantProjectRoot</key>
  <string>${ROOT_DIR}</string>
PLIST
fi

cat >> "$CONTENTS/Info.plist" <<'PLIST'
</dict>
</plist>
PLIST

# 本机 ad-hoc 签名，保证 macOS 通知/启动体验顺畅
if command -v codesign >/dev/null 2>&1; then
  codesign --force --deep --sign - "$APP_BUNDLE" >/dev/null 2>&1 || true
fi

if [[ "$RELEASE_MODE" == "true" ]]; then
  mkdir -p "$DIST_DIR"
  DMG_NAME="${APP_NAME}-v${APP_VERSION}-macos-${ARCH}.dmg"
  DMG_PATH="$DIST_DIR/$DMG_NAME"
  DMG_STAGE="$STAGE_DIR/dmg_root"
  mkdir -p "$DMG_STAGE"
  cp -R "$APP_BUNDLE" "$DMG_STAGE/"
  ln -s /Applications "$DMG_STAGE/Applications"
  rm -f "$DMG_PATH" "${DMG_PATH}.sha256"

  echo "==> Creating distributable DMG: $DMG_PATH..."
  hdiutil create \
    -volname "Your Assistant ${APP_VERSION}" \
    -srcfolder "$DMG_STAGE" \
    -ov \
    -format UDZO \
    "$DMG_PATH" >/dev/null

  (cd "$DIST_DIR" && shasum -a 256 "$DMG_NAME" > "${DMG_NAME}.sha256")
  echo "==> Release DMG built successfully: $DMG_PATH"
  cat "${DMG_PATH}.sha256"
else
  echo "==> Built successfully: $APP_BUNDLE"
fi
