
FROM node:20-alpine AS build
WORKDIR /web
COPY package.json ./
RUN npm install --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /web/dist /usr/share/nginx/html

ENV API_BACKEND_URL=http://backend:5000
ENV PORT=80
ENV NGINX_ENVSUBST_FILTER=^(API_BACKEND_URL|PORT)$

EXPOSE 80
