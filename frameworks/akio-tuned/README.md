# akio-tuned

HttpArena entry for [akio](https://github.com/lesismal/akio) (`akio-rs` 1.0.0) running in **event-loop + io_uring** mode (`Backend::IoUring` + `Scheduling::EventLoops`).

Shares the exact same implementation and Dockerfile as [`../akio`](../akio), built with `--target tuned` (`AKIO_MODE=uring-eventloops`) and fast level-1 gzip compression.
