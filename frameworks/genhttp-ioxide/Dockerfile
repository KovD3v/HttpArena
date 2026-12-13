FROM mcr.microsoft.com/dotnet/sdk:11.0 AS build

# GenHTTP built from source: the branch of Kaliumhexacyanoferrat/GenHTTP#953
# (update-ioxide-0.20.396) rather than the 11.3.0 release. Pinned to one commit,
# because a build on cached layers would otherwise keep whichever it cloned first.
ARG GENHTTP_COMMIT=7ca19494894be40ddd11399599c9aca62c637279
RUN git init -q /genhttp \
 && git -C /genhttp fetch -q --depth 1 https://github.com/Kaliumhexacyanoferrat/GenHTTP.git "$GENHTTP_COMMIT" \
 && git -C /genhttp checkout -q FETCH_HEAD

# TEMPORARY, for one uneven-cost + uneven-con run, then reverted: ioxide's engine
# package rebuilt from MDA2AV/ioxide#795 (a pass that outlives ServerConfig.PassSliceMs,
# 5 ms, sends what it queued). #795 sits on 0.37.764 with no other library change, so
# it is packed as 0.37.764 and restored into the package cache first: every reference
# to ioxide 0.37.764, GenHTTP's and that of ioxide's own packages (http2, pg, timer...),
# then resolves to it. Packed from / so that ioxide's global.json pins no SDK.
ARG IOXIDE_COMMIT=c5c95bf2eb76b82cbe343629a5169d780029ffee
RUN git init -q /ioxide \
 && git -C /ioxide fetch -q --depth 1 https://github.com/MDA2AV/ioxide.git "$IOXIDE_COMMIT" \
 && git -C /ioxide checkout -q FETCH_HEAD \
 && cd / \
 && dotnet pack /ioxide/src/ioxide/ioxide.csproj -c Release -o /ioxide-feed \
 && mkdir /ioxide-seed \
 && printf '%s\n' '<Project Sdk="Microsoft.NET.Sdk">' \
      '<PropertyGroup><TargetFramework>net11.0</TargetFramework></PropertyGroup>' \
      '<ItemGroup><PackageReference Include="ioxide" Version="0.37.764" /></ItemGroup>' \
      '</Project>' > /ioxide-seed/seed.csproj \
 && dotnet restore /ioxide-seed/seed.csproj --source /ioxide-feed

WORKDIR /src/app

COPY genhttp.csproj ./
RUN dotnet restore

COPY . .
# The grep fails the build if the ioxide published is not #795's head (_passTickDueMs is new there).
RUN dotnet publish genhttp.csproj -c Release --no-self-contained -o /app \
 && grep -q _passTickDueMs /app/ioxide.dll

FROM mcr.microsoft.com/dotnet/runtime:11.0
WORKDIR /app
COPY --from=build /app .

# 8080 h1, 8081 h1+TLS, 8082 h2c, 8443 h2 over TCP and h3 over QUIC (UDP)
EXPOSE 8080 8081 8082 8443 8443/udp
ENTRYPOINT ["dotnet", "genhttp.dll"]
