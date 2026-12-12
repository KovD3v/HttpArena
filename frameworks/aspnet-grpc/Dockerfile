FROM mcr.microsoft.com/dotnet/sdk:11.0 AS build
WORKDIR /app
COPY . .
# Grpc.Tools' linux_arm64 protoc segfaults (exit 139) when MSBuild launches it, though the same
# command runs fine by hand; on arm64 the distribution's protoc does the codegen instead.
RUN if [ "$(uname -m)" = aarch64 ]; then \
        apt-get update && apt-get install -y --no-install-recommends protobuf-compiler \
        && rm -rf /var/lib/apt/lists/* && export PROTOBUF_PROTOC=/usr/bin/protoc; \
    fi \
    && dotnet publish -c Release -o out

FROM mcr.microsoft.com/dotnet/aspnet:11.0
WORKDIR /app
COPY --from=build /app/out .
EXPOSE 8080 8443
ENTRYPOINT ["dotnet", "aspnet-grpc.dll"]
