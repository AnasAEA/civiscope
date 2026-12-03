FROM golang:1.23-alpine AS build
WORKDIR /src
COPY go.mod main.go ./
RUN CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags="-s -w" -o /out/edge-router main.go

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /out/edge-router /edge-router
USER nonroot:nonroot
EXPOSE 8080
ENTRYPOINT ["/edge-router"]
