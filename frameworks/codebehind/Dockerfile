FROM mcr.microsoft.com/dotnet/sdk:11.0 AS build
WORKDIR /source
COPY httparena-codebehind.csproj ./
RUN dotnet restore --use-current-runtime
COPY . .
RUN dotnet publish -c Release --use-current-runtime --self-contained -o /app

FROM mcr.microsoft.com/dotnet/runtime-deps:11.0
WORKDIR /app
COPY --from=build /app .
EXPOSE 8080 8081
ENTRYPOINT ["./server"]