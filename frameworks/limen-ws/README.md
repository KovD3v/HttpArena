# limen-ws

[Limen](https://limen-lang.org) is a small compiled language in which a program reaches files, the network
and the clock only through capabilities it was handed. This entry runs the WebSocket server of
its standard library, `websocket.answer_messages`, which is written in Limen, so it is typed `engine`.

`/ws` on port 8080 echoes text and binary messages (echo-ws, echo-ws-pipeline, echo-ws-limited). Every
message is parsed from its own frame, and the answers to all that one read brought go out in one write.

Default configuration otherwise.
