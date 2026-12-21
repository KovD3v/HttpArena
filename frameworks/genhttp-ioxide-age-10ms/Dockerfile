FROM mcr.microsoft.com/dotnet/sdk:11.0 AS build

# ioxide from MDA2AV/ioxide#797 (accept balancing) with #798 (a keep-alive limit) applied on top,
# neither in a release yet: ioxide-798.patch is #798's core (src/ioxide), merged onto #797's head
# by hand (#797 moved the accept's setup into StartConnection, where #798's accept stamp now goes);
# its HTTP/2 part doesn't build on #799's pipes and churn is HTTP/1, so it is left out. The
# packages are packed here under a version of their own, so that nothing resolves to nuget.org's
# 0.37.764. Only the ones this entry and GenHTTP use; GenHTTP targets net10.0 too.
COPY ioxide-798.patch /tmp/
ARG IOXIDE_COMMIT=367a8c29b7c8bed582ecbaa1d0e3fdaaa16561f7
ARG IOXIDE_VERSION=0.37.765-age.367a8c29
RUN git init -q /ioxide \
 && git -C /ioxide fetch -q --depth 1 https://github.com/MDA2AV/ioxide.git "$IOXIDE_COMMIT" \
 && git -C /ioxide checkout -q FETCH_HEAD \
 && git -C /ioxide apply /tmp/ioxide-798.patch \
 && rm -f /ioxide/global.json \
 && for p in ioxide/ioxide protocols/ioxide.http2/ioxide.http2 protocols/ioxide.ngtcp2/ioxide.ngtcp2 \
             protocols/ioxide.nghttp3/ioxide.nghttp3 clients/ioxide.file/ioxide.file \
             clients/ioxide.pg/ioxide.pg clients/ioxide.timer/ioxide.timer; do \
      dotnet pack "/ioxide/src/$p.csproj" -c Release -p:Version="$IOXIDE_VERSION" -o /feed || exit 1; \
    done \
 && dotnet nuget add source /feed --name ioxide-797-798

# GenHTTP built from source at the commit genhttp-ioxide uses, set to that ioxide. The patch covers
# what ioxide#799 removed (Rebalance -> AcceptBalance, RingHost -> the connection's Reactor) and wires
# #798's age limit in: TcpTransportOptions.MaxConnectionAgeMs passes it to ioxide, and the HTTP/1
# driver counts each request (TcpConnection.CountRequest) and answers the last with Connection: close.
ARG GENHTTP_COMMIT=7ca19494894be40ddd11399599c9aca62c637279
COPY genhttp-798.patch /tmp/
RUN git init -q /genhttp \
 && git -C /genhttp fetch -q --depth 1 https://github.com/Kaliumhexacyanoferrat/GenHTTP.git "$GENHTTP_COMMIT" \
 && git -C /genhttp checkout -q FETCH_HEAD \
 && git -C /genhttp apply /tmp/genhttp-798.patch \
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

# Accept balancing on, as in genhttp-ioxide-accept-on, and a request on a connection 10 ms old or older
# is its last. The one line genhttp-ioxide-age-5ms and genhttp-ioxide-age-10ms differ in.
ENV ACCEPT_BALANCE=1
ENV MAX_CONNECTION_AGE_MS=10

# 8080 h1, 8081 h1+TLS, 8082 h2c, 8443 h2 over TCP and h3 over QUIC (UDP)
EXPOSE 8080 8081 8082 8443 8443/udp
ENTRYPOINT ["dotnet", "genhttp.dll"]
