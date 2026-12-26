FROM ubuntu:24.04 AS build
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates clang-18 curl git lld-18 patch \
    && rm -rf /var/lib/apt/lists/* \
    && ln -s /usr/bin/clang-18 /usr/local/bin/clang \
    && ln -s /usr/bin/ld.lld-18 /usr/local/bin/ld.lld
ARG BLOOD=0.0.22
RUN case "$(uname -m)" in \
        x86_64) arch=x86_64; sum=f2189452575967f00d754e8a9c67dc6a915f9d8e8110b65514dcf52547e20b7b ;; \
        aarch64) arch=arm64; sum=2a40114ff137097ea3910351f8859762712af567d5d4387ccf92ed15071da468 ;; \
        *) echo "no Blood release for $(uname -m)" >&2; exit 1 ;; \
    esac \
    && curl -fsSL -o /tmp/blood.tar.gz "https://github.com/anomalyco/blood/releases/download/v$BLOOD/blood-$BLOOD-linux-$arch.tar.gz" \
    && echo "$sum  /tmp/blood.tar.gz" | sha256sum -c - \
    && mkdir -p /opt/blood/bin && tar xzf /tmp/blood.tar.gz -C /opt/blood/bin
ENV PATH=/opt/blood/bin:$PATH
WORKDIR /src
COPY vendor.sh workspace.blood ./
COPY patches patches
RUN sh vendor.sh
COPY app app
RUN blood build arena.main -o /arena --lto full --opt 3

FROM ubuntu:24.04
COPY --from=build /arena /arena
EXPOSE 8080 8081
ENTRYPOINT ["/arena"]
