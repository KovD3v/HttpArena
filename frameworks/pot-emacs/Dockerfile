# Debian 13 (trixie), pinned by digest, and its Emacs 30.1 without X, pinned to the
# exact package version. sasa's socket-activate opens the listening socket for run.sh.
FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0

RUN apt-get -qq update \
 && apt-get -qy install --no-install-recommends \
      emacs-nox=1:30.1+1-6+deb13u2 \
      emacs-bin-common=1:30.1+1-6+deb13u2 \
      emacs-common=1:30.1+1-6+deb13u2 \
      sasa=0.3-1 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /pot
COPY pot.el run.sh ./
RUN emacs --batch -Q -f batch-byte-compile pot.el

# One listening socket on fd 3, and one Emacs per CPU on it (run.sh).
CMD ["socket-activate", "--tcp:backlog=4096:0.0.0.0/8080", "--", "/pot/run.sh"]
