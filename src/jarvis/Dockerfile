FROM node:24-bookworm-slim
# Versione upstream esplicita: aggiornare solo dopo revisione del diff e dei test.
ARG JARVIS_REV=9ae5ec846b6b20a17b2d264e699d6234c4284b23
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates bash \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/jarvis
RUN chown node:node /opt/jarvis
USER node
RUN git init . \
    && git remote add origin https://github.com/adewaskar/jarvis.git \
    && git fetch --depth=1 origin "$JARVIS_REV" \
    && git checkout --detach FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = "$JARVIS_REV" \
    && rm -rf .git \
    && npm ci \
    && mkdir -p public/mediapipe \
    && cp -R node_modules/@mediapipe/tasks-vision/wasm/. public/mediapipe/ \
    && VITE_BACKEND=bridge VITE_BRIDGE_URL=ws://localhost:8787 npm run build
COPY --chmod=755 start.sh /usr/local/bin/jarvis-start
EXPOSE 4173 8787
CMD ["/usr/local/bin/jarvis-start"]
