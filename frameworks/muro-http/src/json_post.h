/* json_post.h: POST /json?k=<k> for the muro-http HttpArena entry. */
#ifndef JSON_POST_H
#define JSON_POST_H

#include "muro_http.h"

/* 0 and resp filled. 400 when k or the body is not acceptable, 413 when
   the body is over 1 MiB, 415 when Content-Type is present and is not
   application/json, 500 when memory runs out. */
int json_post_handle(const MuroHttpRequest *req, MuroHttpResponse *resp);

#endif
