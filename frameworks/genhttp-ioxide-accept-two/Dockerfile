FROM mcr.microsoft.com/dotnet/sdk:11.0 AS build

# YamlDotNet 18.1.0, which GenHTTP uses at the commit below, has an advisory (GHSA-r5w3-c3gf-w53h, fixed
# in 18.1.2), which fails its build: NU1903, with warnings as errors. For this bench it stays a warning.
ENV WarningsNotAsErrors=NU1903

# ioxide from MDA2AV/ioxide#797 (accept balancing) with another rule in place of its own, neither in a
# release yet: ioxide-accept-two.patch takes that commit's src to it. The reactor that accepts a socket
# looks at one other, each in turn, and hands it over if that one is at least 2 ms less behind, was handed
# few of late and was not handed more quiet connections than the others have. The packages are packed under a
# version of their own so that nothing resolves to nuget.org's 0.37.764.
# Only the ones this entry and GenHTTP use; GenHTTP targets net10.0 too. The native libraries
# (BoringSSL, ngtcp2, nghttp3) are checked into ioxide's repo, so they pack too.
COPY ioxide-accept-two.patch /tmp/
ARG IOXIDE_COMMIT=367a8c29b7c8bed582ecbaa1d0e3fdaaa16561f7
ARG IOXIDE_VERSION=0.37.765-accepttwo.367a8c29
RUN git init -q /ioxide \
 && git -C /ioxide fetch -q --depth 1 https://github.com/MDA2AV/ioxide.git "$IOXIDE_COMMIT" \
 && git -C /ioxide checkout -q FETCH_HEAD \
 && git -C /ioxide apply /tmp/ioxide-accept-two.patch \
 && rm -f /ioxide/global.json \
 && for p in ioxide/ioxide protocols/ioxide.http2/ioxide.http2 protocols/ioxide.ngtcp2/ioxide.ngtcp2 \
             protocols/ioxide.nghttp3/ioxide.nghttp3 clients/ioxide.file/ioxide.file \
             clients/ioxide.pg/ioxide.pg clients/ioxide.timer/ioxide.timer; do \
      dotnet pack "/ioxide/src/$p.csproj" -c Release -p:Version="$IOXIDE_VERSION" -o /feed || exit 1; \
    done \
 && dotnet nuget add source /feed --name ioxide-797-two

# GenHTTP built from source at the commit genhttp-ioxide uses, set to that ioxide. ioxide#799
# removed TcpOptions.Rebalance, which its engine passed on, and TcpConnection.RingHost, as a connection
# now stays on its reactor: the patch passes AcceptBalance instead, and the connection's Reactor.
ARG GENHTTP_COMMIT=7ca19494894be40ddd11399599c9aca62c637279
COPY genhttp-accept-balance.patch /tmp/
RUN git init -q /genhttp \
 && git -C /genhttp fetch -q --depth 1 https://github.com/Kaliumhexacyanoferrat/GenHTTP.git "$GENHTTP_COMMIT" \
 && git -C /genhttp checkout -q FETCH_HEAD \
 && git -C /genhttp apply /tmp/genhttp-accept-balance.patch \
 && grep -rl --include=*.csproj 'Version="0.37.764"' /genhttp \
      | xargs sed -i "s/Version=\"0.37.764\"/Version=\"$IOXIDE_VERSION\"/"

WORKDIR /src/app

COPY genhttp.csproj ./
RUN sed -i "s/Version=\"0.37.764\"/Version=\"$IOXIDE_VERSION\"/" genhttp.csproj \
 && dotnet restore

COPY . .
RUN sed -i "s/Version=\"0.37.764\"/Version=\"$IOXIDE_VERSION\"/" genhttp.csproj \
 && dotnet publish genhttp.csproj -c Release --no-self-contained -o /app

FROM mcr.microsoft.com/dotnet/runtime:11.0
WORKDIR /app
COPY --from=build /app .

# 1 turns accept balancing on, 0 leaves it off, as in genhttp-ioxide-accept-on and -off.
ENV ACCEPT_BALANCE=1

# 8080 h1, 8081 h1+TLS, 8082 h2c, 8443 h2 over TCP and h3 over QUIC (UDP)
EXPOSE 8080 8081 8082 8443 8443/udp
ENTRYPOINT ["dotnet", "genhttp.dll"]
