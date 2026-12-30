# syntax=docker/dockerfile:1.7
FROM node:24-bookworm-slim AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
RUN VITE_API_BASE=http://localhost:8080 npm run build
RUN set -eu; for pkg in react react-dom scheduler chessground chessops @badrap/result \
        @fontsource-variable/anybody @fontsource-variable/atkinson-hyperlegible-next \
        vite-plugin-pwa workbox-core workbox-window; do \
        printf '\n%s\n' "$pkg"; cat node_modules/"$pkg"/LICENSE*; \
    done > dist/third-party.txt

FROM nginx:stable-alpine
COPY nginx.conf /etc/nginx/nginx.conf
COPY --from=build /web/dist /web
COPY --from=notices /LICENSE /web/LICENSE.txt
COPY --from=build /web/node_modules/chessground /opt/source/chessground
COPY --from=build /web/node_modules/chessops /opt/source/chessops
USER nginx
EXPOSE 8080
ENTRYPOINT ["nginx", "-g", "daemon off;"]
