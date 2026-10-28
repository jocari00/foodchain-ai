# FoodChain AI web app (Next.js standalone) as an AWS Lambda container image.
# Build from web/:   docker build -t foodchain-web .
# Run locally:       docker run --rm -p 8080:8080 -e API_URL=http://host.docker.internal:8000 foodchain-web
FROM public.ecr.aws/docker/library/node:22-slim AS builder
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM public.ecr.aws/docker/library/node:22-slim
# AWS Lambda Web Adapter: Lambda invocations → HTTP requests to the Next.js server (no-op outside Lambda).
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:1.1.0 /lambda-adapter /opt/extensions/lambda-adapter
ENV NODE_ENV=production PORT=8080 HOSTNAME=0.0.0.0 AWS_LWA_ENABLE_COMPRESSION=true
WORKDIR /app
COPY --from=builder /app/public ./public
COPY --from=builder /app/.next/standalone ./
COPY --from=builder /app/.next/static ./.next/static
# Lambda's filesystem is read-only except /tmp: point Next's cache there.
RUN rm -rf ./.next/cache && ln -s /tmp/next-cache ./.next/cache
EXPOSE 8080
CMD ["node", "server.js"]
