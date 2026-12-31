FROM node:10 AS build
WORKDIR /app
COPY client/package*.json ./
RUN npm ci
COPY client/ ./
ENV VUE_APP_BASE_PATH=/coco-annotator/
RUN npm run build

FROM nginx:1.27-alpine AS production
COPY client/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist/ /usr/share/nginx/html/coco-annotator/
EXPOSE 80
