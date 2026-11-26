#!/usr/bin/env bash
set -euo pipefail

# Build CardputerZero arm64 .deb package for Amadeus Zero (cp0-amadeus).
# Runs non-root per CardputerZero AppStore policy.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="0.2.0"
REV="1"
ARCH="arm64"
PKG_NAME="cp0-amadeus"
STAGE="${ROOT_DIR}/dist/${PKG_NAME}_${VERSION}-${REV}_${ARCH}"

rm -rf "${STAGE}"
mkdir -p \
  "${STAGE}/DEBIAN" \
  "${STAGE}/usr/bin" \
  "${STAGE}/usr/share/${PKG_NAME}" \
  "${STAGE}/usr/share/APPLaunch/applications" \
  "${STAGE}/usr/share/APPLaunch/share/images" \
  "${STAGE}/usr/share/doc/${PKG_NAME}"

cp -r "${ROOT_DIR}/cp0_amadeus" "${STAGE}/usr/share/${PKG_NAME}/"
cp -r "${ROOT_DIR}/assets" "${STAGE}/usr/share/${PKG_NAME}/"
cp -r "${ROOT_DIR}/docs" "${STAGE}/usr/share/${PKG_NAME}/"
find "${STAGE}/usr/share/${PKG_NAME}" -name "__pycache__" -prune -exec rm -rf {} +

cp "${ROOT_DIR}/assets/icon_100.png" "${STAGE}/usr/share/APPLaunch/share/images/${PKG_NAME}_100.png"
cp "${ROOT_DIR}/LICENSE" "${STAGE}/usr/share/doc/${PKG_NAME}/LICENSE"
cp "${ROOT_DIR}/README.md" "${STAGE}/usr/share/doc/${PKG_NAME}/README.md"
cp "${ROOT_DIR}/README_EN.md" "${STAGE}/usr/share/doc/${PKG_NAME}/README_EN.md"
cp "${ROOT_DIR}/docs/"*.md "${STAGE}/usr/share/doc/${PKG_NAME}/"

cat > "${STAGE}/usr/bin/${PKG_NAME}" << 'EOF'
#!/usr/bin/env bash
export PYTHONPATH="/usr/share/cp0-amadeus:${PYTHONPATH:-}"
exec python3 -m cp0_amadeus.cli "$@"
EOF
chmod 0755 "${STAGE}/usr/bin/${PKG_NAME}"

cat > "${STAGE}/usr/share/APPLaunch/applications/${PKG_NAME}.desktop" << 'EOF'
[Desktop Entry]
Type=Application
Name=Amadeus Zero
Comment=Steins;Gate 0 Amadeus AI Companion for CardputerZero
Exec=/usr/bin/cp0-amadeus ui
Icon=share/images/cp0-amadeus_100.png
Categories=AI;AudioVideo;
Terminal=false
EOF

cat > "${STAGE}/DEBIAN/control" << EOF
Package: ${PKG_NAME}
Version: ${VERSION}-${REV}
Section: utils
Priority: optional
Architecture: ${ARCH}
Depends: python3 (>= 3.10), python3-pygame, python3-numpy, python3-psutil, alsa-utils
Maintainer: Haoran Liu
Description: Amadeus Zero handheld AI companion with 4-bucket memory, DeepSeek SSE, and Fish/Qwen TTS
EOF

find "${STAGE}" -type d -exec chmod 0755 {} +
find "${STAGE}/usr/share" -type f -exec chmod 0644 {} +
chmod 0755 "${STAGE}/usr/bin/${PKG_NAME}"

mkdir -p "${ROOT_DIR}/dist"
dpkg-deb --root-owner-group --build "${STAGE}" "${ROOT_DIR}/dist/${PKG_NAME}_${VERSION}-${REV}_${ARCH}.deb"
echo "Built: ${ROOT_DIR}/dist/${PKG_NAME}_${VERSION}-${REV}_${ARCH}.deb"
