# Bench only (see README.md). ioxide comes from packages/, built from MDA2AV/ioxide#797, not from NuGet.
ARG DOTNET_SDK_TAG=11.0.100
ARG DOTNET_RUNTIME_TAG=11.0.0
FROM mcr.microsoft.com/dotnet/sdk:${DOTNET_SDK_TAG} AS build
WORKDIR /source
COPY nuget.config ioxide-balance.csproj ./
COPY packages ./packages
RUN dotnet restore
COPY . .
RUN dotnet publish -c Release --no-self-contained -o /app/out

# ioxide drives io_uring through direct libc syscalls; engine="io_uring" makes validate.sh run it unconfined.
ARG DOTNET_RUNTIME_TAG
FROM mcr.microsoft.com/dotnet/runtime:${DOTNET_RUNTIME_TAG}
WORKDIR /app
COPY --from=build /app/out ./
ENV ACCEPT_BALANCE_READING=BusyTime
EXPOSE 8080
ENTRYPOINT ["dotnet", "ioxide-balance.dll"]
