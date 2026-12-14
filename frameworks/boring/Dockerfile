# Pinned rather than floating: SDK and runtime version their tags differently, 11.0.1xx vs 11.0.0.
ARG DOTNET_SDK_TAG=11.0.100
ARG DOTNET_RUNTIME_TAG=11.0.0

# Boring is not on NuGet: its source at a pinned commit, with the BoringSSL it links. To build a tree that is not
# pushed, replace the boring-src stage with a directory holding the same paths: --build-context boring-src=<dir>
FROM mcr.microsoft.com/dotnet/sdk:${DOTNET_SDK_TAG} AS boring-fetch
ARG BORING_COMMIT=7b058022962c5d95a685e70ae5636bd2a01c912a
WORKDIR /boring
RUN git init -q \
 && git remote add origin https://github.com/MDA2AV/Boring.git \
 && git fetch -q --depth 1 origin "${BORING_COMMIT}" \
 && git checkout -q FETCH_HEAD -- Directory.Build.props src/Boring src/Boring.Http \
 && rm -rf .git

FROM scratch AS boring-src
COPY --from=boring-fetch /boring /

FROM mcr.microsoft.com/dotnet/sdk:${DOTNET_SDK_TAG} AS build
COPY --from=boring-src / /boring
WORKDIR /source
COPY boring-arena.csproj ./
RUN dotnet restore
COPY . .
RUN dotnet publish -c Release --no-self-contained -o /app/out

# epoll through direct libc calls: no io_uring, and no seccomp opening needed.
ARG DOTNET_RUNTIME_TAG
FROM mcr.microsoft.com/dotnet/runtime:${DOTNET_RUNTIME_TAG}
WORKDIR /app
COPY --from=build /app/out ./
EXPOSE 8080 8081
ENTRYPOINT ["dotnet", "boring-arena.dll"]
