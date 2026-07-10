# Base image note: the runtime stage uses the Home Assistant **Debian** base
# (glibc), not the Alpine `base-python`. Playwright ships no musllinux wheels,
# so Alpine can't `pip install playwright`; Debian's glibc manylinux wheels +
# the distro `chromium` package render fine (verified: 1200x1600 JPEG, CJK +
# emoji). Pinned to a concrete recent tag (queried via GHCR tags/list API on
# 2026-07-10; trixie == Debian 13):
#   ghcr.io/home-assistant/{amd64,aarch64}-base-debian:trixie-2026.02.0
# The HA supervisor injects BUILD_ARCH (amd64 | aarch64) at build time, which
# matches the base-image name prefix, so a local supervisor build picks the
# right architecture automatically. Manual builds off-supervisor: pass
# --build-arg BUILD_ARCH=<amd64|aarch64>, or override the whole image with
# --build-arg BUILD_FROM=<image>.

# Global build args (declared before the first FROM so they are in scope for
# the stage-2 FROM below).
ARG BUILD_ARCH=amd64
ARG BUILD_FROM=ghcr.io/home-assistant/${BUILD_ARCH}-base-debian:trixie-2026.02.0

# ---- Stage 1: build the frontend (Vite/React) ----
FROM node:22-alpine AS frontend-build
WORKDIR /frontend
COPY frontend/package.json frontend/pnpm-lock.yaml* ./
# pnpm 11 (activated by corepack) enforces two default gates that break a
# non-interactive container build against a committed, upstream-verified
# lockfile, both configured via pnpm-workspace.yaml (pnpm 10+ reads settings
# here, not .npmrc):
#   - minimumReleaseAge: rejects freshly-published lockfile entries -> set 0.
#   - ignored build scripts: pnpm won't run dependency postinstall scripts
#     (here only esbuild's, needed by Vite) without approval and exits non-zero
#     -> dangerouslyAllowAllBuilds allows them (dep set is tiny and trusted;
#     the targeted onlyBuiltDependencies list is not honored by pnpm 11.10).
# verifyDepsBeforeRun:false stops pnpm 11 from re-checking/reinstalling deps
# before `pnpm build` (line below) — that auto-reinstall otherwise tries to
# purge node_modules and aborts with no TTY in the build container.
RUN corepack enable \
    && printf 'minimumReleaseAge: 0\ndangerouslyAllowAllBuilds: true\nverifyDepsBeforeRun: false\n' > pnpm-workspace.yaml \
    && (pnpm install --frozen-lockfile || pnpm install)
COPY frontend/ ./
RUN pnpm build

# ---- Stage 2: runtime image (Debian/glibc) ----
FROM ${BUILD_FROM}

# Python (base-debian ships no interpreter) + Chromium (headless render target
# for widgets) + fonts (CJK/emoji coverage for weather/crypto/countdown widget
# HTML) + BlueZ/D-Bus client tools (BLE wake pulse over host D-Bus). Debian's
# glibc lets pip install Playwright's manylinux wheels (Alpine/musl can't).
# Clear apt lists afterwards to keep the image small.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        python3 \
        python3-pip \
        chromium \
        fonts-noto-core \
        fonts-noto-cjk \
        fonts-noto-color-emoji \
        dbus \
        bluez \
    && rm -rf /var/lib/apt/lists/*

ENV CHROMIUM_PATH=/usr/bin/chromium \
    STATIC_DIR=/opt/bloomin8/static \
    INGRESS_GUARD=1 \
    DATA_DIR=/data

WORKDIR /opt/bloomin8/backend
COPY backend/ /opt/bloomin8/backend/
RUN pip3 install --break-system-packages --no-cache-dir /opt/bloomin8/backend

COPY --from=frontend-build /frontend/dist /opt/bloomin8/static

# s6-overlay service scripts (services.d/bloomin8/run + finish)
COPY rootfs /

LABEL \
    org.opencontainers.image.title="Bloomin8 Canvas" \
    org.opencontainers.image.description="Control a Bloomin8 e-ink Canvas over the LAN: push images, galleries/playlists, widgets, and cron scheduling." \
    org.opencontainers.image.source="https://github.com/dopiz/bloomin8-ha" \
    org.opencontainers.image.licenses="Apache License 2.0"
