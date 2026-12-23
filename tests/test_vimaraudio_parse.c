/* Offline test of the request-head parsing in on-device/vimaraudio/vimaraudio.c (main renamed, source included).
 *
 *     sh tests/run_vimaraudio_parse.sh          (needs gcc only)
 */
#define main vimaraudio_main
#include "../on-device/vimaraudio/vimaraudio.c"
#undef main

static int failures, checks;

static void expect(const char *name, const char *msg, int want)
{
    const char *end = strstr(msg, "\r\n\r\n");
    size_t headlen = end ? (size_t)(end - msg) + 4U : strlen(msg);
    int got = parse_content_length(msg, headlen);
    checks++;
    if (got != want) { failures++; printf("FAIL %s: got %d, want %d\n", name, got, want); }
}

int main(void)
{
    expect("no header", "OPTIONS rtsp://h/k RTSP/1.0\r\nCSeq: 1\r\n\r\n", 0);
    expect("plain", "SET_PARAMETER rtsp://h/k RTSP/1.0\r\nCSeq: 2\r\nContent-Length: 12\r\n\r\nhello world!", 12);
    expect("lower case, tab", "X rtsp://h RTSP/1.0\r\ncontent-length:\t7\r\n\r\n1234567", 7);
    expect("same value twice", "X rtsp://h RTSP/1.0\r\nContent-Length: 4\r\nContent-Length: 4\r\n\r\nabcd", 4);
    expect("two different values", "X rtsp://h RTSP/1.0\r\nContent-Length: 4\r\nContent-Length: 9\r\n\r\nabcd", -1);
    expect("too large", "X rtsp://h RTSP/1.0\r\nContent-Length: 8193\r\n\r\n", -1);
    expect("negative", "X rtsp://h RTSP/1.0\r\nContent-Length: -1\r\n\r\n", -1);
    expect("junk", "X rtsp://h RTSP/1.0\r\nContent-Length: 5x\r\n\r\n", -1);
    expect("empty value", "X rtsp://h RTSP/1.0\r\nContent-Length:\r\n\r\n", -1);
    /* a line that only looks like the header must not count */
    expect("X- prefix is not the header", "X rtsp://h RTSP/1.0\r\nX-Content-Length: 99\r\n\r\n", 0);
    expect("inside the body", "X rtsp://h RTSP/1.0\r\nCSeq: 1\r\n\r\nContent-Length: 99\r\n", 0);
    expect("next pipelined request", "OPTIONS rtsp://h RTSP/1.0\r\nCSeq: 1\r\n\r\nSET_PARAMETER rtsp://h RTSP/1.0\r\nContent-Length: 50\r\n\r\n", 0);
    expect("in the request line", "X rtsp://h/Content-Length: 5 RTSP/1.0\r\nCSeq: 1\r\n\r\n", 0);
    expect("header at the very end of the head", "X rtsp://h RTSP/1.0\r\nContent-Length: 3\r\n\r\nabc", 3);
    printf("%d checks, %d failures\n", checks, failures);
    return failures ? 1 : 0;
}
