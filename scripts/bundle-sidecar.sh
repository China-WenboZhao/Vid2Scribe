#!/usr/bin/env bash
set -euo pipefail

# Bundle the Python sidecar + ffmpeg into standalone binaries for distribution.
# Output goes to src-tauri/binaries/
#
# Usage:
#   ./scripts/bundle-sidecar.sh              # build for current architecture
#   ./scripts/bundle-sidecar.sh --universal  # build both aarch64 + x86_64

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BINARIES_DIR="$REPO_ROOT/src-tauri/binaries"

detect_triple() {
    local arch
    arch=$(uname -m)
    case "$arch" in
        arm64|aarch64) arch="aarch64" ;;
        x86_64) arch="x86_64" ;;
        *) echo "Unsupported architecture: $arch" >&2; exit 1 ;;
    esac
    echo "${arch}-apple-darwin"
}

bundle_tools() {
    local triple="$1"
    echo "==> Bundling external tools for $triple"

    mkdir -p "$BINARIES_DIR"

    # ffmpeg + ffprobe (static builds, zero external dependencies)
    # ARM64 from osxexperts.net, x86_64 from evermeet.cx
    local ffmpeg_cache="/tmp/ffmpeg-static-cache/${triple}"
    mkdir -p "$ffmpeg_cache"

    if [ ! -f "$ffmpeg_cache/ffmpeg" ]; then
        case "$triple" in
            aarch64-apple-darwin)
                echo "    Downloading static ffmpeg (arm64) from osxexperts.net..."
                curl -sL "https://www.osxexperts.net/ffmpeg81arm.zip" -o "$ffmpeg_cache/ffmpeg.zip"
                ;;
            x86_64-apple-darwin)
                echo "    Downloading static ffmpeg (x86_64) from evermeet.cx..."
                curl -sL "https://evermeet.cx/ffmpeg/get/zip" -o "$ffmpeg_cache/ffmpeg.zip"
                ;;
        esac
        unzip -o "$ffmpeg_cache/ffmpeg.zip" -d "$ffmpeg_cache" > /dev/null
        rm -f "$ffmpeg_cache/ffmpeg.zip" && rm -rf "$ffmpeg_cache/__MACOSX"
    fi
    cp "$ffmpeg_cache/ffmpeg" "$BINARIES_DIR/ffmpeg-${triple}"
    chmod +x "$BINARIES_DIR/ffmpeg-${triple}"
    echo "    Static:  ffmpeg-${triple} ($(du -h "$BINARIES_DIR/ffmpeg-${triple}" | cut -f1))"

    if [ ! -f "$ffmpeg_cache/ffprobe" ]; then
        case "$triple" in
            aarch64-apple-darwin)
                echo "    Downloading static ffprobe (arm64) from osxexperts.net..."
                curl -sL "https://www.osxexperts.net/ffprobe81arm.zip" -o "$ffmpeg_cache/ffprobe.zip"
                ;;
            x86_64-apple-darwin)
                echo "    Downloading static ffprobe (x86_64) from evermeet.cx..."
                curl -sL "https://evermeet.cx/ffmpeg/get/ffprobe/zip" -o "$ffmpeg_cache/ffprobe.zip"
                ;;
        esac
        unzip -o "$ffmpeg_cache/ffprobe.zip" -d "$ffmpeg_cache" > /dev/null
        rm -f "$ffmpeg_cache/ffprobe.zip" && rm -rf "$ffmpeg_cache/__MACOSX"
    fi
    cp "$ffmpeg_cache/ffprobe" "$BINARIES_DIR/ffprobe-${triple}"
    chmod +x "$BINARIES_DIR/ffprobe-${triple}"
    echo "    Static:  ffprobe-${triple} ($(du -h "$BINARIES_DIR/ffprobe-${triple}" | cut -f1))"

    # whisper-cli (speech-to-text, statically linked with Metal)
    local whisper_static="/tmp/whisper.cpp/build/bin/whisper-cli"
    if [ ! -f "$whisper_static" ]; then
        echo "==> Building whisper-cli from source (static, Metal)..."
        local whisper_src="/tmp/whisper.cpp"
        if [ ! -d "$whisper_src" ]; then
            git clone --depth 1 https://github.com/ggml-org/whisper.cpp.git "$whisper_src"
        fi
        cmake -B "$whisper_src/build" -S "$whisper_src" \
            -DCMAKE_BUILD_TYPE=Release -DGGML_METAL=ON -DBUILD_SHARED_LIBS=OFF \
            > /dev/null 2>&1
        cmake --build "$whisper_src/build" --config Release \
            -j$(sysctl -n hw.ncpu) --target whisper-cli > /dev/null 2>&1
    fi
    if [ -f "$whisper_static" ]; then
        cp "$whisper_static" "$BINARIES_DIR/whisper-cli-${triple}"
        chmod +x "$BINARIES_DIR/whisper-cli-${triple}"
        echo "    Built:  whisper-cli-${triple} (static, $(du -h "$whisper_static" | cut -f1))"
    else
        echo "WARNING: Failed to build whisper-cli. Local transcription won't work." >&2
    fi

    # quickjs (JS runtime for yt-dlp YouTube n-parameter challenge, ~700KB)
    local qjs_path
    qjs_path=$(which qjs 2>/dev/null || true)
    if [ -z "$qjs_path" ]; then
        echo "WARNING: qjs (quickjs) not found. YouTube downloads may fail." >&2
        echo "         Install with: brew install quickjs" >&2
    else
        cp "$qjs_path" "$BINARIES_DIR/qjs-${triple}"
        chmod +x "$BINARIES_DIR/qjs-${triple}"
        echo "    Copied: $qjs_path -> $BINARIES_DIR/qjs-${triple}"
    fi
}

build_sidecar() {
    local triple="$1"
    echo "==> Building sidecar for $triple"

    local dist_dir="$REPO_ROOT/dist-sidecar"
    rm -rf "$dist_dir"

    # Activate venv if available
    if [ -f "$REPO_ROOT/.venv/bin/activate" ]; then
        source "$REPO_ROOT/.venv/bin/activate"
    fi

    # Ensure PyInstaller is installed
    pip install pyinstaller --quiet 2>/dev/null || pip install pyinstaller

    pyinstaller \
        --onefile \
        --name "sidecar-${triple}" \
        --distpath "$dist_dir" \
        --workpath "$REPO_ROOT/build-sidecar" \
        --specpath "$REPO_ROOT/build-sidecar" \
        --noconfirm \
        --clean \
        --add-data "$REPO_ROOT/engine:engine" \
        --hidden-import=onnxruntime \
        --hidden-import=PIL \
        --hidden-import=numpy \
        --hidden-import=yt_dlp \
        --hidden-import=curl_cffi \
        --hidden-import=ocrmac \
        --hidden-import=anthropic \
        --hidden-import=openai \
        --exclude-module=mlx \
        --exclude-module=mlx_whisper \
        --exclude-module=tiktoken \
        --exclude-module=numba \
        --exclude-module=scipy \
        --exclude-module=llvmlite \
        --collect-submodules=onnxruntime \
        --collect-submodules=curl_cffi \
        "$REPO_ROOT/sidecar.py"

    mkdir -p "$BINARIES_DIR"
    cp "$dist_dir/sidecar-${triple}" "$BINARIES_DIR/sidecar-${triple}"
    chmod +x "$BINARIES_DIR/sidecar-${triple}"

    # Cleanup build artifacts
    rm -rf "$dist_dir" "$REPO_ROOT/build-sidecar"

    echo "==> Built: $BINARIES_DIR/sidecar-${triple}"
    ls -lh "$BINARIES_DIR/sidecar-${triple}"
}

main() {
    if [ "${1:-}" = "--universal" ]; then
        echo "Building universal bundle (aarch64 + x86_64)..."
        build_sidecar "aarch64-apple-darwin"
        build_sidecar "x86_64-apple-darwin"
        bundle_tools "aarch64-apple-darwin"
        bundle_tools "x86_64-apple-darwin"
    else
        local triple
        triple=$(detect_triple)
        build_sidecar "$triple"
        bundle_tools "$triple"
    fi

    echo ""
    echo "Done. All binaries in $BINARIES_DIR/:"
    ls -lh "$BINARIES_DIR/"
    echo ""
    echo "Run 'npx tauri build' to create the DMG."
}

main "$@"
