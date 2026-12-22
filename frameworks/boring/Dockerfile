FROM mcr.microsoft.com/dotnet/sdk:11.0 AS build

# GenHTTP built from source: the branch of genhttp/genhttp#1005 (boring-engine), which adds the Boring
# engine, rather than the 11.4.0 release. Pinned to one commit, because a build on cached layers would
# otherwise keep whichever it cloned first.
ARG GENHTTP_COMMIT=2cdec59693eacf04572c6e61c5da40c48121adee
RUN git init -q /genhttp \
 && git -C /genhttp fetch -q --depth 1 https://github.com/genhttp/genhttp.git "$GENHTTP_COMMIT" \
 && git -C /genhttp checkout -q FETCH_HEAD

# That commit still references YamlDotNet 18.1.1, which GHSA-r5w3-c3gf-w53h turns into a restore error
# (NU1903, and GenHTTP treats warnings as errors). 18.1.2 is the patched version, and what 11.4.0 uses.
RUN sed -i 's/"YamlDotNet" Version="18.1.1"/"YamlDotNet" Version="18.1.2"/' \
        /genhttp/Modules/Conversion/GenHTTP.Modules.Conversion.csproj

WORKDIR /src/app

COPY genhttp.csproj ./
RUN dotnet restore

COPY . .
RUN dotnet publish genhttp.csproj -c Release --no-self-contained -o /app

FROM mcr.microsoft.com/dotnet/runtime:11.0
WORKDIR /app
COPY --from=build /app .

EXPOSE 8080 8081 8443
ENTRYPOINT ["dotnet", "genhttp.dll"]
