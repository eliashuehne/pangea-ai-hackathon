FROM node:22-bookworm-slim AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

# Production: typecheck, build dist/ and serve it with nginx, which also
# proxies /api to the API container. Used by compose.prod.yaml.
FROM deps AS build
COPY . .
RUN npm run build

FROM nginx:1.29-alpine AS prod
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
ENV API_TARGET=http://api:8000
EXPOSE 8080

# Development: Vite dev server with the /api proxy from vite.config.ts.
# Last stage, so a plain `docker build` and the root compose.yaml use it.
FROM deps AS dev
COPY . .
EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
