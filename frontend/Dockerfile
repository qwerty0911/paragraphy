# 1. Base stage with Node.js
FROM node:22-alpine AS base
WORKDIR /app

# Install dependencies (cached)
COPY package.json package-lock.json ./
RUN npm ci

# 2. Development stage (Vite dev server with HMR)
FROM base AS development
COPY . .
EXPOSE 5173
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]

# 3. Builder stage for production
FROM base AS builder
COPY . .
# 사이드바에 표시할 배포 정보 (CD가 build arg로 넣는다. 없으면 "dev"로 표시)
ARG APP_VERSION=""
ARG GIT_COMMIT=""
ARG BUILD_TIME=""
ENV VITE_APP_VERSION=$APP_VERSION VITE_GIT_COMMIT=$GIT_COMMIT VITE_BUILD_TIME=$BUILD_TIME
RUN npm run build

# 4. Production stage (Nginx static serving)
FROM nginx:alpine AS production
COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
