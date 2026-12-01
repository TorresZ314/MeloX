#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUILD="${BUILD_DIR:-$ROOT/build}"
PROJECT="$ROOT/MeloX.xcodeproj"
BUILD_VARIANT="${MELOX_BUILD_BUNDLE_VARIANT:-legacy}"
INCLUDE_WATCH="${MELOX_INCLUDE_WATCH:-0}"
SCHEME="MeloX"
APP_NAME="MeloX"
DERIVED_DATA="$BUILD/DerivedData-iOS"
STAGING="$BUILD/IPA"
IPA_PATH="$BUILD/MeloX-iOS-unsigned.ipa"
RELEASE_NOTES_PATH="$BUILD/ReleaseNotes.json"
RELEASE_NOTES_MARKDOWN_PATH="$BUILD/ReleaseNotes.md"
TEMPORARY_PROJECT=""

cleanup_temporary_build_inputs() {
  if [[ -n "$TEMPORARY_PROJECT" && -d "$TEMPORARY_PROJECT" ]]; then
    rm -rf -- "$TEMPORARY_PROJECT"
  fi
}

trap cleanup_temporary_build_inputs EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

case "$INCLUDE_WATCH" in
  0|1) ;;
  *) echo "MELOX_INCLUDE_WATCH must be 0 or 1" >&2; exit 1 ;;
esac

case "$BUILD_VARIANT" in
  legacy) EXPECTED_APP_BUNDLE_ID="moye.MeloX" ;;
  testflight) EXPECTED_APP_BUNDLE_ID="azki.moye.MeloX" ;;
  *) echo "MELOX_BUILD_BUNDLE_VARIANT must be legacy or testflight" >&2; exit 1 ;;
esac
EXPECTED_WIDGET_BUNDLE_ID="$EXPECTED_APP_BUNDLE_ID.LyricsWidget"
EXPECTED_WATCH_BUNDLE_ID="$EXPECTED_APP_BUNDLE_ID.watchkitapp"

rm -rf "$DERIVED_DATA" "$STAGING"
rm -f "$IPA_PATH" "$RELEASE_NOTES_PATH" "$RELEASE_NOTES_MARKDOWN_PATH"
mkdir -p "$BUILD"

if [[ "$BUILD_VARIANT" == "legacy" || "$INCLUDE_WATCH" == 0 ]]; then
  # Keep SRCROOT and local Swift package paths relative to the checkout.
  project_copy="$ROOT/.MeloX-iOS-Build-$$.xcodeproj"
  mkdir "$project_copy"
  TEMPORARY_PROJECT="$project_copy"
  ditto --norsrc "$PROJECT" "$TEMPORARY_PROJECT"
  PROJECT="$TEMPORARY_PROJECT"
  project_name="$(basename "$PROJECT")"
  find "$PROJECT" -name '*.xcscheme' -type f -exec \
    sed -i '' -e "s#container:MeloX.xcodeproj#container:$project_name#g" {} +
fi

if [[ "$INCLUDE_WATCH" == 0 ]]; then
  # Remove the Watch dependency and embed phase from the iOS target before
  # Xcode plans the build. The Lyrics Widget remains a target dependency.
  sed -i '' \
    -e '/^[[:space:]]*B1000000000000000000000E \/\* PBXTargetDependency \*\/,$/d' \
    -e '/^[[:space:]]*B1000000000000000000000C \/\* Embed Watch Content \*\/,$/d' \
    "$PROJECT/project.pbxproj"
fi

if [[ "$BUILD_VARIANT" == "legacy" ]]; then
  sed -i '' \
    -e 's/azki\.moye\.MeloX/moye.MeloX/g' \
    -e 's/LAW363CUU8/YG7LA7A4T5/g' \
    "$PROJECT/project.pbxproj"
  if [[ "$INCLUDE_WATCH" == 1 ]]; then
    watch_info="$PROJECT/MeloXWatch-Info.plist"
    ditto --norsrc "$ROOT/MeloXWatch/Info.plist" "$watch_info"
    /usr/libexec/PlistBuddy -c "Set :WKCompanionAppBundleIdentifier $EXPECTED_APP_BUNDLE_ID" "$watch_info"
    sed -i '' \
      -e "s#INFOPLIST_FILE = MeloXWatch/Info.plist;#INFOPLIST_FILE = \"$project_name/MeloXWatch-Info.plist\";#g" \
      "$PROJECT/project.pbxproj"
  fi
fi

echo "========== Build iOS Release / 构建 iOS Release（${BUILD_VARIANT}, Watch=${INCLUDE_WATCH}）=========="

xcodebuild clean build \
  -project "$PROJECT" \
  -scheme "$SCHEME" \
  -configuration Release \
  -destination "generic/platform=iOS" \
  -derivedDataPath "$DERIVED_DATA" \
  REGISTER_APP_GROUPS=NO \
  CODE_SIGN_STYLE=Manual \
  CODE_SIGNING_ALLOWED=NO \
  CODE_SIGNING_REQUIRED=NO \
  CODE_SIGN_IDENTITY="" \
  CODE_SIGN_ENTITLEMENTS="" \
  DEVELOPMENT_TEAM="" \
  PROVISIONING_PROFILE="" \
  PROVISIONING_PROFILE_SPECIFIER=""

APP_PATH="$(find "$DERIVED_DATA/Build/Products/Release-iphoneos" -maxdepth 2 -name "$APP_NAME.app" -type d -print -quit)"

if [[ -z "$APP_PATH" ]]; then
  echo "iOS build artifact not found / 找不到 iOS 构建产物：$APP_NAME.app"
  exit 1
fi

if [[ ! -f "$APP_PATH/ReleaseNotes.json" || ! -f "$APP_PATH/ReleaseNotes.md" ]]; then
  echo "Release-note metadata or Markdown is missing / 构建产物中缺少更新日志元数据或 Markdown"
  exit 1
fi

WIDGET_PATH="$APP_PATH/PlugIns/MeloXLyricsWidget.appex"
WATCH_PATH="$APP_PATH/Watch/MeloX Watch App.app"

assert_bundle_identifier() {
  local bundle_path="$1"
  local expected_bundle_id="$2"
  local product_name="$3"
  local actual_bundle_id

  if [[ ! -f "$bundle_path/Info.plist" ]]; then
    echo "$product_name Info.plist not found / 找不到 Info.plist：$bundle_path"
    exit 1
  fi

  actual_bundle_id="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$bundle_path/Info.plist")"
  if [[ "$actual_bundle_id" != "$expected_bundle_id" ]]; then
    echo "$product_name Bundle ID does not match $BUILD_VARIANT requirements / Bundle ID 不符合构建要求"
    echo "Expected / 期望：$expected_bundle_id"
    echo "Actual / 实际：$actual_bundle_id"
    exit 1
  fi
}

assert_bundle_identifier "$APP_PATH" "$EXPECTED_APP_BUNDLE_ID" "MeloX"
assert_bundle_identifier "$WIDGET_PATH" "$EXPECTED_WIDGET_BUNDLE_ID" "MeloXLyricsWidget"

if [[ "$INCLUDE_WATCH" == 1 ]]; then
  assert_bundle_identifier "$WATCH_PATH" "$EXPECTED_WATCH_BUNDLE_ID" "MeloX Watch App"
  WATCH_COMPANION_BUNDLE_ID="$(
    /usr/libexec/PlistBuddy \
      -c 'Print :WKCompanionAppBundleIdentifier' \
      "$WATCH_PATH/Info.plist"
  )"
  if [[ "$WATCH_COMPANION_BUNDLE_ID" != "$EXPECTED_APP_BUNDLE_ID" ]]; then
    echo "Watch Companion Bundle ID does not match the iOS app / Bundle ID 与 iOS 主应用不匹配"
    echo "Expected / 期望：$EXPECTED_APP_BUNDLE_ID"
    echo "Actual / 实际：$WATCH_COMPANION_BUNDLE_ID"
    exit 1
  fi
elif [[ -e "$APP_PATH/Watch" ]]; then
  echo "Unexpected Watch content in iOS-only build: $APP_PATH/Watch" >&2
  exit 1
fi

ditto --norsrc "$APP_PATH/ReleaseNotes.json" "$RELEASE_NOTES_PATH"
ditto --norsrc "$APP_PATH/ReleaseNotes.md" "$RELEASE_NOTES_MARKDOWN_PATH"

echo "========== Create unsigned IPA / 生成未签名 IPA =========="

mkdir -p "$STAGING/Payload"
ditto --norsrc "$APP_PATH" "$STAGING/Payload/$APP_NAME.app"
ditto -c -k --norsrc --keepParent "$STAGING/Payload" "$IPA_PATH"

if [[ ! -f "$IPA_PATH" ]]; then
  echo "Failed to create unsigned IPA / 生成未签名 IPA 失败"
  exit 1
fi

unzip -tq "$IPA_PATH"
ls -lh "$IPA_PATH"

echo "Generated / 已生成：$IPA_PATH"
