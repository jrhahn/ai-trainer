# syntax=docker/dockerfile:1.7

# Every image by tag and digest (ai-trainer-ops#360): a tag can be moved under
# the same name, a digest cannot. Dependabot's docker entry moves both.
FROM node:22-alpine@sha256:2dcba0c1231f6aeb65339ab6c76a46f4c1e5f697de5a48243abdcbf50edbc498 AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .

ARG VITE_BACKEND_URL=http://localhost:8000
ENV VITE_BACKEND_URL=$VITE_BACKEND_URL

ARG VITE_AUTHELIA_URL=
ENV VITE_AUTHELIA_URL=$VITE_AUTHELIA_URL

RUN npm run build

# The stable branch. 1.29 stopped receiving updates when 1.30 became stable,
# and the first trivy run found every one of its 126 findings fixed upstream
# (ai-trainer-ops#32).
FROM nginx:1.30-alpine@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]