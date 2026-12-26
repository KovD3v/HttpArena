# blood-http-tuned: see README.md.
FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09 AS build

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates clang-18 curl git lld-18 \
    && rm -rf /var/lib/apt/lists/* \
    && ln -s clang-18 /usr/bin/clang && ln -s ld.lld-18 /usr/bin/ld.lld

# The compiler, and with it the standard library.
ARG BLOOD_VERSION=0.0.22
ARG BLOOD_SHA256=f2189452575967f00d754e8a9c67dc6a915f9d8e8110b65514dcf52547e20b7b
RUN curl -fsSL -o /tmp/blood.tar.gz \
        "https://github.com/anomalyco/blood/releases/download/v${BLOOD_VERSION}/blood-${BLOOD_VERSION}-linux-x86_64.tar.gz" \
    && echo "${BLOOD_SHA256}  /tmp/blood.tar.gz" | sha256sum -c - \
    && mkdir /opt/blood && tar -xzf /tmp/blood.tar.gz -C /opt/blood \
    && rm /tmp/blood.tar.gz

# package.blood names the library's commit, and package.lock the contents of every dependency.
WORKDIR /src
COPY package.blood package.lock ./
COPY src ./src
RUN PATH="$(dirname "$(find /opt/blood -type f -name blood | head -1)"):$PATH" \
    && blood pkg fetch \
    && blood build arena.tuned.main -o /server --lto full --opt 3

FROM ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09
COPY --from=build /server /server
EXPOSE 8080 8081
ENTRYPOINT ["/server"]
